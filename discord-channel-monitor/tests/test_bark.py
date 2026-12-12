"""Bark push: config/env resolution, request building, async (non-blocking) sending and the
alert triggers. Offline: every HTTP call goes to a fake session; keys are fake."""
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import bark_notifier as bark

try:
    from test_signals_toast_settings import WindowCase
except ImportError:
    from tests.test_signals_toast_settings import WindowCase
import ui_window as ui

FAKE_KEY = "FakeKeyForTests01"
FAV = "1100000000000000900"
OTHER = "1100000000000000901"


class FakeResponse:
    def __init__(self, status=200):
        self.status_code = status


class FakeSession:
    """Records posts; optionally blocks until released, or raises."""

    def __init__(self, status=200, block=None, error=None):
        self.calls, self.status, self.block, self.error = [], status, block, error
        self.done = threading.Event()
        self.thread_names = []

    def post(self, url, json=None, timeout=None):
        self.thread_names.append(threading.current_thread().name)
        self.calls.append((url, json, timeout))
        try:
            if self.block is not None:
                self.block.wait(5)
            if self.error:
                raise self.error
            return FakeResponse(self.status)
        finally:
            self.done.set()


def make(cfg, session):
    notifier = bark.BarkNotifier(lambda: cfg, session=session)
    return notifier


