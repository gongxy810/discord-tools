import unittest
from unittest import mock

import discord_jump as dj

MSG = {"id": "555", "channel_id": "222", "guild_id": "111"}
APP = "discord://-/channels/111/222/555"
WEB = "https://discord.com/channels/111/222/555"


class TestOpenInDesktopApp(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(dj.sys, "platform", "win32")
        p.start()
        self.addCleanup(p.stop)

    def test_protocol_handler_is_used(self):
        start, popen = mock.Mock(), mock.Mock()
        self.assertTrue(dj.open_in_desktop_app(APP, registered=lambda: True, startfile=start, popen=popen,
                                               find_exe=lambda: ""))
        start.assert_called_once_with(APP)
        popen.assert_not_called()

    def test_exe_used_when_protocol_missing(self):
        start, popen = mock.Mock(), mock.Mock()
        self.assertTrue(dj.open_in_desktop_app(APP, registered=lambda: False, startfile=start, popen=popen,
                                               find_exe=lambda: r"C:\x\Discord.exe"))
        start.assert_not_called()
        popen.assert_called_once_with([r"C:\x\Discord.exe", "--url", "--", APP])

    def test_exe_used_when_protocol_launch_fails(self):
        start, popen = mock.Mock(side_effect=OSError), mock.Mock()
        self.assertTrue(dj.open_in_desktop_app(APP, registered=lambda: True, startfile=start, popen=popen,
                                               find_exe=lambda: r"C:\x\Discord.exe"))
        popen.assert_called_once()

    def test_not_installed_or_failing_returns_false(self):
        start, popen = mock.Mock(side_effect=OSError), mock.Mock(side_effect=OSError)
        self.assertFalse(dj.open_in_desktop_app(APP, registered=lambda: True, startfile=start, popen=popen,
                                                find_exe=lambda: ""))
        self.assertFalse(dj.open_in_desktop_app(APP, registered=lambda: False, startfile=start, popen=popen,
                                                find_exe=lambda: r"C:\x\Discord.exe"))

    def test_other_platforms_never_launch(self):
        with mock.patch.object(dj.sys, "platform", "linux"):
            self.assertFalse(dj.open_in_desktop_app(APP, registered=lambda: True, startfile=mock.Mock()))


class TestFindExe(unittest.TestCase):
    def test_newest_app_folder_wins_then_program_files(self):
        env = {"LOCALAPPDATA": r"L", "ProgramFiles": r"P"}
        glob = lambda pattern: [r"L\Discord\app-1.0.9\Discord.exe", r"L\Discord\app-1.0.10\Discord.exe"]
        self.assertEqual(dj.find_discord_exe(env, glob, lambda p: True), r"L\Discord\app-1.0.9\Discord.exe")
        only_pf = lambda p: p.startswith("P")
        self.assertEqual(dj.find_discord_exe(env, glob, only_pf), r"P\Discord\Discord.exe")
        self.assertEqual(dj.find_discord_exe(env, glob, lambda p: False), "")


class TestOpenMessage(unittest.TestCase):
    def test_app_first_no_browser(self):
        app, browser = mock.Mock(return_value=True), mock.Mock()
        self.assertTrue(dj.open_message(MSG, app_opener=app, browser=browser))
        app.assert_called_once_with(APP)
        browser.assert_not_called()

    def test_browser_when_app_missing_or_raises(self):
        for app in (mock.Mock(return_value=False), mock.Mock(side_effect=RuntimeError("boom"))):
            browser = mock.Mock(return_value=True)
            self.assertTrue(dj.open_message(MSG, app_opener=app, browser=browser))
            browser.assert_called_once_with(WEB)

    def test_dm_and_channel_only_routes(self):
        browser = mock.Mock(return_value=True)
        dj.open_message({"id": "5", "channel_id": "2"}, app_opener=lambda l: False, browser=browser)
        browser.assert_called_once_with("https://discord.com/channels/@me/2/5")

    def test_no_ids_opens_nothing(self):
        app, browser = mock.Mock(), mock.Mock()
        self.assertFalse(dj.open_message({"content": "x"}, app_opener=app, browser=browser))
        app.assert_not_called()
        browser.assert_not_called()


if __name__ == "__main__":
    unittest.main()
