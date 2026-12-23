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
import sound_importer as si
import sound_notifier as sn
import ui_window as ui
from active_hours import ET

ACTIVE = datetime(2026, 12, 10, 10, 0, tzinfo=ET)     # inside 08:00-17:00
QUIET = datetime(2026, 12, 10, 22, 0, tzinfo=ET)
CFG = {"active_hours_enabled": True, "active_start": "08:00", "active_end": "17:00"}
STYLES = ("default", "blocks", "cute", "ethereal", "playful", "crisp", "lively", "elegant")


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def write_wav(path, seconds, rate=8000):
    n = int(seconds * rate)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack(f"<{n}h", *([1000, -1000] * (n // 2) + [0] * (n % 2))))
    return str(path)


def temp_library(test, **kw):
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    return si.SoundLibrary(Path(tmp.name) / "custom_sounds", **kw), Path(tmp.name)


def notifier(library=None, **kw):
    backend = Mock()
    clock = Clock()
    return sn.SoundNotifier(backend=backend, clock=clock, silent=False, library=library, **kw), backend, clock


# ------------------------------------------------------------------ built-in tones
class TestBuiltinTones(unittest.TestCase):
    def test_eight_tones_exist_short_soft_and_clickless(self):
        self.assertEqual(sn.BUILTIN_SOUNDS, tuple(f"wechat_{s}" for s in STYLES))
        for choice in sn.BUILTIN_SOUNDS:
            path = sn.builtin_path(choice)
            with self.subTest(choice=choice):
                self.assertTrue(path.endswith(os.path.join("assets", "sounds", f"{choice}.wav")))
                with wave.open(path) as w:
                    n = w.getnframes()
                    self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate()), (1, 2, 44100))
                    duration = n / w.getframerate()
                    data = struct.unpack(f"<{n}h", w.readframes(n))
                self.assertTrue(0.2 <= duration <= 0.45, duration)
                self.assertLess(max(abs(v) for v in data), 32767 * 0.6)       # -6 dBFS headroom
                self.assertLessEqual(abs(data[0]), 50)                          # starts at silence
                self.assertLessEqual(max(abs(v) for v in data[-20:]), 50)       # ends at silence
                self.assertLess(max(abs(a - b) for a, b in zip(data, data[1:])), 32767 * 0.25)

    def test_tones_are_distinct(self):
        blobs = {Path(sn.builtin_path(c)).read_bytes() for c in sn.BUILTIN_SOUNDS}
        self.assertEqual(len(blobs), 8)

    def test_tones_differ_in_rhythm_register_or_length(self):
        """No two built-ins share (onset count, pitch octave, length): each is recognisable."""
        import hashlib
        import math
        from tools import generate_notify_sounds as gen

        def signature(style):
            duration, notes = gen.STYLES[style]
            onsets = len({round(n[0], 3) for n in notes})
            octave = round(math.log2(sum(n[1] for n in notes) / len(notes)))
            return onsets, octave, int(duration * 10 + 0.5)

        sigs = {style: signature(style) for style in gen.STYLES}
        self.assertEqual(len(set(sigs.values())), len(sigs), sigs)
        # "Chat - Classic" (wechat_default) keeps its original sound.
        digest = hashlib.md5(Path(sn.builtin_path("wechat_default")).read_bytes()).hexdigest()
        self.assertEqual(digest, "ea17fb4993b106a11ac5609e258129a8")

    def test_generator_is_deterministic(self):
        from tools import generate_notify_sounds as gen
        with tempfile.TemporaryDirectory() as tmp:
            for out in gen.write_all(tmp):
                bundled = sn.builtin_path(Path(out).stem)
                self.assertEqual(Path(out).read_bytes(), Path(bundled).read_bytes(), out)


# ------------------------------------------------------------------ local library / import
class TestSoundLibrary(unittest.TestCase):
    def test_short_wav_is_copied_and_listed(self):
        lib, tmp = temp_library(self)
        src = write_wav(tmp / "ding.wav", 1.0)
        entry = lib.import_sound(src, "  Ding   dong ")
        self.assertEqual(entry["name"], "Ding dong")
        self.assertEqual(Path(lib.path_for("custom:" + entry["id"])).read_bytes(), Path(src).read_bytes())
        self.assertEqual(lib.choices(), [("custom:" + entry["id"], "Ding dong")])
        self.assertEqual(lib.name_for("custom:" + entry["id"]), "Ding dong")

    def test_long_wav_is_cut_with_wave_module(self):
        lib, tmp = temp_library(self, ffmpeg_finder=lambda: None)   # no ffmpeg needed
        src = write_wav(tmp / "long.wav", 15.0)
        entry = lib.import_sound(src, "", start=3.0, duration=2.5)
        self.assertEqual(entry["name"], "long")
        self.assertAlmostEqual(si.wav_duration(lib.path_for("custom:" + entry["id"])), 2.5, places=2)

    def test_start_past_end(self):
        lib, tmp = temp_library(self)
        src = write_wav(tmp / "a.wav", 1.0)
        with self.assertRaises(si.SoundImportError) as ctx:
            lib.import_sound(src, start=5)
        self.assertEqual(ctx.exception.key, "import.err_start_past_end")
        self.assertEqual(lib.entries(), [])

    def test_mp3_without_ffmpeg_gives_clear_error(self):
        lib, tmp = temp_library(self, ffmpeg_finder=lambda: None, runner=Mock())
        src = tmp / "song.mp3"
        src.write_bytes(b"ID3")
        with self.assertRaises(si.SoundImportError) as ctx:
            lib.import_sound(src)
        self.assertEqual(ctx.exception.key, "import.err_no_ffmpeg")
        lib.runner.assert_not_called()
        for lang in ("zh", "en", "fr"):
            self.assertIn("ffmpeg", i18n.STRINGS[lang]["import.err_no_ffmpeg"])

    def test_ffmpeg_transcode_command(self):
        def fake_run(cmd, **kw):
            write_wav(cmd[-1], 2.0)            # ffmpeg would write the target .wav
            return Mock(returncode=0)
        runner = Mock(side_effect=fake_run)
        lib, tmp = temp_library(self, ffmpeg_finder=lambda: "C:/ffmpeg/ffmpeg.exe", runner=runner)
        src = tmp / "song.m4a"
        src.write_bytes(b"x")
        entry = lib.import_sound(src, "Song", start=si.parse_start("01:02.5"), duration=50)
        cmd = runner.call_args[0][0]
        self.assertEqual(cmd[0], "C:/ffmpeg/ffmpeg.exe")
        self.assertEqual(cmd[cmd.index("-ss") + 1], "62.500")
        self.assertEqual(cmd[cmd.index("-t") + 1], "10.000")          # clamped to 10 s
        self.assertIn("pcm_s16le", cmd)
        self.assertTrue(os.path.isfile(lib.path_for("custom:" + entry["id"])))

    def test_ffmpeg_failure_leaves_nothing_behind(self):
        lib, tmp = temp_library(self, ffmpeg_finder=lambda: "ffmpeg", runner=Mock(return_value=Mock(returncode=1)))
        src = tmp / "x.ogg"
        src.write_bytes(b"x")
        with self.assertRaises(si.SoundImportError) as ctx:
            lib.import_sound(src)
        self.assertEqual(ctx.exception.key, "import.err_convert")
        self.assertEqual([p.name for p in lib.folder.glob("*.wav")], [])

    def test_bad_inputs(self):
        lib, tmp = temp_library(self)
        with self.assertRaises(si.SoundImportError) as ctx:
            lib.import_sound(tmp / "nope.wav")
        self.assertEqual(ctx.exception.key, "import.err_missing")
        (tmp / "x.txt").write_text("x")
        with self.assertRaises(si.SoundImportError) as ctx:
            lib.import_sound(tmp / "x.txt")
        self.assertEqual(ctx.exception.key, "import.err_format")

    def test_parse_start_and_duration_clamp(self):
        self.assertEqual(si.parse_start(""), 0)
        self.assertEqual(si.parse_start("00:05"), 5)
        self.assertEqual(si.parse_start("1:00:01"), 3601)
        self.assertEqual(si.parse_start("7.5"), 7.5)
        with self.assertRaises(si.SoundImportError):
            si.parse_start("1m5s")
        self.assertEqual(si.clamp_duration(0.1), 0.5)
        self.assertEqual(si.clamp_duration(99), 10.0)
        self.assertEqual(si.clamp_duration("bad"), 2.5)

    def test_delete_removes_file_and_entry(self):
        lib, tmp = temp_library(self)
        a = lib.import_sound(write_wav(tmp / "a.wav", 0.5), "A")
        b = lib.import_sound(write_wav(tmp / "b.wav", 0.5), "B")
        path_a = lib.path_for("custom:" + a["id"])
        self.assertTrue(lib.delete("custom:" + a["id"]))
        self.assertFalse(os.path.exists(path_a))
        self.assertEqual([e["name"] for e in lib.entries()], ["B"])
        self.assertFalse(lib.delete("custom:" + a["id"]))
        self.assertIsNone(lib.path_for("custom:" + a["id"]))
        self.assertTrue(lib.delete(b["id"]))

    def test_default_folder_is_local_state(self):
        self.assertEqual(si.CUSTOM_DIR, Path.home() / ".local/state/discord-channel-monitor/custom_sounds")


# ------------------------------------------------------------------ per-row resolution
FAV = "900000000000000001"
WATCH_CFG = {
    "favorite_channels": [{"channel_id": FAV, "label": "Alerts", "sound": "wechat_crisp"},
                          {"channel_id": "900000000000000002", "label": "B"}],
    "member_watches": [{"guild_id": "777", "members": "alice", "channel_id": "", "sound": "wechat_cute"},
                       {"guild_id": "777", "members": "bob", "channel_id": ""}],
    "sound_choice": "wechat_elegant",
}


def message(channel, author="alice", guild="777"):
    return {"id": "1", "channel_id": channel, "guild_id": guild, "author": {"username": author}}


class TestResolution(unittest.TestCase):
    def test_settings_defaults(self):
        self.assertEqual(sn.sound_settings({}), {"sound_enabled": True, "sound_quiet_mute": True,
                                                 "sound_volume": 70, "sound_choice": "wechat_default"})
        self.assertEqual(sn.sound_settings({"sound_volume": 250})["sound_volume"], 100)
        self.assertEqual(sn.sound_settings({"sound_choice": "default"})["sound_choice"], "wechat_default")

    def test_favorite_beats_member_watch(self):
        self.assertEqual(sn.message_sound_choice(WATCH_CFG, message(FAV, "alice")), "wechat_crisp")

    def test_member_watch_own_tone(self):
        self.assertEqual(sn.message_sound_choice(WATCH_CFG, message("555", "alice")), "wechat_cute")

    def test_default_rows_fall_back_to_global(self):
        self.assertEqual(sn.message_sound_choice(WATCH_CFG, message("555", "bob")), sn.MUTE)   # watch default = mute
        self.assertEqual(sn.message_sound_choice(WATCH_CFG, message("900000000000000002", "zed")), "wechat_elegant")
        # favourite on "default" but member watch has its own tone -> the watch's tone
        self.assertEqual(sn.message_sound_choice(WATCH_CFG, message("900000000000000002", "alice")), "wechat_cute")
        self.assertEqual(sn.message_sound_choice({}, message("1")), "wechat_default")

    def test_normalisers_keep_row_sound_only_when_set(self):
        from favorites import normalize_favorites
        from member_watch import normalize_watches
        favs = normalize_favorites([{"channel_id": FAV, "sound": "custom:abc"},
                                    {"channel_id": "900000000000000002", "sound": "default"}])
        self.assertEqual(favs[0]["sound"], "custom:abc")
        self.assertNotIn("sound", favs[1])
        watches = normalize_watches([{"guild_id": "1", "members": "a", "sound": "wechat_blocks"},
                                     {"guild_id": "1", "members": "b", "sound": "default"}], 0)
        self.assertEqual(watches[0]["sound"], "wechat_blocks")
        self.assertEqual(watches[1]["sound"], "default")      # explicit "global" kept (missing = mute)

    def test_sound_path_builtin_custom_and_fallback(self):
        lib, tmp = temp_library(self)
        entry = lib.import_sound(write_wav(tmp / "a.wav", 0.5), "A")
        self.assertEqual(sn.sound_path({}, None, lib), sn.DEFAULT_SOUND)
        self.assertEqual(sn.sound_path({"sound_choice": "wechat_lively"}, "default", lib),
                         sn.builtin_path("wechat_lively"))
        self.assertEqual(sn.sound_path({}, "custom:" + entry["id"], lib), lib.path_for("custom:" + entry["id"]))
        lib.delete(entry["id"])
        self.assertEqual(sn.sound_path({}, "custom:" + entry["id"], lib), sn.DEFAULT_SOUND)   # deleted
        self.assertEqual(sn.sound_path({}, "wechat_nope", lib), sn.DEFAULT_SOUND)

    def test_notify_plays_the_rows_tone(self):
        n, backend, clock = notifier()
        self.assertTrue(n.notify(dict(WATCH_CFG, active_hours_enabled=False), message=message(FAV)))
        backend.play.assert_called_once_with(sn.builtin_path("wechat_crisp"), 0.7)


# ------------------------------------------------------------------ playback engine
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
        self.assertTrue(n.notify(dict(CFG, active_hours_enabled=False), QUIET))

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
        self.assertTrue(n.preview(dict(CFG, sound_enabled=False, sound_volume=25), "wechat_blocks"))
        self.assertEqual(backend.play.call_args[0], (sn.builtin_path("wechat_blocks"), 0.25))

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
    def test_all_languages_share_keys(self):
        zh = set(i18n.STRINGS["zh"])
        for lang in ("en", "fr"):
            self.assertEqual(set(i18n.STRINGS[lang]), zh)
        new = [k for k in zh if k.startswith(("sound.", "import.")) or "sound" in k]
        self.assertGreaterEqual(len(new), 40)
        for lang in ("zh", "en", "fr"):
            for k in new:
                self.assertTrue(i18n.STRINGS[lang][k].strip(), (lang, k))

    def test_tone_names(self):
        names = [i18n.STRINGS["zh"][f"sound.{c}"] for c in sn.BUILTIN_SOUNDS]
        self.assertEqual(names, ["微信-默认", "微信-积木", "微信-可爱", "微信-空灵",
                                 "微信-俏皮", "微信-清脆", "微信-灵动", "微信-优雅"])
        self.assertEqual(i18n.STRINGS["zh"]["sound.follow"], "默认 (全局: {name})")


# ------------------------------------------------------------------ window + settings
class WindowCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_window(self, **cfg):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(i18n.set_language, "zh")
        self.tmp = Path(tmp.name)
        config = {"token": "offline-test", "channel_ids": "123", "fixed_expanded": True,
                  "active_hours_enabled": False}
        config.update(cfg)
        self.saved = []
        patches = [
            patch.object(ui, "HISTORY_DB_PATH", str(self.tmp / "history.sqlite3")),
            patch.object(ui, "NAMES_PATH", self.tmp / "names.json"),
            patch.object(ui, "IMAGE_CACHE_DIR", self.tmp / "images"),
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
        self.library = si.SoundLibrary(self.tmp / "custom_sounds", ffmpeg_finder=lambda: None)
        w.sound = sn.SoundNotifier(backend=self.backend, clock=self.clock, silent=False, library=self.library)
        return w

    def dialog(self, w):
        dlg = ui.SettingsDialog(w, dict(w.config))
        self.addCleanup(dlg.deleteLater)
        return dlg

    def import_wav(self, dlg, name):
        entry = self.library.import_sound(write_wav(self.tmp / f"{name}.wav", 0.5), name)
        dlg.refresh_sound_combos()
        return entry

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
        self.backend.play.assert_called_once_with(sn.DEFAULT_SOUND, 0.7)

    def test_burst_rings_once_and_duplicates_never(self):
        w = self.make_window()
        for i in range(1, 5):
            w.handle_incoming_signal(self.msg(i))
        self.assertEqual(self.backend.play.call_count, 1)
        self.clock.t += 2
        w.handle_incoming_signal(self.msg(1))
        self.assertEqual(self.backend.play.call_count, 1)
        w.handle_incoming_signal(self.msg(9))
        self.assertEqual(self.backend.play.call_count, 2)

    def test_favorite_and_member_tones(self):
        w = self.make_window(**WATCH_CFG)
        w.handle_incoming_signal(self.msg(1, channel_id=FAV, author={"username": "alice"}))
        self.assertEqual(self.backend.play.call_args[0][0], sn.builtin_path("wechat_crisp"))
        self.clock.t += 2
        w.handle_incoming_signal(self.msg(2, channel_id="555", author={"username": "alice"}))
        self.assertEqual(self.backend.play.call_args[0][0], sn.builtin_path("wechat_cute"))
        self.clock.t += 2
        w.handle_incoming_signal(self.msg(3, author={"username": "zed"}))      # channel group
        self.assertEqual(self.backend.play.call_args[0][0], sn.builtin_path("wechat_elegant"))

    def test_disabled_in_config(self):
        w = self.make_window(sound_enabled=False)
        w.handle_incoming_signal(self.msg(1))
        self.backend.play.assert_not_called()


class TestSettingsSound(WindowCase):
    def test_global_controls_read_and_write(self):
        w = self.make_window(sound_volume=35, sound_quiet_mute=False, sound_choice="wechat_lively")
        dlg = self.dialog(w)
        self.assertFalse(dlg.sound_quiet_check.isChecked())
        self.assertEqual(dlg.sound_volume_slider.value(), 35)
        self.assertEqual(dlg.sound_choice_combo.currentText(), "微信-灵动")
        self.assertEqual(dlg.sound_choice_combo.count(), 8)
        dlg.sound_enable_check.setChecked(False)
        dlg.sound_choice_combo.setCurrentIndex(dlg.sound_choice_combo.findData("wechat_blocks"))
        settings = dlg.get_settings()
        self.assertEqual({k: settings[k] for k in ui.SOUND_DEFAULTS},
                         {"sound_enabled": False, "sound_quiet_mute": False, "sound_volume": 35,
                          "sound_choice": "wechat_blocks"})

    def test_picking_global_tone_previews_it(self):
        w = self.make_window()
        dlg = self.dialog(w)
        index = dlg.sound_choice_combo.findData("wechat_ethereal")
        dlg.sound_choice_combo.setCurrentIndex(index)
        dlg.sound_choice_combo.activated.emit(index)              # what a user pick sends
        self.backend.play.assert_called_once_with(sn.builtin_path("wechat_ethereal"), 0.7)
        dlg.sound_volume_slider.setValue(20)
        dlg.sound_preview_btn.click()
        self.assertEqual(self.backend.play.call_args[0], (sn.builtin_path("wechat_ethereal"), 0.2))

    def test_row_combos_default_to_follow_global_and_save(self):
        w = self.make_window(**WATCH_CFG)
        dlg = self.dialog(w)
        self.assertEqual(dlg.fav_sound_combos[0].currentData(), "wechat_crisp")
        self.assertEqual(dlg.fav_sound_combos[1].currentText(), "默认 (全局: 微信-优雅)")
        self.assertEqual(dlg.watch_sound_combos[0].currentData(), "wechat_cute")
        self.assertEqual(dlg.watch_sound_combos[1].currentData(), "mute")     # member watch default
        self.assertEqual(dlg.watch_sound_combos[1].count(), 10)
        dlg.watch_sound_combos[1].setCurrentIndex(dlg.watch_sound_combos[1].findData("wechat_playful"))
        dlg.fav_sound_combos[0].setCurrentIndex(dlg.fav_sound_combos[0].findData("default"))   # back to global
        settings = dlg.get_settings()
        self.assertEqual(settings["member_watches"][1]["sound"], "wechat_playful")
        self.assertEqual(settings["member_watches"][0]["sound"], "wechat_cute")
        self.assertNotIn("sound", settings["favorite_channels"][0])

    def test_row_pick_previews_that_tone(self):
        w = self.make_window(**WATCH_CFG)
        dlg = self.dialog(w)
        combo = dlg.fav_sound_combos[1]
        combo.setCurrentIndex(combo.findData("wechat_lively"))
        combo.activated.emit(combo.currentIndex())
        self.assertEqual(self.backend.play.call_args[0][0], sn.builtin_path("wechat_lively"))

    def test_imported_sound_joins_every_dropdown_and_deleting_falls_back(self):
        w = self.make_window(**WATCH_CFG)
        dlg = self.dialog(w)
        entry = self.import_wav(dlg, "Bell")
        choice = "custom:" + entry["id"]
        index = dlg.sound_choice_combo.findData(choice)
        self.assertGreaterEqual(index, 0)
        self.assertEqual(dlg.sound_choice_combo.itemText(index), "本地-Bell")
        self.assertGreaterEqual(dlg.fav_sound_combos[0].findData(choice), 0)
        combo = dlg.watch_sound_combos[1]
        combo.setCurrentIndex(combo.findData(choice))
        self.assertEqual(dlg.get_settings()["member_watches"][1]["sound"], choice)
        self.library.delete(choice)
        dlg.refresh_sound_combos()
        self.assertEqual(combo.currentData(), "default")

    def test_library_dialog_import_preview_delete_and_ffmpeg_error(self):
        w = self.make_window()
        dlg = self.dialog(w)
        lib_dlg = ui.SoundLibraryDialog(dlg, self.library, w.sound, dlg.sound_config)
        self.addCleanup(lib_dlg.deleteLater)
        self.assertEqual(lib_dlg.sound_list.item(0).text(), "还没有导入的声音")
        lib_dlg.set_source(write_wav(self.tmp / "chime.wav", 0.8))
        self.assertEqual(lib_dlg.name_input.text(), "chime")
        entry = lib_dlg.do_import()
        self.assertEqual(lib_dlg.status_label.text(), "已导入：chime")
        self.assertEqual(lib_dlg.selected_choice(), "custom:" + entry["id"])
        self.assertTrue(lib_dlg.preview_selected())
        self.assertEqual(self.backend.play.call_args[0][0], self.library.path_for("custom:" + entry["id"]))
        # mp3 without ffmpeg: a clear message, no crash
        mp3 = self.tmp / "song.mp3"
        mp3.write_bytes(b"ID3")
        lib_dlg.set_source(str(mp3))
        self.assertIsNone(lib_dlg.do_import())
        self.assertIn("ffmpeg", lib_dlg.status_label.text())
        w.set_ui_language("en")
        self.assertEqual(lib_dlg.import_btn.text(), "Import")
        self.assertTrue(lib_dlg.delete_selected())
        self.assertEqual(self.library.entries(), [])

    def test_manage_button_opens_library_and_refreshes(self):
        w = self.make_window()
        dlg = self.dialog(w)
        with patch.object(ui.SoundLibraryDialog, "exec",
                          lambda d: self.library.import_sound(write_wav(self.tmp / "x.wav", 0.5), "X")):
            lib_dlg = dlg.open_sound_library()
        self.addCleanup(lib_dlg.deleteLater)
        self.assertEqual(dlg.sound_choice_combo.count(), 9)

    def test_sound_labels_follow_language(self):
        w = self.make_window(**WATCH_CFG)
        dlg = self.dialog(w)
        w.set_ui_language("en")
        self.assertEqual(dlg.sound_enable_check.text(), "Play a sound for new messages")
        self.assertEqual(dlg.sound_manage_btn.text(), "Manage / import sounds")
        self.assertEqual(dlg.row_labels["sound_choice"].text(), "Default tone:")
        self.assertEqual(dlg.sound_choice_combo.currentText(), "Chat - Elegant")
        self.assertEqual(dlg.fav_sound_combos[1].currentText(), "Default (global: Chat - Elegant)")
        self.assertEqual(dlg.fav_sound_combos[0].currentData(), "wechat_crisp")     # value kept
        w.set_ui_language("fr")
        self.assertEqual(dlg.watch_sound_combos[0].currentText(), "Chat - Mignon")


class TestSoundResetAndPopups(WindowCase):
    def test_reset_restores_every_sound_default(self):
        w = self.make_window(sound_enabled=False, sound_quiet_mute=False, sound_volume=15,
                             sound_choice="wechat_lively", **{k: v for k, v in WATCH_CFG.items() if k != "sound_choice"})
        dlg = self.dialog(w)
        dlg.watch_sound_combos[1].setCurrentIndex(dlg.watch_sound_combos[1].findData("wechat_blocks"))
        self.assertEqual(dlg.sound_reset_btn.text(), "重置")
        dlg.sound_reset_btn.click()
        self.backend.play.assert_not_called()                       # reset is silent
        settings = dlg.get_settings()
        self.assertEqual({k: settings[k] for k in ui.SOUND_DEFAULTS},
                         {"sound_enabled": True, "sound_quiet_mute": True, "sound_volume": 70,
                          "sound_choice": "wechat_default"})
        for combo in dlg.watch_sound_combos:
            self.assertEqual(combo.currentData(), "mute")
        for combo in dlg.fav_sound_combos:
            self.assertEqual(combo.currentData(), "default")
        self.assertTrue(all(r["sound"] == "mute" for r in settings["member_watches"]))
        self.assertTrue(all("sound" not in r for r in settings["favorite_channels"]))
        # the watch / favourite rows themselves are untouched
        self.assertEqual(settings["favorite_channels"][0]["channel_id"], FAV)
        self.assertEqual(settings["member_watches"][0]["members"], "alice")

    def test_reset_label_in_three_languages(self):
        w = self.make_window()
        dlg = self.dialog(w)
        for code, text in (("en", "Reset"), ("fr", "Réinitialiser"), ("zh", "重置")):
            w.set_ui_language(code)
            self.assertEqual(dlg.sound_reset_btn.text(), text)

    def test_tone_popups_use_the_glass_theme(self):
        for theme in ("light", "dark"):
            w = self.make_window(theme=theme, **WATCH_CFG)
            dlg = self.dialog(w)
            popup = ui.pal(theme)["popup"]
            for combo in [dlg.sound_choice_combo] + dlg.watch_sound_combos[:2] + dlg.fav_sound_combos[:2]:
                self.assertIn("QAbstractItemView::item:hover", combo.styleSheet())
                self.assertIn(popup, combo.view().styleSheet())
                self.assertIn(popup, combo.view().parentWidget().styleSheet())
            # live theme switch re-styles the popups
            other = "dark" if theme == "light" else "light"
            dlg.restyle(other)
            self.assertIn(ui.pal(other)["popup"], dlg.watch_sound_combos[0].view().styleSheet())

    def test_row_containers_do_not_leak_transparent_background(self):
        w = self.make_window()
        dlg = self.dialog(w)
        self.assertTrue(dlg.watch_rows_widget.styleSheet().startswith("QWidget#WatchRows"))
        self.assertTrue(dlg.fav_rows_widget.styleSheet().startswith("QWidget#FavRows"))


if __name__ == "__main__":
    unittest.main()