class TestBarkConfig(unittest.TestCase):
    def setUp(self):
        import os
        env = mock.patch.dict("os.environ")
        env.start()
        self.addCleanup(env.stop)
        for name in (bark.ENV_KEY, bark.ENV_SERVER):
            os.environ.pop(name, None)

    def test_default_server_and_key(self):
        self.assertEqual(bark.resolve_target({"bark_device_key": FAKE_KEY}), (bark.DEFAULT_SERVER, FAKE_KEY))

    def test_custom_server_without_scheme_and_trailing_slash(self):
        self.assertEqual(bark.resolve_target({"bark_device_key": FAKE_KEY, "bark_server_url": "bark.example.com/"}),
                         ("https://bark.example.com", FAKE_KEY))

    def test_full_push_url_in_key_field(self):
        cfg = {"bark_device_key": f"https://push.example.org:8080/{FAKE_KEY}/title/body"}
        self.assertEqual(bark.resolve_target(cfg), ("https://push.example.org:8080", FAKE_KEY))

    def test_environment_fallback(self):
        import os
        os.environ[bark.ENV_KEY] = FAKE_KEY
        os.environ[bark.ENV_SERVER] = "https://self.example.net"
        self.assertEqual(bark.resolve_target({}), ("https://self.example.net", FAKE_KEY))
        self.assertEqual(bark.resolve_target({"bark_device_key": "OtherKey9876"})[1], "OtherKey9876")   # config wins

    def test_invalid_key_is_rejected(self):
        for key in ("", "a/b", "short", "has space key"):
            self.assertEqual(bark.resolve_target({"bark_device_key": key}), ("", ""))

    def test_level_falls_back(self):
        self.assertEqual(bark.level_of({"bark_level": "critical"}), "critical")
        self.assertEqual(bark.level_of({"bark_level": "loud!"}), bark.DEFAULT_LEVEL)

    def test_mask_hides_key(self):
        self.assertNotIn(FAKE_KEY, bark.mask(FAKE_KEY))
        self.assertEqual(bark.mask("abc"), "…")

    def test_build_request_encodes_and_keeps_text_out_of_url(self):
        url, payload = bark.build_request({"bark_device_key": FAKE_KEY, "bark_level": "active"},
                                          "#alerts / a&b?", "SPX 7000c @ 2.10 #1 50%")
        self.assertEqual(url, f"{bark.DEFAULT_SERVER}/push")
        self.assertEqual(payload["title"], "#alerts / a&b?")
        self.assertEqual(payload["level"], "active")
        self.assertEqual(payload["device_key"], FAKE_KEY)
        self.assertEqual((payload["group"], payload["ttl"]), ("discord", 600))
        self.assertNotIn("sound", payload)
        self.assertNotIn("url", payload)
        json.dumps(payload)                                    # serialisable as-is
        self.assertEqual(bark.build_request({}, "t", "b"), (None, None))

    def test_build_request_optional_fields(self):
        cfg = {"bark_device_key": FAKE_KEY, "bark_group": "spx", "bark_ttl": "0", "bark_sound": "minuet"}
        _url, payload = bark.build_request(cfg, "t", "b", "https://discord.com/channels/1/2/3")
        self.assertEqual((payload["group"], payload["sound"], payload["url"]),
                         ("spx", "minuet", "https://discord.com/channels/1/2/3"))
        self.assertNotIn("ttl", payload)                       # 0 = never expires
        self.assertEqual(bark.ttl_of({"bark_ttl": "junk"}), 600)
        self.assertEqual(bark.ttl_of({"bark_ttl": -5}), 0)

    def test_icon_only_sent_for_https_links(self):
        link = "https://example.com/icon.png"
        def payload(icon):
            return bark.build_request({"bark_device_key": FAKE_KEY, "bark_icon": icon}, "t", "b")[1]
        self.assertEqual(payload(f" {link} ")["icon"], link)
        for bad in ("", None, "http://example.com/icon.png", "icon.png", "https://", "https://[bad", "file:///icon.png"):
            self.assertNotIn("icon", payload(bad))
        self.assertNotIn("icon", bark.build_request({"bark_device_key": FAKE_KEY}, "t", "b")[1])   # older config

    def test_title_template(self):
        def title(template, **kw):
            args = dict(contract="SPX 7000c", status="OPEN", time_str="01-02 10:04:05", template=template)
            return bark.compose("Server · #alerts", "Sam", "text", **dict(args, **kw))[0]
        self.assertEqual(title(""), "Server · #alerts · Sam")
        self.assertEqual(title("🔔 {status} · {contract} · {author}"), "🔔 OPEN · SPX 7000c · Sam")
        self.assertEqual(title("{status} · {contract} · {author}", contract="", status=""), "Sam")
        self.assertEqual(title("{contract}", contract=""), "Server · #alerts · Sam")       # nothing left: default
        self.assertEqual(title("{server} {channel} {nope} {"), "Server #alerts {nope} {")  # typos never raise
        self.assertEqual(bark.compose("#dm", "Sam", "x", template="{server} · {channel}")[0], "#dm")

    def test_old_key_names_are_migrated_by_load_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"token": "offline-test", "bark_key": FAKE_KEY,
                                        "bark_server": "https://bark.example.com"}), "utf-8")
            with mock.patch.object(ui, "CONFIG_PATH", str(path)), \
                    mock.patch.object(ui, "get_default_discord_token", return_value=""):
                cfg = ui.load_config()
        self.assertEqual((cfg["bark_device_key"], cfg["bark_server_url"]), (FAKE_KEY, "https://bark.example.com"))
        self.assertNotIn("bark_key", cfg)
        self.assertEqual((cfg["bark_group"], cfg["bark_ttl"], cfg["bark_level"], cfg["bark_enabled"]),
                         ("discord", 600, "timeSensitive", False))

    def test_file_log_records_failure_without_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state" / "bark.log"
            bark.setup_file_log(str(path))
            handler = bark.log.handlers[0]
            try:
                n = make({"bark_enabled": True, "bark_device_key": FAKE_KEY}, FakeSession(status=400))
                self.assertFalse(n.push("t", "b").result(5))
                n.shutdown()
                text = path.read_text("utf-8")
            finally:
                handler.close()
                bark.log.removeHandler(handler)
                bark.log.propagate = True
        self.assertIn("HTTP 400", text)
        self.assertNotIn(FAKE_KEY, text)

    def test_compose_is_compact(self):
        title, body = bark.compose("Server · #alerts", "trader", "BTO SPX 7000c   @ 2.10\n\nsize small",
                                   "SPX 7000c", "OPEN", "01-02 10:04:05")
        self.assertEqual(title, "Server · #alerts · trader")
        self.assertEqual(body.splitlines()[0], "OPEN · SPX 7000c · 01-02 10:04:05 ET")
        self.assertIn("BTO SPX 7000c @ 2.10 size small", body)
        long_title, long_body = bark.compose("x" * 500, "", "y" * 5000)
        self.assertLessEqual(len(long_title), bark.TITLE_MAX)
        self.assertLessEqual(len(long_body), bark.BODY_MAX)

    def test_defaults_hold_no_key(self):
        self.assertEqual(bark.DEFAULTS["bark_device_key"], "")
        self.assertFalse(bark.DEFAULTS["bark_enabled"])
        example = json.loads((Path(__file__).resolve().parent.parent / "config.example.json").read_text("utf-8"))
        self.assertEqual(example.get("bark_device_key", ""), "")


