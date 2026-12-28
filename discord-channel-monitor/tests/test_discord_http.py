import base64
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import discord_http
from discord_listener import DiscordGatewayClient
from history_store import discord_page_fetcher
from name_cache import discord_json_fetcher


class FakeResponse:
    def __init__(self, status_code=200, text="", body=None, headers=None):
        self.status_code = status_code
        self.text = text
        self._body = body
        self.headers = headers or {}

    def json(self):
        return self._body

    def iter_content(self, chunk_size=65536):
        yield self.text.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestDiscordHttp(unittest.TestCase):
    def setUp(self):
        discord_http.reset_discord_session()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(discord_http.reset_discord_session)
        self.cache_path = Path(self.tmp.name) / "discord_client.json"
        p = patch.object(discord_http, "CLIENT_STATE_PATH", self.cache_path)
        p.start()
        self.addCleanup(p.stop)

    def test_build_discord_session_sets_browser_headers_without_auth(self):
        ua = "Mozilla/5.0 Chrome/150.0.0.0 Safari/537.36"
        props = discord_http.build_client_properties(ua, "150.0.0.0", 412345, "en-US")
        session = discord_http.build_discord_session(ua, "en-US", properties=props)
        self.addCleanup(session.close)
        self.assertEqual(session.headers["User-Agent"], ua)
        self.assertEqual(session.headers["Accept"], "*/*")
        self.assertEqual(session.headers["Accept-Language"], "en-US,en;q=0.9")
        self.assertEqual(session.headers["Origin"], "https://discord.com")
        self.assertEqual(session.headers["Referer"], "https://discord.com/channels/@me")
        self.assertNotIn("Authorization", session.headers)
        decoded = json.loads(base64.b64decode(session.headers["X-Super-Properties"]).decode("utf-8"))
        self.assertEqual(decoded, props)
        self.assertNotIn("token", decoded)

    def test_encode_super_properties_allowlist_and_strips_sensitive_keys(self):
        encoded = discord_http.encode_super_properties({
            "browser": "Chrome",
            "os_version": "11",
            "client_build_number": 700817,
            "token": "secret-token",
            "Authorization": "secret-auth",
            "email": "user@example.com",
            "password": "secret-password",
            "cookie": "sid=abc",
            "cookies": "sid=abc",
            "set-cookie": "sid=abc",
            "secret": "top-secret",
            "api_key": "k",
            "bark_device_key": "bk",
            "unknown_extra": "drop-me",
            "device": {"nested": "drop-me"},
        })
        decoded = json.loads(base64.b64decode(encoded).decode("utf-8"))
        self.assertEqual(decoded, {"browser": "Chrome", "os_version": "11", "client_build_number": 700817})

    def test_os_version_detection_and_override(self):
        ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/159.0.0.0 Safari/537.36"
        with patch.object(discord_http.os, "name", "nt"), \
                patch.object(discord_http.sys, "getwindowsversion", return_value=Mock(build=26300), create=True):
            self.assertEqual(discord_http.detect_os_version(), "11")
            p = discord_http.resolve_client_profile(user_agent=ua, build_number=700817)
            self.assertEqual(p["os_version"], "11")
            self.assertEqual(p["properties"]["os_version"], "11")
        with patch.object(discord_http.os, "name", "nt"), \
                patch.object(discord_http.sys, "getwindowsversion", return_value=Mock(build=19045), create=True):
            self.assertEqual(discord_http.detect_os_version(), "10")
        with patch.dict(os.environ, {"DISCORD_OS_VERSION": "10"}):
            p_env = discord_http.resolve_client_profile(user_agent=ua, build_number=700817)
            self.assertEqual(p_env["properties"]["os_version"], "10")
            p_cfg = discord_http.resolve_client_profile(
                user_agent=ua, build_number=700817, config={"discord_os_version": "11"}
            )
            self.assertEqual(p_cfg["properties"]["os_version"], "11")
            p_arg = discord_http.resolve_client_profile(
                user_agent=ua, build_number=700817, config={"discord_os_version": "11"}, os_version="10"
            )
            self.assertEqual(p_arg["properties"]["os_version"], "10")

    def test_shared_session_reused_and_rebuilt_on_profile_change(self):
        s1 = discord_http.get_discord_session(
            user_agent="Mozilla/5.0 Chrome/150.0.0.0 Safari/537.36",
            locale="en-US",
            build_number=412345,
        )
        s2 = discord_http.get_discord_session(
            user_agent="Mozilla/5.0 Chrome/150.0.0.0 Safari/537.36",
            locale="en-US",
            build_number=412345,
        )
        self.assertIs(s1, s2)
        self.assertNotIn("Authorization", s1.headers)
        s3 = discord_http.get_discord_session(
            user_agent="Mozilla/5.0 Chrome/150.0.0.0 Safari/537.36",
            locale="en-US",
            build_number=499999,
        )
        self.assertIsNot(s1, s3)
        decoded = json.loads(base64.b64decode(s3.headers["X-Super-Properties"]).decode("utf-8"))
        self.assertEqual(decoded["client_build_number"], 499999)

    def test_detect_installed_chrome_version_uses_highest_major_folder(self):
        root = Path(self.tmp.name) / "pf"
        for name in ("151.0.1.2", "159.0.8154.113", "SetupMetrics"):
            (root / "Google" / "Chrome" / "Application" / name).mkdir(parents=True)
        with patch.dict(os.environ, {"ProgramFiles": str(root), "ProgramFiles(x86)": "", "LOCALAPPDATA": ""}):
            self.assertEqual(discord_http._detect_installed_chrome_version(), "159.0.0.0")

    def test_build_number_precedence_and_cache(self):
        ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/148.0.7000.1 Safari/537.36"
        # fallback when nothing is configured or cached; emits warning
        with self.assertLogs(discord_http.__name__, level="WARNING") as logs, \
                patch.object(discord_http, "record_event") as rec:
            profile = discord_http.resolve_client_profile(user_agent=ua, allow_fetch=False)
        self.assertEqual(profile["chrome_version"], "148.0.0.0")
        self.assertEqual(profile["build_number"], discord_http.FALLBACK_CLIENT_BUILD_NUMBER)
        self.assertEqual(profile["build_number_source"], "fallback")
        self.assertTrue(any("fallback" in line for line in logs.output))
        rec.assert_called_once()
        # configurable fallback baseline via env var
        with patch.dict(os.environ, {"DISCORD_FALLBACK_BUILD_NUMBER": "710000"}), \
                patch.object(discord_http, "record_event"):
            fb_env = discord_http.resolve_client_profile(user_agent=ua, allow_fetch=False)
            self.assertEqual((fb_env["build_number"], fb_env["build_number_source"]), (710000, "fallback"))
        # fetched build number is persisted with client_build_number, fetched_at, and source="live"
        with patch.object(discord_http, "fetch_client_build_number", return_value=700817) as fetch:
            fetched = discord_http.resolve_client_profile(user_agent=ua, allow_fetch=True)
            self.assertEqual((fetched["build_number"], fetched["build_number_source"]), (700817, "live"))
            saved_json = json.loads(self.cache_path.read_text(encoding="utf-8"))
            self.assertEqual(saved_json["client_build_number"], 700817)
            self.assertEqual(saved_json["source"], "live")
            self.assertGreater(saved_json["fetched_at"], 0)
            fetch.assert_called_once()
            cached = discord_http.resolve_client_profile(user_agent=ua, allow_fetch=True)
            self.assertEqual((cached["build_number"], cached["build_number_source"]), (700817, "cache"))
            fetch.assert_called_once()
        # legacy build_number key is still read as stale_cache and beats fallback when fetch fails
        self.cache_path.write_text(
            json.dumps({"build_number": 444555, "fetched_at": time.time() - discord_http.BUILD_NUMBER_TTL_SECONDS - 10}),
            encoding="utf-8",
        )
        discord_http.reset_discord_session()
        with patch.object(discord_http, "fetch_client_build_number", return_value=None):
            stale = discord_http.resolve_client_profile(user_agent=ua, allow_fetch=True)
            self.assertEqual((stale["build_number"], stale["build_number_source"]), (444555, "stale_cache"))
        # fallback cache entry never blocks a fresh fetch when TTL check runs
        self.cache_path.write_text(
            json.dumps({"client_build_number": 700000, "fetched_at": time.time(), "source": "fallback"}),
            encoding="utf-8",
        )
        self.assertIsNone(discord_http.load_cached_build_entry(self.cache_path, max_age=discord_http.BUILD_NUMBER_TTL_SECONDS))
        # env < config < explicit arg
        with patch.dict(os.environ, {"DISCORD_CLIENT_BUILD_NUMBER": "466777"}):
            env_p = discord_http.resolve_client_profile(user_agent=ua)
            self.assertEqual((env_p["build_number"], env_p["build_number_source"]), (466777, "env"))
            cfg_p = discord_http.resolve_client_profile(user_agent=ua, config={"client_build_number": 477888})
            self.assertEqual((cfg_p["build_number"], cfg_p["build_number_source"]), (477888, "config"))
            arg_p = discord_http.resolve_client_profile(
                user_agent=ua, config={"client_build_number": 477888}, build_number=488999
            )
            self.assertEqual((arg_p["build_number"], arg_p["build_number_source"]), (488999, "arg"))

    def test_probe_discord_token_outcomes(self):
        session = Mock()
        slot = Mock()
        slot.return_value.__enter__ = Mock(return_value=lambda s: None)
        slot.return_value.__exit__ = Mock(return_value=False)
        with patch("discord_http.request_slot", slot):
            session.get.return_value = FakeResponse(200, body={"id": "1"})
            self.assertEqual(discord_http.probe_discord_token("tok", session=session)["status"], "ok")
            self.assertEqual(session.get.call_args.kwargs["headers"], {"Authorization": "tok"})
            session.get.return_value = FakeResponse(401)
            self.assertEqual(discord_http.probe_discord_token("tok", session=session),
                             {"status": "rejected", "http_status": 401, "retry_after": None})
            session.get.return_value = FakeResponse(429, body={"retry_after": 12})
            self.assertEqual(discord_http.probe_discord_token("tok", session=session),
                             {"status": "rate_limited", "http_status": 429, "retry_after": 12.0})
            session.get.side_effect = requests.ConnectionError("offline")
            self.assertEqual(discord_http.probe_discord_token("tok", session=session)["status"], "error")

    def test_fetch_client_build_number_reads_js_asset_without_auth(self):
        html = '<script src="/assets/vendor.111.js"></script><script src="/assets/web.222.js"></script>'
        responses = {
            "https://discord.com/login": FakeResponse(200, text=html),
            "https://discord.com/assets/web.222.js": FakeResponse(200, text='x={build_number:"512345"}'),
        }
        seen_headers = []

        def fake_get(self_session, url, **kwargs):
            seen_headers.append(dict(self_session.headers))
            return responses[url]

        with patch.object(requests.Session, "get", fake_get):
            self.assertEqual(discord_http.fetch_client_build_number("TestUA Chrome/150.0.0.0", "en-US"), 512345)
        self.assertTrue(seen_headers)
        for headers in seen_headers:
            self.assertNotIn("Authorization", headers)
            self.assertNotIn("X-Super-Properties", headers)

    def test_history_and_name_fetchers_share_session_and_match_gateway_headers(self):
        discord_http.save_cached_build_number(523456)
        opts = {"user_agent": "Mozilla/5.0 Chrome/152.0.0.0 Safari/537.36", "locale": "en-US"}
        session = discord_http.get_discord_session(**opts)
        seen = []

        def fake_get(url, **kwargs):
            seen.append((url, kwargs.get("headers") or {}))
            return FakeResponse(200, body=[] if "/messages" in url else {"id": "1", "name": "ok"})

        slot = Mock()
        slot.return_value.__enter__ = Mock(return_value=lambda s: None)
        slot.return_value.__exit__ = Mock(return_value=False)

        with patch("history_store.request_slot", slot), \
                patch("name_cache.request_slot", slot), \
                patch.object(session, "get", side_effect=fake_get):
            self.assertEqual(discord_page_fetcher("secret-token", "123", client_options=opts)(after="1", limit=10), [])
            self.assertEqual(discord_json_fetcher("secret-token", client_options=opts)("/channels/123"), {"id": "1", "name": "ok"})

        self.assertEqual(len(seen), 2)
        self.assertNotIn("Authorization", session.headers)
        for _url, req_headers in seen:
            self.assertEqual(req_headers, {"Authorization": "secret-token"})
        gw_props = DiscordGatewayClient(
            "secret-token", "123", lambda m: None, auto_fetch_build_number=False, **opts
        )._resolve_client_profile()["properties"]
        http_props = json.loads(base64.b64decode(session.headers["X-Super-Properties"]).decode("utf-8"))
        self.assertEqual(http_props, gw_props)
        self.assertEqual(http_props["client_build_number"], 523456)
        self.assertEqual(session.headers["User-Agent"], opts["user_agent"])
        self.assertNotIn("secret-token", session.headers["X-Super-Properties"])
