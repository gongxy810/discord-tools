import math
import os
import struct
import tempfile
import unittest
import wave
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

import i18n
import sound_notifier as sn
import ui_window as ui
from active_hours import ET

ACTIVE = datetime(2026, 12, 10, 10, 0, tzinfo=ET)     # inside 08:00-17:00
QUIET = datetime(2026, 12, 10, 22, 0, tzinfo=ET)
CFG = {"active_hours_enabled": True, "active_start": "08:00", "active_end": "17:00"}


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def notifier(**kw):
    backend = Mock()
    clock = Clock()
    return sn.SoundNotifier(backend=backend, clock=clock, silent=False, **kw), backend, clock


class TestDefaultSound(unittest.TestCase):
    def test_bundled_tone_exists_and_is_short_soft_and_clickless(self):
        self.assertTrue(os.path.isfile(sn.DEFAULT_SOUND))
        self.assertTrue(sn.DEFAULT_SOUND.endswith(os.path.join("assets", "sounds", "notify_wechat.wav")))
        with wave.open(sn.DEFAULT_SOUND) as w:
            n = w.getnframes()
            self.assertEqual((w.getnchannels(), w.getsampwidth()), (1, 2))
            duration = n / w.getframerate()
            data = struct.unpack(f"<{n}h", w.readframes(n))
        self.assertTrue(0.25 <= duration <= 0.30, duration)
        self.assertLess(max(abs(v) for v in data), 32767 * 0.6)          # headroom: never clips
        self.assertLessEqual(abs(data[0]), 50)                           # starts at silence
        self.assertLessEqual(max(abs(v) for v in data[-20:]), 50)        # ends at silence
        biggest_jump = max(abs(a - b) for a, b in zip(data, data[1:]))
        self.assertLess(biggest_jump, 32767 * 0.25)                       # no pops

    def test_generator_is_deterministic(self):
        from tools import generate_notify_sound as gen
        with tempfile.TemporaryDirectory() as tmp:
            out = gen.write(os.path.join(tmp, "x.wav"))
            self.assertEqual(Path(out).read_bytes(), Path(sn.DEFAULT_SOUND).read_bytes())


class TestSettingsHelpers(unittest.TestCase):
    def test_defaults_and_clamping(self):
        self.assertEqual(sn.sound_settings({}), {"sound_enabled": True, "sound_quiet_mute": True,
                                                 "sound_volume": 70, "sound_file": ""})
        self.assertEqual(sn.sound_settings({"sound_volume": 250})["sound_volume"], 100)
        self.assertEqual(sn.sound_settings({"sound_volume": "bad"})["sound_volume"], 70)

    def test_custom_wav_used_only_when_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            custom = os.path.join(tmp, "mine.wav")
            Path(custom).write_bytes(b"RIFF")
            self.assertEqual(sn.sound_path({"sound_file": custom}), custom)
            self.assertEqual(sn.sound_path({"sound_file": os.path.join(tmp, "gone.wav")}), sn.DEFAULT_SOUND)
            mp3 = os.path.join(tmp, "x.mp3")
            Path(mp3).write_bytes(b"x")
            self.assertEqual(sn.sound_path({"sound_file": mp3}), sn.DEFAULT_SOUND)
        self.assertEqual(sn.sound_path({}), sn.DEFAULT_SOUND)