class TestBarkSending(unittest.TestCase):
    def test_disabled_sends_nothing(self):
        session = FakeSession()
        n = make({"bark_enabled": False, "bark_device_key": FAKE_KEY}, session)
        self.addCleanup(n.shutdown)
        self.assertIsNone(n.push("t", "b"))
        self.assertEqual(session.calls, [])

    def test_enabled_without_key_sends_nothing(self):
        session = FakeSession()
        with mock.patch.dict("os.environ", {bark.ENV_KEY: ""}):
            n = make({"bark_enabled": True, "bark_device_key": ""}, session)
            self.addCleanup(n.shutdown)
            self.assertIsNone(n.push("t", "b"))
        self.assertEqual(session.calls, [])

    def test_push_returns_immediately_and_sends_on_worker_thread(self):
        release = threading.Event()
        session = FakeSession(block=release)
        n = make({"bark_enabled": True, "bark_device_key": FAKE_KEY, "bark_level": "critical"}, session)
        self.addCleanup(n.shutdown)
        start = time.perf_counter()
        future = n.push("title", "body")
        self.assertLess(time.perf_counter() - start, 0.2)      # caller is not held by the slow request
        self.assertFalse(future.done())
        release.set()
        self.assertTrue(future.result(5))
        url, payload, timeout = session.calls[0]
        self.assertEqual(url, f"{bark.DEFAULT_SERVER}/push")
        self.assertEqual(payload["level"], "critical")
        self.assertEqual(timeout, bark.TIMEOUT)
        self.assertLessEqual(timeout, 3)
        self.assertTrue(session.thread_names[0].startswith("bark"))
        self.assertNotEqual(session.thread_names[0], threading.current_thread().name)

    def test_failures_are_logged_quietly_with_masked_key(self):
        for session in (FakeSession(status=500), FakeSession(error=TimeoutError("slow"))):
            n = make({"bark_enabled": True, "bark_device_key": FAKE_KEY}, session)
            self.addCleanup(n.shutdown)
            with self.assertLogs("discord_monitor.bark", "WARNING") as logs:
                self.assertFalse(n.push("t", "b").result(5))
            self.assertNotIn(FAKE_KEY, "\n".join(logs.output))


def fav_msg(i, channel=FAV, content="BTO SPX 7000c @ 2.10"):
    return {"id": str(20_000 + i), "channel_id": channel, "guild_id": "777",
            "timestamp": "2026-01-02T15:04:05+00:00", "content": content,
            "author": {"id": str(3000 + i), "username": "someone"}, "embeds": [], "attachments": []}


