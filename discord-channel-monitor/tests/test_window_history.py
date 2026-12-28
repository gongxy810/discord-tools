import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from PyQt6.QtWidgets import QApplication

import ui_window as ui
from history_store import HistoryStore
from test_history_store import NOW, message


def signal(index):
    """A message in the configured channel group '123'."""
    result = message(index)
    result['content'] = f'group message {index}'
    return result


class TestWindowHistory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patches = [
            patch.object(ui, 'HISTORY_DB_PATH', str(Path(self.tmp.name) / 'history.sqlite3')),
            patch.object(ui, 'load_config', return_value={
                'token': 'offline-test', 'channel_ids': '123', 'fixed_expanded': True,
                'member_watches': [{'guild_id': '777', 'members': 'alice, 42', 'channel_id': ''},
                                   {'guild_id': '888', 'members': 'bob', 'channel_id': ''}]}),
            patch.object(ui.DiscordChannelMonitorWindow, 'bring_to_front'),
            # Never reach the real Discord API (or the shared request budget) from tests.
            patch.object(ui, 'discord_json_fetcher', return_value=lambda path: None),
            # No real image downloads; image cache in the temp dir.
            patch.object(ui, 'IMAGE_CACHE_DIR', Path(self.tmp.name) / 'images'),
            patch.object(ui.ImageCache, '_http_get', staticmethod(lambda url: None)),
            patch.object(ui, 'DiscordGatewayClient'),
        ]
        for extra in (patch.object(ui, 'save_config'),
                      patch.object(ui, 'NAMES_PATH', Path(self.tmp.name) / 'names.json'),
                      patch.object(ui, 'probe_discord_token',
                                   return_value={'status': 'ok', 'http_status': 200, 'retry_after': None}),
                      patch.object(ui.AvatarDownloader, 'get', return_value=None)):
            extra.start()
            self.addCleanup(extra.stop)
        self.mocks = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)
        self.window = ui.DiscordChannelMonitorWindow()
        self.addCleanup(self.window.close)
        # The window connects immediately (always-on); start each test from an idle client.
        self.window._stop_monitoring()
        self.mocks[-1].reset_mock()
        store = self.window.history
        store.visible = lambda channel, *args, **kwargs: HistoryStore.visible(store, channel, NOW, *args, **kwargs)
        store.prune = lambda: HistoryStore.prune(store, NOW)      # the messages are dated around NOW
        self.window.show_toast_popup = lambda *args, **kwargs: None

    def test_halt_survives_scheduler_until_manual_reset(self):
        self.window._pending_messages = [signal(1)]
        self.window._connection_status(self.window._generation, '🔴 已停止自动监听：连续失败 5 次')
        self.assertTrue(self.window._monitoring_halted)
        self.assertEqual(len(self.window.history.visible('123')), 1)
        self.window.check_market_status()
        self.mocks[-1].assert_not_called()
        self.assertEqual(self.window.status_text.text(), '已停止自动监听')
        self.assertFalse(self.window.recover_btn.isHidden())
        self.assertIn('连续失败', self.window.connection_notice.text())
        self.assertTrue(self.window.edge_label.paused)
        self.window.start_monitoring(reset_safety=True)
        self.mocks[-1].assert_called_once()
        self.assertFalse(self.window._monitoring_halted)

    def test_recovery_button_resets_once_and_connected_hides_notice(self):
        self.window._connection_status(self.window._generation, '🔴 已停止自动监听：连接线程异常')
        self.window.recover_btn.click()
        self.mocks[-1].assert_called_once()
        self.assertFalse(self.window._monitoring_halted)
        self.window.update_status('🟢 已连接')
        self.assertTrue(self.window.recover_btn.isHidden())
        self.assertTrue(self.window.connection_notice.isHidden())

    def test_auth_rejection_survives_settings_and_favorites_without_retry(self):
        w = self.window
        w._tray_drop_timer().start()
        w._connection_status(w._generation, ui.AUTH_REJECTED_STATUSES[4004])
        self.assertFalse(w._tray_drop_timer().isActive())
        self.assertEqual(w.status_text.text(), "认证失败")
        self.assertEqual(w.recover_btn.text(), "设置")
        self.assertIn("4004", w.connection_notice.text())
        with patch.object(w, "show_settings") as settings:
            w.recover_btn.click()
            settings.assert_called_once()
        with patch.object(ui.SettingsDialog, "exec", return_value=1), \
                patch.object(ui.SettingsDialog, "get_settings", return_value=dict(w.config, theme="light")):
            w.show_settings()
        self.assertTrue(w.add_favorite("1300000000000000001"))
        w.check_market_status()
        self.assertTrue(w._monitoring_halted)
        self.mocks[-1].assert_not_called()
        with patch.object(ui.SettingsDialog, "exec", return_value=1), \
                patch.object(ui.SettingsDialog, "get_settings", return_value={"token": "offline-new"}):
            w.show_settings()
            self.finish_probe(w)
        self.mocks[-1].assert_called_once()
        self.assertFalse(w._monitoring_halted)
        self.assertFalse(w._auth_rejected)
        self.assertNotIn("rejected_token", w.config)

    def finish_probe(self, window):
        """The credential check runs on its own thread; its answer arrives through the event loop."""
        deadline = time.monotonic() + 5
        while window._probing and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertFalse(window._probing)

    def restart(self, config):
        with patch.object(ui, 'load_config', return_value=config):
            window = ui.DiscordChannelMonitorWindow()
        self.addCleanup(window.close)
        return window

    def test_a_rejected_token_is_not_submitted_after_a_restart(self):
        for code in (4003, 4004):
            with self.subTest(code=code):
                w = self.window
                w._connection_status(w._generation, ui.AUTH_REJECTED_STATUSES[code])
                self.assertNotIn(w.config["token"], str(w.config["rejected_token"]))
                self.assertGreater(w.config["rejected_token"]["rejected_at"], 0)
                self.assertGreater(
                    w.config["rejected_token"]["cooldown_until"],
                    w.config["rejected_token"]["rejected_at"],
                )
                saved = dict(w.config)
                self.mocks[-1].reset_mock()
                again = self.restart(dict(saved))
                self.mocks[-1].assert_not_called()
                self.assertTrue(again._auth_rejected)
                self.assertIn(str(code), again.connection_notice.text())
                self.assertEqual(again.recover_btn.text(), "设置")
                self.assertFalse(again.recover_btn.isHidden())
                again.check_market_status()
                self.mocks[-1].assert_not_called()
                other = self.restart(dict(saved, token="offline-new"))
                self.finish_probe(other)
                self.mocks[-1].assert_called_once()
                self.assertFalse(other._auth_rejected)
                self.assertNotIn("rejected_token", other.config)
                # Switching back to the previously rejected token is still blocked.
                with patch.object(ui.SettingsDialog, "exec", return_value=1), \
                        patch.object(ui.SettingsDialog, "get_settings", return_value={"token": saved["token"]}):
                    other.show_settings()
                self.mocks[-1].assert_called_once()
                self.assertTrue(other._auth_rejected)

    def test_new_token_during_cooldown_uses_single_probe_before_identify(self):
        w = self.window
        w._connection_status(w._generation, ui.AUTH_REJECTED_STATUSES[4003])
        self.mocks[-1].reset_mock()
        # Probe rejects the replacement token: persisted, Gateway never started.
        with patch.object(ui, "probe_discord_token",
                          return_value={"status": "rejected", "http_status": 401, "retry_after": None}) as probe, \
                patch.object(ui.SettingsDialog, "exec", return_value=1), \
                patch.object(ui.SettingsDialog, "get_settings", return_value={"token": "offline-bad-2"}):
            w.show_settings()
            self.finish_probe(w)
        probe.assert_called_once()
        self.mocks[-1].assert_not_called()
        self.assertTrue(w._auth_rejected)
        self.assertEqual(w.config["rejected_token"]["source"], "http_probe")
        self.assertEqual(w.config["rejected_token"]["code"], 401)
        # Probe rate-limited: halted without hitting Gateway IDENTIFY.
        with patch.object(ui, "probe_discord_token",
                          return_value={"status": "rate_limited", "http_status": 429, "retry_after": 30}) as probe, \
                patch.object(ui.SettingsDialog, "exec", return_value=1), \
                patch.object(ui.SettingsDialog, "get_settings", return_value={"token": "offline-wait"}):
            w.show_settings()
            self.finish_probe(w)
        probe.assert_called_once()
        self.mocks[-1].assert_not_called()
        self.assertTrue(w._monitoring_halted)
        self.assertIn("429", w.connection_notice.text())
        self.assertEqual(w.status_text.text(), "冷却中")
        self.assertEqual(w.recover_btn.text(), "恢复连接")
        # Probe error: halted without entering Gateway IDENTIFY loop.
        with patch.object(ui, "probe_discord_token",
                          return_value={"status": "error", "http_status": None, "retry_after": None}) as probe, \
                patch.object(ui.SettingsDialog, "exec", return_value=1), \
                patch.object(ui.SettingsDialog, "get_settings", return_value={"token": "offline-neterr"}):
            w.show_settings()
            self.finish_probe(w)
        probe.assert_called_once()
        self.mocks[-1].assert_not_called()
        self.assertTrue(w._monitoring_halted)
        self.assertEqual(w.status_text.text(), "探测失败")
        self.assertIn("探测失败", w.connection_notice.text())
        self.assertFalse(w.connection_notice.isHidden())

    def test_probe_is_announced_does_not_block_and_is_dropped_by_a_newer_start(self):
        w = self.window
        w._connection_status(w._generation, ui.AUTH_REJECTED_STATUSES[4003])
        self.mocks[-1].reset_mock()
        release = threading.Event()
        self.addCleanup(release.set)

        def slow_probe(token, **kwargs):
            release.wait(5)
            return {"status": "ok", "http_status": 200, "retry_after": None}
        with patch.object(ui, "probe_discord_token", side_effect=slow_probe) as probe:
            w._auth_rejected = False
            w.config["token"] = "offline-slow"
            w.start_monitoring(reset_safety=True)              # returns while the check still runs
            self.assertTrue(w._probing)
            self.assertEqual(w.status_text.text(), "探测中")
            self.assertEqual(w.connection_notice.text(), ui.PROBING_STATUS)
            self.assertFalse(w.connection_notice.isHidden())
            w.check_market_status()                            # the minute tick starts no second one
            self.assertEqual(probe.call_count, 1)
            stale = w._generation
            w._stop_monitoring()
            w._probe_done(stale, {"status": "ok"})
        self.mocks[-1].assert_not_called()

    def test_every_state_but_connected_is_spelled_out(self):
        w = self.window
        w.start_monitoring(reset_safety=True)
        self.assertEqual(w.connection_notice.text(), ui.CONNECTING_STATUS)
        self.assertEqual(w.status_text.text(), "连接中")
        self.assertFalse(w.connection_notice.isHidden())
        self.assertTrue(w.recover_btn.isHidden())
        w.update_status("🟢 已连接，Discord 频道实时监控中")
        self.assertTrue(w.connection_notice.isHidden())
        self.mocks[-1].reset_mock()
        w.config["token"] = ""
        w.start_monitoring(reset_safety=True)
        self.assertEqual(w.connection_notice.text(), ui.NO_TOKEN_STATUS)
        self.assertFalse(w.connection_notice.isHidden())
        self.assertEqual(w.status_text.text(), "未填 Token")
        self.assertEqual(w._status_color, "#64748B")            # nothing failed: no red light
        self.assertEqual(w.recover_btn.text(), "设置")
        self.assertFalse(w.recover_btn.isHidden())
        with patch.object(w, "show_settings") as settings:
            w.recover_btn.click()
            settings.assert_called_once()
        self.mocks[-1].assert_not_called()

    def test_history_pause_survives_gateway_resume(self):
        self.window._history_guard['reason'] = 'HTTP 429 自动补齐已暂停'
        self.window._loading_history = True
        self.window._pending_messages = [signal(1)]
        with patch.object(self.window._history_executor, 'submit') as submit:
            self.window._connection_status(self.window._generation, '🟢 会话已恢复')
            submit.assert_not_called()
        self.assertFalse(self.window._loading_history)
        self.assertFalse(self.window._history_ok)
        self.assertEqual(len(self.window.history.visible('123')), 1)
        self.assertEqual(self.window.status_text.text(), '补齐已暂停')
        self.window.start_monitoring(reset_safety=True)
        self.assertEqual(self.window._history_guard['reason'], '')

    def test_network_cooldown_does_not_halt_or_start_another_client(self):
        self.window._connection_status(self.window._generation, '🟡 等待网络恢复：5分钟后自动尝试')
        self.assertFalse(self.window._monitoring_halted)
        self.assertEqual(self.window.status_text.text(), '等待恢复')
        self.assertFalse(self.window.connection_notice.isHidden())
        self.assertTrue(self.window.recover_btn.isHidden())
        self.mocks[-1].assert_not_called()
        self.assertFalse(self.window._history_ok)

    def test_quiet_hours_still_connect_and_load_cache(self):
        self.window.config.update(active_hours_enabled=True, active_start='00:00', active_end='00:01')
        self.window.history.save('123', [signal(1)])
        self.window.start_monitoring()
        self.mocks[-1].assert_called_once()
        self.assertEqual(len(self.group_cards()), 1)

    def group_cards(self):
        return [c for c in self.window.signals_container.findChildren(ui.DiscordMessageCard)
                if c.source == 'CUSTOM' and not c.isHidden()]

    def test_buffered_live_message_lands_after_history_once(self):
        self.window.history.save('123', [signal(1)])
        self.window._loading_history = True
        self.window.handle_incoming_signal(signal(2))
        self.window.handle_incoming_signal(signal(2))
        self.assertEqual(len(self.window._pending_messages), 2)
        self.window._history_ready(self.window._generation, self.window._sync_id, True, '')
        self.assertEqual(sorted(c.message['id'] for c in self.group_cards()), [signal(1)['id'], signal(2)['id']])

    def test_live_message_shows_at_once_during_the_catch_up(self):
        w = self.window
        w._loading_history = True
        with patch.object(w, "show_toast_popup") as popup:
            w.handle_incoming_signal(signal(5))
            self.assertEqual([c.message["id"] for c in self.group_cards()], [signal(5)["id"]])
            self.assertEqual((popup.call_count, w.unread_count), (1, 1))
            self.assertEqual(w.history.visible("123"), [])          # stored later: the catch-up must not skip 1-4
            w._rebuild_history()                                    # e.g. a filter changed meanwhile
            self.assertEqual(len(self.group_cards()), 1)
            w.history.save("123", [signal(3)])                      # the catch-up found an older one
            w._history_ready(w._generation, w._sync_id, True, "")
            self.assertEqual((popup.call_count, w.unread_count), (1, 1))          # announced once
        ids = [w.signals_layout.itemAt(i).widget().message["id"] for i in range(2)]
        self.assertEqual(ids, [signal(5)["id"], signal(3)["id"]])
        self.assertEqual(len(w.history.visible("123")), 2)

    def test_older_missed_message_does_not_replace_a_newer_pop_up(self):
        w = self.window
        w._fav_watermark = {"123": int(signal(1)["id"])}
        w.history.save("123", [signal(2), signal(3)])
        w._toasted_ids.add(signal(3)["id"])                     # came in live during the catch-up
        with patch.object(w, "show_toast_popup") as popup, patch.object(w, "bark_push") as phone:
            self.assertEqual([m["id"] for m in w.recover_missed_favorites()], [signal(2)["id"]])
            popup.assert_not_called()
            phone.assert_called_once()                          # still reaches the phone
            self.assertEqual(w.unread_count, 1)
            w._fav_watermark = {"123": int(signal(1)["id"])}
            w._toasted_ids.clear()
            w.recover_missed_favorites()
            popup.assert_called_once()

    def test_first_screen_at_once_then_the_older_cards_in_order(self):
        w = self.window
        w.history.save("123", [signal(i) for i in range(1, 80)])
        order = []
        with patch.object(w, "_connect", side_effect=lambda: order.append("connect")), \
                patch.object(w, "FIRST_CARDS", 10), patch.object(w, "BACKLOG_STEP_MS", 1):
            build = w._rebuild_history
            with patch.object(w, "_rebuild_history", side_effect=lambda **k: (order.append("list"), build(**k))):
                w.start_monitoring()
            self.assertEqual(order, ["connect", "list"])
            self.assertEqual(len(self.group_cards()), 10)
            w.handle_incoming_signal(signal(90))                    # live, before the rest is there
            w.handle_incoming_signal(signal(20))                    # already listed, still without a card
            for _ in range(500):
                if not w._card_backlog:
                    break
                self.app.processEvents()
        ids = [int(w.signals_layout.itemAt(i).widget().message["id"]) for i in range(w.signals_layout.count() - 1)]
        self.assertEqual(ids, [int(signal(i)["id"]) for i in [90, *range(79, 0, -1)]])

    def test_quick_catch_up_does_not_build_the_rest_at_once(self):
        w = self.window
        w.history.save("123", [signal(i) for i in range(1, 80)])
        with patch.object(w, "_connect"), patch.object(w, "FIRST_CARDS", 10), patch.object(w, "BACKLOG_STEP_MS", 1):
            w.start_monitoring()
            w.history.save("123", [signal(85)])                     # found by the catch-up
            w._loading_history = True
            w._history_ready(w._generation, w._sync_id, True, "")
            self.assertLess(len(self.group_cards()), 20)
            for _ in range(500):
                if not w._card_backlog:
                    break
                self.app.processEvents()
        ids = [int(w.signals_layout.itemAt(i).widget().message["id"]) for i in range(w.signals_layout.count() - 1)]
        self.assertEqual(ids, [int(signal(i)["id"]) for i in [85, *range(79, 0, -1)]])

    def test_clearing_or_closing_drops_the_unfinished_list(self):
        w = self.window
        w.history.save("123", [signal(i) for i in range(1, 60)])
        w.start_monitoring()
        self.assertTrue(w._card_backlog)
        w.clear_messages()
        self.assertEqual((w._card_backlog, self.group_cards()), ([], []))
        w._card_backlog = [(signal(1), False)]
        w._closing = True
        w._build_backlog()
        self.assertEqual(self.group_cards(), [])

    def test_network_back_reaches_the_client(self):
        w = self.window
        online, offline = ui.QNetworkInformation.Reachability.Online, ui.QNetworkInformation.Reachability.Disconnected
        w.dc_client = client = Mock()
        w._reachability_changed(offline)
        client.network_restored.assert_not_called()
        w._reachability_changed(online)
        client.network_restored.assert_called_once()
        w.dc_client = None
        w._reachability_changed(online)                             # halted or no token: nothing to wake

    def test_unconfigured_channels_and_members_are_ignored(self):
        other = signal(1)
        other['channel_id'] = '999'
        self.window.handle_incoming_signal(other)
        self.assertEqual(self.group_cards(), [])
        self.assertEqual(self.window.history.channels(), [])

    def test_minute_tick_never_disconnects(self):
        from unittest.mock import Mock
        client = Mock()
        self.window.dc_client = client
        self.window.check_market_status()
        client.stop.assert_not_called()
        self.assertIs(self.window.dc_client, client)

    def test_stale_worker_completion_is_ignored(self):
        self.window._loading_history = True
        self.window._history_ready(self.window._generation - 1, self.window._sync_id, True, '')
        self.assertTrue(self.window._loading_history)

    def member_message(self, index, guild, username, channel='555'):
        result = message(index)
        result.update(channel_id=channel, guild_id=guild, content=f'hello {index}',
                      author={'id': str(1000 + index), 'username': username},
                      attachments=[{'filename': 'a.png', 'url': 'https://cdn.example/a.png'}])
        return result

    def member_cards(self):
        return [c for c in self.window.signals_container.findChildren(ui.DiscordMessageCard) if c.source == 'MEMBER']

    def test_member_messages_from_any_channel_are_shown_and_filtered(self):
        self.window.handle_incoming_signal(self.member_message(1, '777', 'alice'))
        self.window.handle_incoming_signal(self.member_message(2, '888', 'bob', channel='556'))
        self.window.handle_incoming_signal(self.member_message(3, '777', 'stranger'))
        self.window.handle_incoming_signal(self.member_message(4, '999', 'alice'))
        cards = self.member_cards()
        self.assertEqual(sorted(c.author_name for c in cards), ['alice', 'bob'])
        self.window.server_filter_combo.setCurrentIndex(self.window.server_filter_combo.findData('888'))
        self.window.apply_source_filter()          # flush the debounced pass
        self.assertEqual([c.author_name for c in cards if not c.isHidden()], ['bob'])
        self.window.server_filter_combo.setCurrentIndex(0)
        self.window.apply_source_filter()          # flush the debounced pass
        self.window.member_filter_combo.setCurrentIndex(self.window.member_filter_combo.findData('alice'))
        self.window.apply_source_filter()          # flush the debounced pass
        self.assertEqual([c.author_name for c in cards if not c.isHidden()], ['alice'])
        # Member messages survive a rebuild from the local store.
        self.window.member_filter_combo.setCurrentIndex(0)
        self.window.apply_source_filter()          # flush the debounced pass
        self.window._rebuild_history()
        self.assertEqual(len([c for c in self.member_cards() if not c.isHidden()]), 2)

    def test_settings_dialog_save_or_cancel_keeps_window(self):
        self.window.show()
        for accept in (True, False):
            with patch.object(ui.SettingsDialog, 'exec', return_value=accept):
                self.window.show_settings()
            self.assertTrue(self.window.isVisible())
            self.assertFalse(self.window._compact)

    def test_auto_hide_off_by_default_and_controls_present(self):
        self.assertTrue(self.window._pinned)
        self.assertEqual(self.window.min_btn.text(), '−')
        self.assertEqual(self.window.close_btn.text(), '×')
        self.assertFalse(self.window.windowFlags() & ui.Qt.WindowType.Tool == ui.Qt.WindowType.Tool)

    def test_quit_stops_client_and_quits_app(self):
        from unittest.mock import Mock
        client = Mock(_thread=None)
        self.window.dc_client = client
        with patch.object(ui.QApplication, 'quit') as quit_:
            self.window.quit_app()
        client.stop.assert_called_once()
        quit_.assert_called()
        self.assertFalse(self.window._hover_timer.isActive())

    def test_member_messages_persist_beyond_history_window_until_cleared(self):
        old = self.member_message(1, '777', 'alice')
        old['timestamp'] = '2020-01-02T15:00:00+00:00'  # far outside the 3-session window
        self.window.handle_incoming_signal(old)
        self.window.handle_incoming_signal(self.member_message(2, '888', 'bob'))
        self.window._rebuild_history()  # e.g. reconnect / day change
        live = [c for c in self.member_cards() if not c.isHidden()]
        self.assertEqual(len(live), 2)
        self.assertNotEqual(live[0].accent, live[1].accent)
        self.window.clear_messages()
        self.assertEqual([c for c in self.member_cards() if not c.isHidden()], [])
        self.window.handle_incoming_signal(self.member_message(3, '777', 'alice'))
        self.assertEqual(len([c for c in self.member_cards() if not c.isHidden()]), 1)

    def test_names_replace_ids_in_cards_and_filters(self):
        self.window.names.update_from_event('GUILD_CREATE', {'id': '777', 'name': 'Alpha Server',
                                                             'channels': [{'id': '555', 'name': 'trades'}]})
        data = self.member_message(1, '777', 'alice')
        data['member'] = {'nick': 'Alice Nick'}
        self.window.handle_incoming_signal(data)
        self.window._names_updated()
        card = [c for c in self.member_cards() if not c.isHidden()][0]
        texts = [w.text() for w in card.findChildren(ui.QLabel)]
        self.assertIn('Alpha Server · #trades', texts)
        self.assertIn('Alice Nick', texts)
        self.assertTrue(any(t.endswith(' ET') for t in texts))
        combo = self.window.server_filter_combo
        self.assertEqual(combo.itemText(combo.findData('777')), 'Alpha Server')
        member_combo = self.window.member_filter_combo
        self.assertEqual(member_combo.itemText(member_combo.findData('alice')), 'Alice Nick')

    def test_toast_persistent_mode_closes_only_on_x(self):
        toast = ui.MessageToast(self.window, ui.custom_message_toast(self.member_message(1, '777', 'alice')), '01-01 10:00:00',
                                duration_ms=ui.toast_duration_ms({'toast_duration': 0}))   # 一直常驻
        self.assertFalse(toast.hide_timer.isActive())
        toast.show()
        toast.close_button.click()
        self.assertFalse(toast.isVisible())

    def test_quiet_hours_mute_toast_but_keep_message_and_status(self):
        shown = []
        self.window.show_toast_popup = ui.DiscordChannelMonitorWindow.show_toast_popup.__get__(self.window)
        with patch.object(ui, 'MessageToast', side_effect=lambda *a, **k: shown.append(a) or __import__('unittest.mock').mock.Mock(**{'height.return_value': 76}), SIZE=ui.MessageToast.SIZE):
            self.window.config.update(active_hours_enabled=True, active_start='00:00', active_end='00:01', quiet_hide_toast=True)
            self.window.handle_incoming_signal(self.member_message(1, '777', 'alice'))
            self.assertEqual(shown, [])
            self.assertEqual(len([c for c in self.member_cards() if not c.isHidden()]), 1)
            self.window.update_status('🟢 已连接')
            self.assertEqual(self.window.status_text.text(), '静默监听')
            self.window.config.update(active_hours_enabled=False)
            self.window.handle_incoming_signal(self.member_message(2, '777', 'alice'))
            self.assertEqual(len(shown), 1)
            self.window.update_status('🟢 已连接')
            self.assertEqual(self.window.status_text.text(), '监听中')

    def test_connected_requests_names_for_cards_loaded_from_history(self):
        self.window.history.save('555', [self.member_message(1, '777', 'alice')])
        self.window._rebuild_history()
        with patch.object(self.window, '_request_names') as request, \
                patch.object(self.window._history_executor, 'submit'):
            self.window._connection_status(self.window._generation, '🟢 已连接')
        guilds, channels, _users = request.call_args[0][:3]
        self.assertIn('777', guilds)
        self.assertIn('555', channels)

    def test_card_shows_server_icon_left_of_server_name(self):
        self.window.handle_incoming_signal(self.member_message(1, '777', 'alice'))
        card = [c for c in self.member_cards() if not c.isHidden()][0]
        self.assertIsNotNone(card.guild_icon_label)
        self.assertFalse(card.guild_icon_label.pixmap().isNull())  # placeholder tile until an icon exists

    def test_settings_rows_follow_spinbox_and_keep_typed_values(self):
        dlg = ui.SettingsDialog(self.window, self.window.config)
        self.assertEqual(dlg.watch_count_spin.value(), 8)
        self.assertEqual(len(dlg.watch_inputs), 8)
        dlg.watch_count_spin.setValue(5)
        dlg.watch_inputs[3][0].setText('4444')
        dlg.watch_count_spin.setValue(2)
        self.assertEqual(len(dlg.watch_inputs), 2)
        dlg.watch_count_spin.setValue(10)
        self.assertEqual(dlg.watch_inputs[3][0].text(), '4444')
        settings = dlg.get_settings()
        self.assertEqual(settings['watch_slots'], 10)
        self.assertEqual(len(settings['member_watches']), 10)
        self.assertLessEqual(dlg.watch_scroll.height(), 220)

if __name__ == '__main__':
    unittest.main()