class TestNotifier(unittest.TestCase):
    def test_plays_with_volume(self):
        n, backend, _ = notifier()
        self.assertTrue(n.notify(dict(CFG, sound_volume=40), ACTIVE))
        backend.play.assert_called_once_with(sn.DEFAULT_SOUND, 0.4)

    def test_cooldown_rings_once_per_burst(self):
        n, backend, clock = notifier()
        results = []
        for dt in (0, 0.3, 0.6, 1.0, 1.49):
            clock.t = 100 + dt
            results.append(n.notify(CFG, ACTIVE))
        self.assertEqual(results, [True, False, False, False, False])
        clock.t = 101.5
        self.assertTrue(n.notify(CFG, ACTIVE))
        self.assertEqual(backend.play.call_count, 2)
        self.assertEqual(sn.COOLDOWN_SECONDS, 1.5)

    def test_quiet_hours_mute_by_default_and_can_be_turned_off(self):
        n, backend, clock = notifier()
        self.assertFalse(n.notify(CFG, QUIET))
        self.assertTrue(n.notify(dict(CFG, sound_quiet_mute=False), QUIET))
        clock.t += 5
        self.assertTrue(n.notify(dict(CFG, active_hours_enabled=False), QUIET))   # schedule off = always active

    def test_master_switch_and_zero_volume(self):
        n, backend, _ = notifier()
        self.assertFalse(n.notify(dict(CFG, sound_enabled=False), ACTIVE))
        self.assertFalse(n.notify(dict(CFG, sound_volume=0), ACTIVE))
        backend.play.assert_not_called()

    def test_muted_message_does_not_start_cooldown(self):
        n, backend, clock = notifier()
        self.assertFalse(n.notify(CFG, QUIET))
        self.assertTrue(n.notify(CFG, ACTIVE))

    def test_preview_ignores_switches_quiet_hours_and_cooldown(self):
        n, backend, _ = notifier()
        n.notify(CFG, ACTIVE)
        self.assertTrue(n.preview(dict(CFG, sound_enabled=False, sound_volume=25)))
        self.assertEqual(backend.play.call_args[0], (sn.DEFAULT_SOUND, 0.25))

    def test_offscreen_is_silent_without_error(self):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            n = sn.SoundNotifier()
        self.assertTrue(n.silent)
        self.assertFalse(n.notify({}, ACTIVE))
        self.assertFalse(n.preview({}))
        self.assertIsNone(n.backend)

    def test_backend_error_is_swallowed(self):
        n, backend, _ = notifier()
        backend.play.side_effect = RuntimeError("no audio device")
        self.assertFalse(n.notify(CFG, ACTIVE))

    def test_falls_back_to_winsound_without_qtmultimedia(self):
        with patch.object(sn, "QtSoundBackend", side_effect=ImportError("no QtMultimedia")):
            backend = sn.default_backend()
        self.assertIsInstance(backend, sn.WinsoundBackend)
        fake = Mock(SND_FILENAME=0x20000, SND_ASYNC=0x1, SND_NODEFAULT=0x2)
        with patch.dict("sys.modules", {"winsound": fake}):
            backend.play("x.wav", 0.7)
        fake.PlaySound.assert_called_once_with("x.wav", 0x20000 | 0x1 | 0x2)


class TestI18nKeys(unittest.TestCase):
    def test_sound_texts_in_all_languages(self):
        keys = [k for k in i18n.STRINGS["zh"] if "sound" in k]
        self.assertGreaterEqual(len(keys), 12)
        for lang in ("en", "fr"):
            self.assertEqual(set(i18n.STRINGS[lang]), set(i18n.STRINGS["zh"]))
            for k in keys:
                self.assertTrue(i18n.STRINGS[lang][k].strip())
        self.assertEqual(i18n.STRINGS["zh"]["settings.sound_default"], "微信风格提示音")


class WindowCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_window(self, **cfg):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(i18n.set_language, "zh")
        config = {"token": "offline-test", "channel_ids": "123", "fixed_expanded": True,
                  "active_hours_enabled": False}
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
        self.backend = Mock()
        self.clock = Clock()
        w.sound = sn.SoundNotifier(backend=self.backend, clock=self.clock, silent=False)
        return w

    @staticmethod
    def msg(i, **extra):
        return dict({"id": str(8000 + i), "channel_id": "123", "guild_id": "777", "content": f"m{i}",
                     "timestamp": f"2026-12-10T15:{i:02d}:00+00:00", "author": {"username": "x"}}, **extra)


