import os
import re
import string
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

import i18n
import ui_window as ui
from glass import ACCENTS, ICON_CHOICES

CJK = re.compile("[一-鿿]")


def fields(text):
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


class TestDictionaries(unittest.TestCase):
    def tearDown(self):
        i18n.set_language("zh")

    def test_three_languages_have_identical_keys(self):
        self.assertEqual(set(i18n.STRINGS), {"zh", "en", "fr"})
        zh = set(i18n.STRINGS["zh"])
        for lang in ("en", "fr"):
            keys = set(i18n.STRINGS[lang])
            self.assertEqual(keys - zh, set(), f"{lang} has extra keys")
            self.assertEqual(zh - keys, set(), f"{lang} is missing keys")

    def test_values_are_complete_and_placeholders_match(self):
        for key, zh_text in i18n.STRINGS["zh"].items():
            for lang in ("en", "fr"):
                text = i18n.STRINGS[lang][key]
                self.assertTrue(text.strip(), f"{lang}:{key} is empty")
                self.assertEqual(fields(text), fields(zh_text), f"{lang}:{key} placeholders differ")
                self.assertIsNone(CJK.search(text), f"{lang}:{key} still contains Chinese: {text}")

    def test_every_accent_and_icon_has_a_label(self):
        for lang in i18n.STRINGS:
            for key in ACCENTS:
                self.assertIn(f"accent.{key}", i18n.STRINGS[lang])
            for key in ICON_CHOICES:
                self.assertIn(f"icon.{key}", i18n.STRINGS[lang])

    def test_tr_normalize_and_fallback(self):
        self.assertEqual(i18n.normalize_language("FR"), "fr")
        self.assertEqual(i18n.normalize_language("de"), "zh")
        self.assertEqual(i18n.normalize_language(None), "zh")
        i18n.set_language("en")
        self.assertEqual(i18n.tr("filter.all"), "All")
        self.assertEqual(i18n.tr("card.server", id="7"), "Server 7")
        self.assertEqual(i18n.tr("no.such.key"), "no.such.key")
        i18n.set_language("fr")
        self.assertEqual(i18n.tr("preview.copy"), "Copier l’image")

    def test_every_listener_status_line_is_translated(self):
        samples = {"reason": "timeout", "code": "4004", "count": "3", "delay": "12"}
        for key in [k for k in i18n.STRINGS["zh"] if k.startswith("raw.") and k != "raw.backfill_paused_suffix"]:
            zh_line = i18n.STRINGS["zh"][key].format(**{f: samples[f] for f in fields(i18n.STRINGS["zh"][key])})
            for lang in ("en", "fr"):
                i18n.set_language(lang)
                out = i18n.translate_status(zh_line)
                self.assertIsNone(CJK.search(out), f"{lang}:{key} -> {out}")
                for f in fields(i18n.STRINGS["zh"][key]):
                    self.assertIn(samples[f], out)
        i18n.set_language("en")
        paused = "历史补齐 HTTP 403，已停止自动补齐，请检查权限；自动补齐已暂停，检查后在设置中保存以重试"
        self.assertIsNone(CJK.search(i18n.translate_status(paused)))
        self.assertEqual(i18n.translate_status(ui.NO_TOKEN_STATUS),
                         "⚪ Not connected: this account has no token. Open Settings to enter it")
        self.assertEqual(i18n.translate_status("OSError 10054"), "OSError 10054")    # unknown: unchanged
        i18n.set_language("zh")
        self.assertEqual(i18n.translate_status("🟢 已连接，Discord 频道实时监控中"), "🟢 已连接，Discord 频道实时监控中")

    def test_bus_fires_only_on_change(self):
        type(self).app = QApplication.instance() or QApplication([])     # kept: the bus dies with it
        seen = []
        bus = i18n.language_bus()
        bus.changed.connect(seen.append)
        try:
            i18n.set_language("en")
            i18n.set_language("en")
            i18n.set_language("fr")
        finally:
            bus.changed.disconnect(seen.append)
        self.assertEqual(seen, ["en", "fr"])


class WindowCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_window(self, **cfg):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(i18n.set_language, "zh")
        config = {"token": "offline-test", "channel_ids": "123", "fixed_expanded": True,
                  "member_watches": [{"guild_id": "777", "members": "demo_man", "channel_id": ""}],
                  "favorite_channels": [{"channel_id": "1300000000000000001"}]}
        config.update(cfg)
        self.saved = []
        patches = [
            patch.object(ui, "HISTORY_DB_PATH", str(Path(tmp.name) / "history.sqlite3")),
            patch.object(ui, "NAMES_PATH", Path(tmp.name) / "names.json"),
            patch.object(ui, "IMAGE_CACHE_DIR", Path(tmp.name) / "images"),
            patch.object(ui.ImageCache, "_http_get", staticmethod(lambda url: None)),
            patch.object(ui, "load_config", return_value=config),
            patch.object(ui, "save_config", side_effect=lambda c: self.saved.append(dict(c))),
            patch.object(ui.AvatarDownloader, "get", return_value=None),
            patch.object(ui.DiscordChannelMonitorWindow, "bring_to_front"),
            patch.object(ui, "discord_json_fetcher", return_value=lambda path: None),
            patch.object(ui, "DiscordGatewayClient"),
            patch.object(ui, "update_shortcut_icons_async"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        w = ui.DiscordChannelMonitorWindow()
        self.addCleanup(w.close)
        w._stop_monitoring()
        w._loading_history = False
        w.show_toast_popup = lambda *a, **k: None
        return w


class TestLanguageSwitch(WindowCase):
    def test_default_is_chinese_and_button_sits_left_of_theme(self):
        w = self.make_window()
        self.assertEqual(i18n.language(), "zh")
        self.assertEqual(w.lang_btn.text(), "中")
        self.assertIs(w.header_buttons[0], w.lang_btn)
        self.assertIs(w.header_buttons[1], w.sound_btn)          # 中 | 🔊 | ☀
        self.assertIs(w.header_buttons[2], w.theme_btn)
        self.assertEqual(w.lang_btn.width(), ui.HEADER_BUTTON_SIZE)

    def test_menu_lists_three_languages_with_current_checked(self):
        w = self.make_window(language="en")
        menu = w.show_language_menu()
        actions = menu.actions()
        self.assertEqual([a.text() for a in actions], ["中文", "English", "Français"])
        self.assertEqual([a.isChecked() for a in actions], [False, True, False])
        actions[2].trigger()
        self.assertEqual(i18n.language(), "fr")
        self.assertEqual(w.lang_btn.text(), "FR")
        menu.close()

    def test_live_switch_relabels_main_window_and_persists(self):
        w = self.make_window()
        w.update_status("🟢 已连接，Discord 频道实时监控中")
        w.set_ui_language("en")
        self.assertEqual(self.saved[-1]["language"], "en")
        self.assertEqual(w.lang_btn.text(), "EN")
        self.assertEqual(w.read_btn.toolTip(), "Mark all messages as read (keeps every message)")
        self.assertEqual(w.close_btn.toolTip(), "Quit (disconnect and exit)")
        self.assertEqual([l.text() for l in w.filter_labels], ["Member:", "Server:"])
        self.assertEqual(w.member_filter_combo.itemText(0), "All")
        self.assertIn(w.status_text.text(), ("Listening", "Quiet listening"))
        self.assertEqual(w.status_text.toolTip(), "🟢 Connected, monitoring Discord channels live")
        section = w.favorites_section
        self.assertEqual([b.text().split()[0] for b in section.mode_switch.buttons.values()],
                         ["Collapse", "3", "All"])
        self.assertEqual(section.add_button.toolTip(), "Add a favorite channel (Channel ID)")
        card = section.card("1300000000000000001")
        self.assertEqual(card.remove_button.toolTip(), "Remove favorite")
        self.assertEqual(card.pin_bar.tag.text(), "📌 Current entry")
        w.set_ui_language("fr")
        self.assertEqual(w.clear_btn.toolTip(), "Vider le fil de messages (les messages restent jusqu’à ce clic)")
        self.assertEqual(card.pin_bar.status_tag.text(), "Stop Out déclenché")
        self.assertEqual(self.saved[-1]["language"], "fr")
        w.set_ui_language("zh")
        self.assertEqual(w.read_btn.toolTip(), "一键已读所有消息（不清除消息记录）")
        self.assertEqual(w.member_filter_combo.itemText(0), "全部")

    def test_language_restored_from_config(self):
        w = self.make_window(language="fr")
        self.assertEqual(i18n.language(), "fr")
        self.assertEqual(w.lang_btn.text(), "FR")
        self.assertEqual(w.cfg_btn.toolTip(), "Paramètres")

    def test_unknown_language_in_config_falls_back_to_chinese(self):
        w = self.make_window(language="klingon")
        self.assertEqual(i18n.language(), "zh")
        self.assertEqual(w.lang_btn.text(), "中")

    def test_status_and_halt_notice_follow_language(self):
        w = self.make_window()
        w.update_status("🔴 已停止自动监听：Gateway 4004，请检查后在设置中保存以重试")
        self.assertEqual(w.status_text.text(), "已停止自动监听")
        w.set_ui_language("en")
        self.assertEqual(w.status_text.text(), "Monitoring stopped")
        self.assertEqual(w.connection_notice.text(),
                         "🔴 Monitoring stopped: Gateway 4004. Check your settings and save to retry")
        self.assertEqual(w.recover_btn.text(), "Reconnect")
        w.update_status("鉴权失败：Token 无效")
        self.assertEqual(w.status_text.text(), "Invalid token")

    def test_message_cards_relabel_but_keep_discord_text(self):
        w = self.make_window()
        w.handle_incoming_signal({"id": "1", "channel_id": "123", "guild_id": "777", "content": "买入 QQQ 720p",
                                  "timestamp": "2026-12-10T15:00:00+00:00", "author": {"username": "x"}})
        w.handle_incoming_signal({"id": "2", "channel_id": "123", "guild_id": "777", "content": "",
                                  "timestamp": "2026-12-10T15:01:00+00:00", "author": {"username": "x"},
                                  "attachments": [{"url": "https://x/f.pdf", "filename": "f.pdf"}]})
        w.set_ui_language("en")
        texts = [lbl.text() for c in w.signals_container.findChildren(ui.DiscordMessageCard)
                 for lbl in c.findChildren(ui.QLabel)]
        self.assertIn("买入 QQQ 720p", texts)            # Discord content is never translated
        self.assertIn("sent an attachment", texts)
        self.assertIn("Channel group", texts)

    def test_header_account_name_still_fits_with_language_button(self):
        w = self.make_window()
        w.resize(ui.MIN_WINDOW_WIDTH, ui.MIN_WINDOW_HEIGHT)
        w.show()
        w._self_user_ready({"id": "1", "username": "demo", "global_name": "Demo Man Trader"})
        w.update_status("🟢 已连接，Discord 频道实时监控中")
        self.app.processEvents()
        self.assertEqual(w.title_lbl.elided_text(), "Demo Man Trader")
        self.assertGreaterEqual(w.lang_btn.geometry().left(), w.title_lbl.geometry().right())
        self.assertLessEqual(w.header_icon.geometry().right(), w.title_lbl.geometry().left())


class TestDialogsFollowLanguage(WindowCase):
    def test_settings_dialog_switches_live_and_saves_language(self):
        w = self.make_window()
        dlg = ui.SettingsDialog(w, dict(w.config))
        self.addCleanup(dlg.deleteLater)
        self.assertEqual(dlg.save_btn.text(), "保存生效")
        dlg.language_combo.setCurrentIndex(dlg.language_combo.findData("en"))
        self.assertEqual(i18n.language(), "en")
        self.assertEqual(dlg.save_btn.text(), "Save")
        self.assertEqual(dlg.row_labels["opacity"].text(), "Window opacity:")
        self.assertEqual(dlg.toast_duration_combo.itemText(1), "3 minutes (default)")
        self.assertEqual(dlg.accent_combo.itemText(0), "Discord blurple")
        self.assertEqual(w.read_btn.toolTip(), "Mark all messages as read (keeps every message)")   # main window too
        self.assertEqual(dlg.get_settings()["language"], "en")

    def test_settings_cancel_restores_previous_language(self):
        w = self.make_window()
        dlg = ui.SettingsDialog(w, dict(w.config))
        self.addCleanup(dlg.deleteLater)
        dlg.language_combo.setCurrentIndex(dlg.language_combo.findData("fr"))
        self.assertEqual(i18n.language(), "fr")
        dlg.reject()
        self.assertEqual(i18n.language(), "zh")
        self.assertEqual(w.lang_btn.text(), "中")

    def test_open_dialogs_and_toast_relabel(self):
        w = self.make_window()
        add = ui.AddFavoriteDialog(w)
        self.addCleanup(add.deleteLater)
        toast = ui.MessageToast(w, {"channel_name": "#c", "author_name": "", "content": "",
                                    "attachments": [{"url": "u"}]})
        self.addCleanup(toast.deleteLater)
        preview = ui.ImagePreviewDialog(ui.QPixmap(10, 10), "https://x/a.png", "", "dark", w)
        self.addCleanup(preview.deleteLater)
        w.set_ui_language("fr")
        self.assertEqual(add.ok_btn.text(), "Ajouter")
        self.assertEqual(add.title.text(), "⭐ Ajouter un salon favori")
        self.assertEqual(toast.preview_label.text(), "a envoyé une pièce jointe")
        self.assertEqual(toast.author_label.text(), "Auteur inconnu")
        self.assertEqual(toast.close_button.toolTip(), "Fermer")
        self.assertEqual(preview.open_btn.text(), "Ouvrir dans le navigateur")
        self.assertEqual(preview.close_button.toolTip(), "Fermer (Échap)")
        edge_tip_paused = i18n.tr("status.paused_tip")
        self.assertTrue(edge_tip_paused.startswith("Surveillance en pause"))


if __name__ == "__main__":
    unittest.main()