class TestBarkTrigger(WindowCase):
    def window(self, **cfg):
        cfg.setdefault("active_hours_enabled", False)
        cfg.setdefault("favorite_channels", [{"channel_id": FAV}])
        w = self.make_window(**cfg)
        self.addCleanup(lambda: [t.close() for t in w.toast_stack()])
        w.bark.push = mock.Mock(return_value=None)
        return w

    def test_favorite_alert_pushes_once(self):
        w = self.window(bark_enabled=True, bark_device_key=FAKE_KEY)
        w.handle_incoming_signal(fav_msg(1))
        w.handle_incoming_signal(fav_msg(1))                   # same id: no second push
        w.bark.push.assert_called_once()
        title, body, _link = w.bark.push.call_args[0]
        self.assertIn("someone", title)
        self.assertIn("SPX 7000c", body)
        self.assertIn("ET", body)
        self.assertEqual(w.bark.push.call_args[0][2], f"https://discord.com/channels/777/{FAV}/20001")

    def test_custom_title_is_used(self):
        w = self.window(bark_enabled=True, bark_device_key=FAKE_KEY, bark_title="{author} · {contract}")
        w.handle_incoming_signal(fav_msg(30))
        self.assertEqual(w.bark.push.call_args[0][0], "someone · SPX 7000c")

    def test_signals_and_strong_rules_push_outside_favorites(self):
        w = self.window(bark_enabled=True, bark_device_key=FAKE_KEY, strong_keywords="urgent", noise_keywords="recap")
        for i, text in ((10, "BTO SPX 7000c @ 2.10"), (11, "urgent: read this"), (12, "nice weather"),
                        (13, "recap: BTO SPX 7000c @ 2.10")):
            w.handle_incoming_signal(fav_msg(i, channel="123", content=text))
        self.assertEqual([c[0][2].rsplit("/", 1)[1] for c in w.bark.push.call_args_list], ["20010", "20011"])

    def test_history_is_never_pushed(self):
        w = self.window(bark_enabled=True, bark_device_key=FAKE_KEY)
        for channel in (FAV, "123"):
            w.handle_incoming_signal(dict(fav_msg(20, channel=channel), _history_load=True))
        w.bark.push.assert_not_called()

    def test_quiet_hours_mute_popups_but_not_push(self):
        # Start == now + 1 h, end == now + 2 h (ET): always outside the active window.
        now = ui.datetime.now(ui.NY_TZ)
        start, end = (f"{(now.hour + h) % 24:02d}:{now.minute:02d}" for h in (1, 2))
        w = self.window(bark_enabled=True, bark_device_key=FAKE_KEY, active_hours_enabled=True,
                        active_start=start, active_end=end, quiet_hide_toast=True)
        self.assertFalse(ui.toasts_allowed(w.config))
        w.handle_incoming_signal(fav_msg(21))                                  # Favorite
        w.handle_incoming_signal(fav_msg(22, channel="123"))                   # trade signal elsewhere
        w.handle_incoming_signal(fav_msg(23, channel="123", content="hello"))  # ordinary chat
        self.assertEqual(w.bark.push.call_count, 2)
        self.assertEqual(w.toast_stack(), [])

    def test_close_signal_is_labelled(self):
        w = self.window(bark_enabled=True, bark_device_key=FAKE_KEY)
        w.handle_incoming_signal(fav_msg(2, content="STOP OUT SPX 7000c"))
        self.assertTrue(w.bark.push.call_args[0][1].startswith("CLOSED"))

    def test_disabled_or_non_favorite_or_noise_does_not_push(self):
        w = self.window(bark_enabled=False, bark_device_key=FAKE_KEY)
        w.handle_incoming_signal(fav_msg(3))
        w.bark.push.assert_not_called()
        w = self.window(bark_enabled=True, bark_device_key=FAKE_KEY)
        w.handle_incoming_signal(fav_msg(4, channel=OTHER))
        w.favorite_popup(fav_msg(5), rule="noise")
        w.bark.push.assert_not_called()

    def test_push_errors_never_break_the_popup(self):
        w = self.window(bark_enabled=True, bark_device_key=FAKE_KEY)
        w.bark.push.side_effect = RuntimeError("boom")
        self.assertTrue(w.favorite_popup(fav_msg(6)))
        self.assertIn(FAV, w._favorite_toasts)

    def test_settings_round_trip_masks_key(self):
        w = self.window(bark_enabled=True, bark_device_key=FAKE_KEY, bark_level="active")
        dialog = ui.SettingsDialog(w, w.config)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.bark_key_input.echoMode(), ui.QLineEdit.EchoMode.Password)
        dialog.bark_server_input.setText(" https://bark.example.com ")
        dialog.bark_group_input.setText("")
        dialog.bark_ttl_spin.setValue(120)
        dialog.bark_sound_input.setText("minuet")
        dialog.bark_icon_input.setText(" https://example.com/icon.png ")
        dialog.bark_title_input.setText("{status} · {author}")
        out = dialog.get_settings()
        self.assertEqual((out["bark_icon"], out["bark_title"]), ("https://example.com/icon.png", "{status} · {author}"))
        self.assertEqual((out["bark_group"], out["bark_ttl"], out["bark_sound"]), ("discord", 120, "minuet"))
        self.assertEqual((out["bark_enabled"], out["bark_level"], out["bark_device_key"], out["bark_server_url"]),
                         (True, "active", FAKE_KEY, "https://bark.example.com"))


if __name__ == "__main__":
    unittest.main()
