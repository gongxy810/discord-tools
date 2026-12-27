import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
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
        w._connection_status(w._generation, ui.AUTH_REJECTED_STATUS)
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
                patch.object(ui.SettingsDialog, "get_settings", return_value=dict(w.config, token="offline-new")):
            w.show_settings()
        self.mocks[-1].assert_called_once()
        self.assertFalse(w._monitoring_halted)
        self.assertFalse(w._auth_rejected)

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
