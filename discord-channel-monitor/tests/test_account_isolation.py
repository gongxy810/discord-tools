from datetime import datetime, timedelta, timezone
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

import account_profile as ap
import connection_diagnostics as diag
import i18n
import ui_window as ui
from discord_listener import AUTH_REJECTED_STATUSES, DiscordGatewayClient
from history_store import HistoryStore, HistorySyncStopped, snowflake
from name_cache import NameCache

TOK_A = "token-alpha-secret-value"
TOK_B = "token-beta-secret-value"
TOK_C = "token-gamma-secret-value"


def msg(offset_s, channel="111", text="hi"):
    dt = datetime.now(timezone.utc) - timedelta(hours=1) + timedelta(seconds=offset_s)
    return {
        "id": str(snowflake(dt)),
        "channel_id": channel,
        "guild_id": "777",
        "timestamp": dt.isoformat(),
        "content": text,
        "author": {"id": "42", "username": "trader"},
    }


class TestAccountProfileAndMigration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.data_dir = self.root / "state"
        self.accounts_dir = self.data_dir / "accounts"
        self.shared_dir = self.data_dir / "shared"
        self.active_path = self.data_dir / "active_account.json"
        self.legacy_cfg = self.root / ".discord_channel_monitor_config.json"
        ap.reset_active_profile()
        self.addCleanup(ap.reset_active_profile)

    def test_account_id_is_stable_redacted_12_hex_and_shared_cache_is_preserved(self):
        aid_a = ap.account_id_for_token(TOK_A)
        self.assertEqual(aid_a, ap.account_id_for_token(f"  {TOK_A}  "))
        self.assertRegex(aid_a, r"^[0-9a-f]{12}$")
        self.assertNotIn("alpha", aid_a)
        self.assertNotIn(TOK_A, aid_a)
        self.assertEqual(ap.account_id_for_token("   "), "")

        pa = ap.profile_for_token(TOK_A, accounts_dir=self.accounts_dir, shared_dir=self.shared_dir)
        pb = ap.profile_for_token(TOK_B, accounts_dir=self.accounts_dir, shared_dir=self.shared_dir)
        self.assertNotEqual(pa.root, pb.root)
        self.assertNotIn(TOK_A, str(pa.root))
        self.assertNotIn(TOK_B, str(pb.root))
        self.assertEqual(pa.shared_client_state_path, pb.shared_client_state_path)
        self.assertEqual(pa.shared_client_state_path, self.shared_dir / "discord_client.json")
        self.assertEqual(pa.history_db_path, pa.root / "history" / "history.sqlite3")
        self.assertEqual(pa.rejected_state_path, pa.root / "rejected_token.json")
        self.assertEqual(pa.diagnostics_path, pa.root / "diagnostics" / "connection.jsonl")
        self.assertEqual(pa.names_path, pa.root / "name_cache.json")

    def test_no_silent_backfill_from_discord_cli_token(self):
        # A made-up home folder: this file holds a real login on the developer's computer.
        home = patch.object(Path, "home", return_value=self.root)
        home.start()
        self.addCleanup(home.stop)
        cli_dir = Path.home() / ".local" / "state" / "discord-cli"
        cli_dir.mkdir(parents=True, exist_ok=True)
        cli_token = cli_dir / "token.json"
        cli_token.write_text(json.dumps({"token": "should-never-load"}), encoding="utf-8")

        cfg = ui.load_config(self.root / "missing.json")
        self.assertEqual(cfg["token"], "")
        client = DiscordGatewayClient("", "123", lambda m: None, auto_fetch_build_number=False)
        self.assertEqual(client.token, "")

    def test_one_time_legacy_migration_keeps_backup_and_shared_client_cache(self):
        self.data_dir.mkdir(parents=True)
        (self.data_dir / "diagnostics").mkdir(parents=True)
        (self.data_dir / "discord_client.json").write_text(
            json.dumps({"client_build_number": 700817, "fetched_at": 1798426039.0, "source": "live"}),
            encoding="utf-8",
        )
        legacy_data = {
            "token": TOK_A,
            "channel_ids": "111",
            "member_filter": "trader",
            "rejected_token": {"sha256": ui.token_fingerprint(TOK_A), "code": 4004, "rejected_at": 100.0},
        }
        self.legacy_cfg.write_text(json.dumps(legacy_data), encoding="utf-8")
        HistoryStore(self.data_dir / "history.sqlite3").save("111", [msg(1, "111", "legacy")])
        (self.data_dir / "names.json").write_text(json.dumps({"channels": {"111": "alpha"}}), encoding="utf-8")
        (self.data_dir / "diagnostics" / "connection.jsonl").write_text('{"event":"connected"}\n', encoding="utf-8")

        profile = ap.bootstrap_account_profile(
            legacy_config=self.legacy_cfg,
            data_dir=self.data_dir,
            accounts_dir=self.accounts_dir,
            shared_dir=self.shared_dir,
            active_path=self.active_path,
        )
        self.assertEqual(profile.account_id, ap.account_id_for_token(TOK_A))
        self.assertFalse(self.legacy_cfg.exists())
        backup = Path(str(self.legacy_cfg) + ".bak")
        self.assertTrue(backup.is_file())
        self.assertEqual(json.loads(backup.read_text(encoding="utf-8"))["channel_ids"], "111")
        self.assertEqual(json.loads((self.shared_dir / "discord_client.json").read_text(encoding="utf-8"))["client_build_number"], 700817)
        self.assertFalse((self.data_dir / "discord_client.json").exists())
        self.assertEqual(ap.load_active_account_id(self.active_path), profile.account_id)
        self.assertNotIn(TOK_A, self.active_path.read_text(encoding="utf-8"))
        self.assertEqual(HistoryStore(profile.history_db_path, account_id=profile.account_id).recent("111")[0]["content"], "legacy")
        self.assertEqual(NameCache(profile.names_path, account_id=profile.account_id).channel_name("111"), "alpha")
        self.assertEqual(ap.load_rejected_state(profile.rejected_state_path)["rejected_token"]["code"], 4004)
        self.assertIn("connected", profile.diagnostics_path.read_text(encoding="utf-8"))

        # Re-running migration when accounts/ is already populated must be a no-op.
        self.legacy_cfg.write_text(json.dumps({"token": TOK_B, "channel_ids": "999"}), encoding="utf-8")
        self.assertIsNone(ap.migrate_legacy_account_data(
            legacy_config=self.legacy_cfg,
            data_dir=self.data_dir,
            accounts_dir=self.accounts_dir,
            shared_dir=self.shared_dir,
            active_path=self.active_path,
        ))
        self.assertEqual(ap.list_account_ids(self.accounts_dir), [profile.account_id])

    def write_legacy(self, token, text="legacy"):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.legacy_cfg.write_text(json.dumps({"token": token, "channel_ids": "111",
                                               "rejected_token": {"sha256": "x", "code": 4004}}), encoding="utf-8")
        HistoryStore(self.data_dir / "history.sqlite3").save("111", [msg(1, "111", text)])
        (self.data_dir / "names.json").write_text(json.dumps({"channels": {"111": "alpha"}}), encoding="utf-8")

    def bootstrap(self):
        ap.reset_active_profile()
        return ap.bootstrap_account_profile(legacy_config=self.legacy_cfg, data_dir=self.data_dir,
                                            accounts_dir=self.accounts_dir, shared_dir=self.shared_dir,
                                            active_path=self.active_path)

    def profile(self, token):
        return ap.profile_for_token(token, accounts_dir=self.accounts_dir, shared_dir=self.shared_dir)

    def sign_in(self, token):
        profile = self.profile(token)
        profile.ensure_dirs()
        profile.config_path.write_text(json.dumps({"token": token, "channel_ids": "999"}), encoding="utf-8")
        ap.save_active_account_id(profile.account_id, self.active_path)
        return profile

    def test_empty_default_and_leftover_folders_do_not_block_the_migration(self):
        self.write_legacy(TOK_A)
        ap.profile_for_account_id("_default", accounts_dir=self.accounts_dir, shared_dir=self.shared_dir).ensure_dirs()
        self.profile(TOK_C).ensure_dirs()
        tokenless = self.profile(TOK_B)
        tokenless.ensure_dirs()
        tokenless.config_path.write_text(json.dumps({"token": ""}), encoding="utf-8")
        own = self.profile(TOK_A)                        # even a shell of the account itself
        HistoryStore(own.history_db_path, account_id=own.account_id)

        profile = self.bootstrap()
        self.assertEqual(profile.account_id, own.account_id)
        self.assertEqual(HistoryStore(profile.history_db_path, account_id=profile.account_id).recent("111")[0]["content"], "legacy")
        self.assertEqual(ap.list_legacy_archives(self.accounts_dir), [])

    def test_leftover_folders_are_never_activated(self):
        self.profile(TOK_C).ensure_dirs()
        self.assertEqual(self.bootstrap().account_id, "_default")
        real = self.sign_in(TOK_A)
        self.active_path.unlink()
        self.assertEqual(self.bootstrap().account_id, real.account_id)

    def test_old_data_is_archived_apart_from_a_configured_account_and_claimed_by_its_owner(self):
        small = self.sign_in(TOK_B)
        HistoryStore(small.history_db_path, account_id=small.account_id)
        before = small.config_path.read_bytes()
        self.write_legacy(TOK_B)            # the old file already held the new account's token

        self.assertEqual(self.bootstrap().account_id, small.account_id)
        self.assertEqual(small.config_path.read_bytes(), before)
        self.assertEqual(HistoryStore(small.history_db_path, account_id=small.account_id).channels(), [])
        self.assertFalse((self.data_dir / "history.sqlite3").exists())
        self.assertFalse((self.data_dir / "names.json").exists())
        self.assertFalse(self.legacy_cfg.exists())
        archive, = ap.list_legacy_archives(self.accounts_dir)
        self.assertNotIn(TOK_B, (archive / "config.json").read_text(encoding="utf-8"))
        summary = ap.legacy_archive_summary(archive)
        self.assertEqual(summary["count"], 1)
        self.assertRegex(summary["first"], r"^\d{4}-\d\d-\d\d$")
        self.bootstrap()                    # nothing left to move: the next start changes nothing
        self.assertEqual(ap.list_legacy_archives(self.accounts_dir), [archive])

        self.assertFalse(ap.claim_legacy_archive(archive, small, TOK_B))      # never mixed into used accounts
        big = self.profile(TOK_A)
        self.assertTrue(ap.claim_legacy_archive(archive, big, TOK_A))
        cfg = json.loads(big.config_path.read_text(encoding="utf-8"))
        self.assertEqual((cfg["token"], cfg["channel_ids"]), (TOK_A, "111"))
        self.assertNotIn("rejected_token", cfg)
        self.assertEqual(HistoryStore(big.history_db_path, account_id=big.account_id).recent("111")[0]["content"], "legacy")
        self.assertEqual(NameCache(big.names_path, account_id=big.account_id).channel_name("111"), "alpha")
        self.assertFalse(archive.exists())

    def test_a_locked_file_leaves_the_old_data_for_the_next_start(self):
        self.sign_in(TOK_B)
        self.write_legacy(TOK_B)
        with patch.object(ap, "_move_if_present", side_effect=PermissionError):
            self.bootstrap()
        self.assertTrue((self.data_dir / "history.sqlite3").exists())
        self.assertTrue(self.legacy_cfg.exists())
        self.assertEqual(ap.list_legacy_archives(self.accounts_dir), [])
        self.bootstrap()
        self.assertEqual(len(ap.list_legacy_archives(self.accounts_dir)), 1)

    def test_history_store_rejects_cross_account_open_and_diagnostics_are_isolated(self):
        pa = ap.profile_for_token(TOK_A, accounts_dir=self.accounts_dir, shared_dir=self.shared_dir)
        pb = ap.profile_for_token(TOK_B, accounts_dir=self.accounts_dir, shared_dir=self.shared_dir)
        HistoryStore(pa.history_db_path, account_id=pa.account_id).save("111", [msg(1)])
        with self.assertRaises(ValueError):
            HistoryStore(pa.history_db_path, account_id=pb.account_id)

        diag.record_event("connected", path=pa.diagnostics_path, mode="identify")
        diag.record_event("disconnected", path=pb.diagnostics_path, reason="test")
        self.assertIn("identify", pa.diagnostics_path.read_text(encoding="utf-8"))
        self.assertNotIn("disconnected", pa.diagnostics_path.read_text(encoding="utf-8"))
        self.assertIn("disconnected", pb.diagnostics_path.read_text(encoding="utf-8"))
        self.assertNotIn("identify", pb.diagnostics_path.read_text(encoding="utf-8"))


