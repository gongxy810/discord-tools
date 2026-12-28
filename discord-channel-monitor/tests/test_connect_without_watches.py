"""A valid token connects even when nothing is monitored yet, and the status light tells the
connection state only: green = connected, red = rejected / cooling down / failed / disconnected."""
import time
from unittest.mock import patch

import i18n
import ui_window as ui
from discord_listener import AUTH_REJECTED_STATUSES, DiscordGatewayClient
from window_case import WindowCase, msg

RED, GREEN = "#F43F5E", ui.LIVE_GREEN
EMPTY = {"channel_ids": "", "member_watches": [], "favorite_channels": []}
READY = {"user": {"id": "42", "username": "small_account", "global_name": "Small", "avatar": "a" * 32}}
CONNECTED = "🟢 已连接，Discord 频道实时监控中"


class TestConnectWithoutWatches(WindowCase):
    def window(self, **cfg):
        w = self.make_window(**dict(EMPTY, **cfg))
        ui.DiscordGatewayClient.reset_mock()
        self.addCleanup(i18n.set_language, "zh")
        return w

    def save_settings(self, w, **new):
        with patch.object(ui, "SettingsDialog") as dialog:       # building the real one is slow
            dialog.return_value.exec.return_value = 1
            dialog.return_value.saved_size.return_value = {}
            dialog.return_value.get_settings.return_value = new
            w.show_settings()

    def finish_probe(self, w):
        deadline = time.monotonic() + 5
        while w._probing and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertFalse(w._probing)

    def client_args(self):
        ui.DiscordGatewayClient.assert_called_once()
        ui.DiscordGatewayClient.return_value.start.assert_called_once()
        return ui.DiscordGatewayClient.call_args.kwargs

    def test_valid_token_without_channels_or_members_turns_green_with_avatar_and_name(self):
        w = self.window()
        self.save_settings(w, theme="light")               # neither token nor lists changed
        args = self.client_args()
        self.assertEqual(args["token"], "offline-test")
        self.assertNotEqual(w._status_color, RED)           # connecting is not a failure
        self.assertEqual(w.edge_label.dot_color, w._status_color)

        args["on_event_callback"]("READY", READY)           # as the listener does: profile, then status
        args["on_status_callback"](CONNECTED)
        self.app.processEvents()
        self.assertEqual(w._status_color, GREEN)
        self.assertEqual(w.title_lbl.full_text(), "Small")
        self.assertTrue(w.header_icon.connected)
        self.assertTrue(w.edge_label.shows_avatar)
        self.assertIn("/avatars/42/", w._self_avatar_url)
        self.assertTrue(w.connection_notice.isHidden())
        self.assertTrue(w.recover_btn.isHidden())
        self.assertFalse(w.empty_hint.isHidden())           # the empty list is said in the message area

    def test_the_empty_hint_disappears_with_the_first_monitored_channel(self):
        w = self.window()
        w.start_monitoring(reset_safety=True)
        self.assertFalse(w.empty_hint.isHidden())
        self.save_settings(w, channel_ids="123")
        self.assertTrue(w.empty_hint.isHidden())
        self.save_settings(w, token="", channel_ids="")
        self.assertTrue(w.empty_hint.isHidden())            # no token: the notice says so instead

    def test_nothing_is_forwarded_while_nothing_is_monitored(self):
        w = self.window()
        w.start_monitoring(reset_safety=True)
        args = self.client_args()
        client = DiscordGatewayClient("", args["target_channel_ids"], lambda m: None,
                                      message_filter=args["message_filter"], auto_fetch_build_number=False)
        self.assertFalse(client.wants_message(msg(1)))
        w.handle_incoming_signal(msg(1))
        self.assertEqual(w.history.channels(), [])

    def test_history_round_without_channels_is_a_success_without_requests(self):
        w = self.window()
        w.start_monitoring(reset_safety=True)
        with patch.object(ui, "discord_page_fetcher") as fetch:
            w._connection_status(w._generation, CONNECTED)
            w._history_executor.submit(lambda: None).result(5)
            self.app.processEvents()
        fetch.assert_not_called()
        self.assertTrue(w._history_ok)
        self.assertEqual(w._status_color, GREEN)

    def test_rejected_token_is_red_and_not_resubmitted_by_saving(self):
        for code in (4003, 4004):
            with self.subTest(code=code):
                w = self.window()
                w.start_monitoring(reset_safety=True)
                w._connection_status(w._generation, AUTH_REJECTED_STATUSES[code])
                ui.DiscordGatewayClient.reset_mock()
                self.assertEqual(w._status_color, RED)
                self.assertFalse(w.edge_label.shows_avatar)
                self.assertEqual(w.edge_label.dot_color, w.edge_label.UNREAD_RED)
                self.save_settings(w, theme="light")
                ui.DiscordGatewayClient.assert_not_called()
                self.assertEqual(w._status_color, RED)

    def test_new_token_in_cooldown_is_checked_first_and_only_failures_are_red(self):
        for status, http, red in (("ok", 200, False), ("rejected", 401, True), ("rejected", 403, True),
                                  ("rate_limited", 429, True), ("error", None, True)):
            with self.subTest(status=status, http=http):
                w = self.window()
                w._connection_status(w._generation, AUTH_REJECTED_STATUSES[4004])
                ui.DiscordGatewayClient.reset_mock()
                with patch.object(ui, "probe_discord_token", return_value={
                        "status": status, "http_status": http, "retry_after": 30}) as probe:
                    self.save_settings(w, token="offline-other")
                    self.assertNotEqual(w._status_color, RED)       # still checking
                    self.finish_probe(w)
                probe.assert_called_once()
                self.assertEqual(ui.DiscordGatewayClient.called, not red)
                self.assertEqual(w._status_color == RED, red)

    def test_a_dropped_gateway_is_red(self):
        w = self.window()
        for text in ("🟡 断开 (timeout)，10秒后重连 (1/5)", "🟡 等待网络恢复：连续失败 5 次 (timeout)，5分钟后自动尝试"):
            w.update_status(CONNECTED)
            w.update_status(text)
            self.assertEqual(w._status_color, RED)
