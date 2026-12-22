"""Brief Gateway reconnects (Discord's routine OP 7) do not pop a Windows notification,
but still trigger the catch-up of missed messages."""
import os
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import i18n
import ui_window as ui

try:
    from test_sound import WindowCase
except ImportError:
    from tests.test_sound import WindowCase

QUICK = "🟡 快速重连 (OP 7 Reconnect)，2秒后恢复会话"
RESUMED = "🟢 会话已恢复，Discord 频道实时监控中"


class TestReconnectNotice(WindowCase):
    def window(self):
        w = self.make_window()
        w.notify_tray = mock.Mock()
        w._history_executor = mock.Mock()
        w._connection_status(w._generation, "🟢 已连接，Discord 频道实时监控中")
        w._history_executor.reset_mock()
        return w

    def test_quick_reconnect_is_silent_but_catches_up(self):
        w = self.window()
        w._connection_status(w._generation, QUICK)
        self.assertTrue(w._loading_history)                     # live messages wait for the catch-up
        self.assertIsNotNone(w._fav_watermark)
        w._connection_status(w._generation, RESUMED)
        self.assertFalse(w._tray_drop_timer().isActive())
        w.notify_tray.assert_not_called()
        w._history_executor.submit.assert_called_once()        # missed messages are fetched

    def test_long_outage_still_notifies(self):
        w = self.window()
        w._connection_status(w._generation, "🟡 断开 (gaierror errno=11001)，12秒后重连 (1/5)")
        self.assertTrue(w._tray_drop_timer().isActive())
        w._tray_drop_timer().timeout.emit()
        w.notify_tray.assert_called_once()

    def test_status_line_is_translated(self):
        i18n.set_language("en")
        self.addCleanup(i18n.set_language, "zh")
        self.assertEqual(i18n.translate_status(QUICK), "🟡 Quick reconnect (OP 7 Reconnect), resuming the session in 2s")