class TestWindowSound(WindowCase):
    def test_live_message_rings_history_does_not(self):
        w = self.make_window()
        w.handle_incoming_signal(dict(self.msg(1), _history_load=True))
        self.backend.play.assert_not_called()
        w.handle_incoming_signal(self.msg(2))
        self.assertEqual(self.backend.play.call_count, 1)

    def test_burst_rings_once_and_duplicates_never(self):
        w = self.make_window()
        for i in range(1, 5):
            w.handle_incoming_signal(self.msg(i))
        self.assertEqual(self.backend.play.call_count, 1)
        self.clock.t += 2
        w.handle_incoming_signal(self.msg(1))          # replayed duplicate: not new
        self.assertEqual(self.backend.play.call_count, 1)
        w.handle_incoming_signal(self.msg(9))
        self.assertEqual(self.backend.play.call_count, 2)

    def test_disabled_in_config(self):
        w = self.make_window(sound_enabled=False)
        w.handle_incoming_signal(self.msg(1))
        self.backend.play.assert_not_called()

    def test_default_config_has_sound_on(self):
        self.assertEqual({k: ui.SOUND_DEFAULTS[k] for k in ui.SOUND_DEFAULTS},
                         {"sound_enabled": True, "sound_quiet_mute": True, "sound_volume": 70, "sound_file": ""})


class TestSettingsSound(WindowCase):
    def test_settings_read_and_write_sound_config(self):
        w = self.make_window(sound_volume=35, sound_quiet_mute=False)
        dlg = ui.SettingsDialog(w, dict(w.config))
        self.addCleanup(dlg.deleteLater)
        self.assertTrue(dlg.sound_enable_check.isChecked())
        self.assertFalse(dlg.sound_quiet_check.isChecked())
        self.assertEqual(dlg.sound_volume_slider.value(), 35)
        self.assertEqual(dlg.sound_file_label.text(), "微信风格提示音")
        dlg.sound_enable_check.setChecked(False)
        dlg.sound_volume_slider.setValue(90)
        with tempfile.TemporaryDirectory() as tmp:
            custom = os.path.join(tmp, "ding.wav")
            Path(custom).write_bytes(b"RIFF")
            with patch.object(ui.QFileDialog, "getOpenFileName", return_value=(custom, "")):
                dlg.sound_pick_btn.click()
            self.assertEqual(dlg.sound_file_label.text(), "ding.wav")
            settings = dlg.get_settings()
        self.assertEqual({k: settings[k] for k in ui.SOUND_DEFAULTS},
                         {"sound_enabled": False, "sound_quiet_mute": False, "sound_volume": 90, "sound_file": custom})
        dlg.sound_reset_btn.click()
        self.assertEqual(dlg.get_settings()["sound_file"], "")

    def test_preview_button_plays_with_dialog_values(self):
        w = self.make_window()
        dlg = ui.SettingsDialog(w, dict(w.config))
        self.addCleanup(dlg.deleteLater)
        dlg.sound_enable_check.setChecked(False)        # 试听 still plays
        dlg.sound_volume_slider.setValue(20)
        dlg.sound_preview_btn.click()
        self.backend.play.assert_called_once_with(sn.DEFAULT_SOUND, 0.2)

    def test_sound_labels_follow_language(self):
        w = self.make_window()
        dlg = ui.SettingsDialog(w, dict(w.config))
        self.addCleanup(dlg.deleteLater)
        w.set_ui_language("en")
        self.assertEqual(dlg.sound_enable_check.text(), "Play a sound for new messages")
        self.assertEqual(dlg.sound_preview_btn.text(), "Preview")
        self.assertEqual(dlg.row_labels["sound_volume"].text(), "Alert volume:")
        self.assertEqual(dlg.sound_file_label.text(), "Chat-style tone")
        w.set_ui_language("fr")
        self.assertEqual(dlg.sound_quiet_check.text(), "Couper le son pendant les heures calmes")


if __name__ == "__main__":
    unittest.main()