class TestWindowAccountSwitching(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.accounts_dir = self.root / "accounts"
        self.shared_dir = self.root / "shared"
        ap.reset_active_profile()
        self.addCleanup(ap.reset_active_profile)
        self.addCleanup(i18n.set_language, "zh")

        self.pa = ap.profile_for_token(TOK_A, accounts_dir=self.accounts_dir, shared_dir=self.shared_dir)
        self.pb = ap.profile_for_token(TOK_B, accounts_dir=self.accounts_dir, shared_dir=self.shared_dir)
        self.pa.ensure_dirs()
        cfg_a = ui._default_config(fresh=True)
        cfg_a.update({
            "token": TOK_A,
            "channel_ids": "111",
            "member_watches": [{"guild_id": "777", "members": "trader", "channel_id": ""}],
            "favorite_channels": [{"channel_id": "222", "label": "fav-a"}],
            "member_filter": "trader",
            "server_filter": "777",
        })
        ui.save_config(cfg_a, self.pa.config_path, rejected_path=self.pa.rejected_state_path)
        HistoryStore(self.pa.history_db_path, account_id=self.pa.account_id).save("111", [msg(101, "111", "from-a")], advance=True)
        nc_a = NameCache(self.pa.names_path, account_id=self.pa.account_id)
        nc_a.update_from_event("GUILD_CREATE", {"id": "777", "name": "Alpha Guild", "channels": [{"id": "111", "name": "alpha-ch"}]})

        patches = [
            patch.object(ui.DiscordChannelMonitorWindow, "bring_to_front"),
            patch.object(ui, "IMAGE_CACHE_DIR", self.root / "images"),
            patch.object(ui.ImageCache, "_http_get", staticmethod(lambda url: None)),
            patch.object(ui, "discord_json_fetcher", return_value=lambda path: None),
            patch.object(ui, "DiscordGatewayClient"),
            patch.object(ui.AvatarDownloader, "get", return_value=None),
        ]
        self.mocks = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)
        self.gw_mock = self.mocks[4]

    def test_switch_to_new_account_isolates_state_and_switch_back_restores_old(self):
        w = ui.DiscordChannelMonitorWindow(account_profile=self.pa)
        self.addCleanup(w.close)
        old_client = w.dc_client
        old_gen = w._generation

        # Account A gets rejected with 4004.
        w._connection_status(w._generation, AUTH_REJECTED_STATUSES[4004])
        old_client.stop.assert_called()
        self.assertTrue(w._auth_rejected)
        self.assertEqual(ap.load_rejected_state(self.pa.rejected_state_path)["rejected_token"]["code"], 4004)
        self.gw_mock.reset_mock()

        # Switch to brand-new Account B via SettingsDialog (even with A's fields still in dialog dict).
        with patch.object(ui.SettingsDialog, "exec", return_value=1), \
                patch.object(ui.SettingsDialog, "get_settings", return_value={"token": TOK_B, "channel_ids": "111"}):
            w.show_settings()

        self.assertEqual(w.account_profile.account_id, self.pb.account_id)
        self.assertEqual(w.config["token"], TOK_B)
        self.assertEqual(w.config["channel_ids"], "")
        self.assertEqual(w.config["favorite_channels"], [])
        self.assertEqual(w.config["member_filter"], "ALL")
        self.assertEqual(w.config["server_filter"], "ALL")
        self.assertNotIn("rejected_token", w.config)
        self.assertNotIn("rejected_tokens", w.config)
        self.assertFalse(w._auth_rejected)
        self.assertFalse(w._monitoring_halted)
        self.assertEqual(w.history.channels(), [])
        self.assertEqual(w.names.channel_name("111"), "")
        self.assertEqual(w.favorites.ids(), [])
        # The new account connects at once, without A's channels.
        self.gw_mock.assert_called_once()
        self.assertEqual(self.gw_mock.call_args.kwargs["token"], TOK_B)
        self.assertEqual(self.gw_mock.call_args.kwargs["target_channel_ids"], [])
        self.gw_mock.reset_mock()

        # Stale 4004 status or backfill error from Account A must not taint Account B.
        w._connection_status(old_gen, AUTH_REJECTED_STATUSES[4004])
        self.assertFalse(w._auth_rejected)
        self.assertFalse(w._monitoring_halted)
        self.assertIsNone(ap.load_rejected_state(self.pb.rejected_state_path)["rejected_token"])

        guard_b = {"reason": ""}
        with patch.object(w.history, "sync", side_effect=HistorySyncStopped("403", http_status=403, account_id=self.pa.account_id)):
            w.get_monitored_channel_ids = lambda: ["999"]
            w._fetch_history(TOK_B, w._generation, w._sync_id, w._history_cancel, guard_b, w.history, self.pb.account_id)
        self.assertEqual(guard_b["reason"], "")
        del w.get_monitored_channel_ids

        # Configure and save Account B's own data.
        w.config["channel_ids"] = "333"
        w.history.save("333", [msg(202, "333", "from-b")], advance=True)
        w.names.update_from_event("CHANNEL_CREATE", {"id": "333", "name": "beta-ch", "guild_id": "888"})

        # Switch back to Account A: A's data and 4004 block are restored, B stays intact.
        self.assertTrue(w.switch_account(TOK_A, start=True))
        self.assertEqual(w.account_profile.account_id, self.pa.account_id)
        self.assertEqual(w.config["channel_ids"], "111")
        self.assertEqual(w.config["member_filter"], "trader")
        self.assertEqual(w.history.recent("111")[0]["content"], "from-a")
        self.assertEqual(w.names.channel_name("111"), "alpha-ch")
        self.assertTrue(w._auth_rejected)
        self.assertTrue(w._monitoring_halted)
        self.gw_mock.assert_not_called()

        # Verify Account B's on-disk profile remained isolated and untouched.
        self.assertEqual(HistoryStore(self.pb.history_db_path, account_id=self.pb.account_id).recent("333")[0]["content"], "from-b")
        self.assertEqual(NameCache(self.pb.names_path, account_id=self.pb.account_id).channel_name("333"), "beta-ch")
        self.assertNotIn(TOK_A, (self.root / "active_account.json").read_text(encoding="utf-8"))
        self.assertNotIn(TOK_B, (self.root / "active_account.json").read_text(encoding="utf-8"))

    def test_first_sign_in_without_an_account_keeps_the_typed_settings(self):
        start = ap.profile_for_account_id("", accounts_dir=self.accounts_dir, shared_dir=self.shared_dir)
        w = ui.DiscordChannelMonitorWindow(account_profile=start)
        self.addCleanup(w.close)
        self.gw_mock.assert_not_called()                 # no token yet
        self.assertEqual(w.connection_notice.text(), i18n.translate_status(ui.NO_TOKEN_STATUS))
        with patch.object(ui.SettingsDialog, "exec", return_value=1), \
                patch.object(ui.SettingsDialog, "get_settings", return_value={
                    "token": f" {TOK_C} ", "channel_ids": "444", "theme": "dark"}):
            w.show_settings()
        profile = ap.profile_for_token(TOK_C, accounts_dir=self.accounts_dir, shared_dir=self.shared_dir)
        self.assertEqual(w.account_profile, profile)
        saved = json.loads(profile.config_path.read_text(encoding="utf-8"))
        self.assertEqual((saved["token"], saved["channel_ids"], saved["theme"]), (TOK_C, "444", "dark"))
        self.gw_mock.assert_called_once()
        self.assertEqual(self.gw_mock.call_args.kwargs["target_channel_ids"], ["444"])

    def test_first_sign_in_asks_about_the_archive_and_only_yes_moves_it(self):
        archive = self.accounts_dir / "_legacy"
        HistoryStore(archive / "history" / "history.sqlite3").save("555", [msg(1, "555", "old-big")])
        (archive / "config.json").write_text(json.dumps({"token": "", "channel_ids": "555"}), encoding="utf-8")
        w = ui.DiscordChannelMonitorWindow(account_profile=self.pa)
        self.addCleanup(w.close)
        yes, no = ui.QMessageBox.StandardButton.Yes, ui.QMessageBox.StandardButton.No

        def sign_in(token, answer):
            with patch.object(ui.SettingsDialog, "exec", return_value=1), \
                    patch.object(ui.SettingsDialog, "get_settings", return_value={"token": token}), \
                    patch.object(ui.QMessageBox, "question", return_value=answer) as question:
                w.show_settings()
            return question

        question = sign_in(TOK_B, no)
        question.assert_called_once()
        self.assertIn("1", question.call_args.args[2])
        self.assertTrue((archive / "config.json").exists())
        self.assertEqual(w.history.channels(), [])
        self.assertFalse(w.empty_hint.isHidden())        # nothing to monitor yet, but connecting
        self.assertEqual(w.connection_notice.text(), i18n.translate_status(ui.CONNECTING_STATUS))
        sign_in(TOK_A, yes).assert_not_called()          # a known account is never asked
        sign_in(TOK_C, yes).assert_called_once()
        self.assertEqual(w.config["channel_ids"], "555")
        self.assertEqual(w.history.recent("555")[0]["content"], "old-big")
        self.assertFalse(archive.exists())
        self.assertEqual(w.connection_notice.text(), i18n.translate_status(ui.CONNECTING_STATUS))

    def test_switch_stops_running_listener_and_flushes_pending_to_old_account(self):
        w = ui.DiscordChannelMonitorWindow(account_profile=self.pa)
        self.addCleanup(w.close)
        active_client = w.dc_client
        w._pending_messages = [msg(555, "111", "pending-a")]
        self.assertTrue(w.switch_account(TOK_B, start=True))
        active_client.stop.assert_called_once()
        self.assertEqual(w.history.channels(), [])
        self.assertEqual(
            [m["content"] for m in HistoryStore(self.pa.history_db_path, account_id=self.pa.account_id).recent("111")],
            ["from-a", "pending-a"],
        )
