"""Shared Discord HTTP session, browser headers, and client_build_number helpers.

Never stores Authorization on the shared requests.Session and never logs tokens or
response bodies. Unauthenticated CDN image / avatar downloads stay in http_pool.py.
"""
import base64
import contextlib
import json
import logging
import os
import platform
import re
import sys
import threading
import time
from pathlib import Path
from typing import Optional

import requests

from app_paths import CLIENT_STATE_PATH, write_private_text
from connection_diagnostics import record_event
from discord_request_budget import RequestCancelled, request_slot

_log = logging.getLogger(__name__)

DISCORD_ORIGIN = "https://discord.com"
DISCORD_REFERER = "https://discord.com/channels/@me"
DISCORD_LOGIN_URL = "https://discord.com/login"
DISCORD_API_BASE = "https://discord.com/api/v9"
DEFAULT_LOCALE = "en-US"
# Used only when no local Chrome install, config override, or env var is available.
DEFAULT_CHROME_VERSION = "140.0.0.0"
# Baseline placeholder used only when config, env var, cache, and live web fetch all fail.
# Override via DISCORD_FALLBACK_BUILD_NUMBER or config["fallback_build_number"].
FALLBACK_CLIENT_BUILD_NUMBER = 700000
BUILD_NUMBER_TTL_SECONDS = 24 * 3600
BUILD_NUMBER_RETRY_SECONDS = 3600
MAX_JS_ASSETS = 12
MAX_JS_BYTES = 5 * 1024 * 1024

# Strict allowlist for X-Super-Properties plus an explicit sensitive-key denylist.
SUPER_PROPERTIES_ALLOWLIST = frozenset({
    "os",
    "browser",
    "device",
    "system_locale",
    "browser_user_agent",
    "browser_version",
    "browser_version_full",
    "os_version",
    "referrer",
    "referring_domain",
    "referrer_current",
    "referring_domain_current",
    "release_channel",
    "client_build_number",
    "client_event_source",
    "has_client_mods",
})
_SENSITIVE_KEY_DENYLIST = frozenset({
    "token",
    "authorization",
    "email",
    "password",
    "cookie",
    "cookies",
    "set-cookie",
    "secret",
    "api_key",
    "apikey",
    "bark_device_key",
    "session_id",
    "refresh_token",
    "access_token",
    "mfa_token",
})

_CHROME_VERSION_RE = re.compile(r"Chrome/(\d+(?:\.\d+){0,3})")
_NUMERIC_DIR_RE = re.compile(r"^\d+\.\d+\.\d+\.\d+$")
_SCRIPT_ASSET_RE = re.compile(r'''(?:src|href)=["'](/assets/[A-Za-z0-9._-]+\.js)["']''')
_BUILD_NUMBER_RE = re.compile(
    r'''(?:build_number|buildNumber|BUILD_NUMBER)["']?\s*[:=]\s*["']?(\d{5,7})\b'''
)

_session_lock = threading.Lock()
_cached_session_key = None
_cached_session: Optional[requests.Session] = None

_fetch_lock = threading.Lock()
_last_fetch_attempt = 0.0


def normalize_locale(locale: Optional[str]) -> str:
    value = str(locale or "").strip()
    return value or DEFAULT_LOCALE


def _normalize_chrome_version(raw: Optional[str]) -> Optional[str]:
    text = str(raw or "").strip()
    if not text:
        return None
    parts = text.split(".")
    if not parts[0].isdigit():
        return None
    return f"{parts[0]}.0.0.0"


def _detect_installed_chrome_version() -> Optional[str]:
    """Read Chrome's installed version from folder names only (never touches user profiles)."""
    roots = [
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        os.environ.get("LOCALAPPDATA", ""),
    ]
    versions = []
    for root in roots:
        if not root:
            continue
        app_dir = Path(root) / "Google" / "Chrome" / "Application"
        try:
            for entry in app_dir.iterdir():
                if entry.is_dir() and _NUMERIC_DIR_RE.match(entry.name):
                    versions.append(tuple(int(part) for part in entry.name.split(".")))
        except OSError:
            continue
    if not versions:
        return None
    major = max(versions)[0]
    return f"{major}.0.0.0"


def extract_chrome_version(user_agent: str) -> Optional[str]:
    match = _CHROME_VERSION_RE.search(str(user_agent or ""))
    if not match:
        return None
    return _normalize_chrome_version(match.group(1))


def build_user_agent(chrome_version: str) -> str:
    version = _normalize_chrome_version(chrome_version) or DEFAULT_CHROME_VERSION
    return (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        f"AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{version} Safari/537.36"
    )


def parse_build_number(value) -> Optional[int]:
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip()
    if not text or not text.isdigit():
        return None
    number = int(text)
    return number if number > 0 else None


def detect_os_version() -> str:
    """Detect OS version aligned with Windows build numbers (Win 11 >= 22000)."""
    if os.name == "nt":
        build = None
        try:
            build = int(sys.getwindowsversion().build)
        except (AttributeError, OSError, ValueError, TypeError):
            parts = str(platform.version() or "").split(".")
            if len(parts) >= 3 and parts[2].isdigit():
                build = int(parts[2])
        if build is not None and build >= 22000:
            return "11"
        return "10"
    return str(platform.release() or "10").strip() or "10"


def resolve_os_version(os_version: Optional[str] = None, config: Optional[dict] = None) -> str:
    cfg = config if isinstance(config, dict) else {}
    for candidate in (
        os_version,
        cfg.get("discord_os_version"),
        os.environ.get("DISCORD_OS_VERSION"),
    ):
        text = str(candidate or "").strip()
        if text:
            return text
    return detect_os_version()


def _resolve_fallback_build_number(
    fallback_build_number: Optional[int] = None,
    config: Optional[dict] = None,
) -> int:
    cfg = config if isinstance(config, dict) else {}
    for candidate in (
        fallback_build_number,
        cfg.get("fallback_build_number"),
        os.environ.get("DISCORD_FALLBACK_BUILD_NUMBER"),
    ):
        number = parse_build_number(candidate)
        if number is not None:
            return number
    return FALLBACK_CLIENT_BUILD_NUMBER


def load_cached_build_entry(path=None, max_age: Optional[float] = None) -> Optional[dict]:
    target = Path(path) if path is not None else CLIENT_STATE_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    # Support both client_build_number and the legacy build_number key.
    number = parse_build_number(data.get("client_build_number"))
    if number is None:
        number = parse_build_number(data.get("build_number"))
    if number is None:
        return None
    raw_source = str(data.get("source") or "").strip().lower()
    source = raw_source if raw_source in ("live", "cache", "fallback") else "cache"
    try:
        fetched_at = float(data.get("fetched_at", 0))
    except (ValueError, TypeError):
        fetched_at = 0.0
    if max_age is not None:
        if source == "fallback":
            return None
        if fetched_at <= 0 or (time.time() - fetched_at) > max_age:
            return None
    return {"client_build_number": number, "fetched_at": fetched_at, "source": source}


def save_cached_build_number(
    build_number: int,
    path=None,
    *,
    source: str = "live",
    fetched_at: Optional[float] = None,
) -> None:
    number = parse_build_number(build_number)
    if number is None:
        return
    clean_source = source if source in ("live", "cache", "fallback") else "cache"
    ts = float(time.time() if fetched_at is None else fetched_at)
    target = Path(path) if path is not None else CLIENT_STATE_PATH
    payload = json.dumps({
        "client_build_number": number,
        "fetched_at": ts,
        "source": clean_source,
    })
    with contextlib.suppress(OSError):
        write_private_text(target, payload)


def _extract_build_number(text: str) -> Optional[int]:
    match = _BUILD_NUMBER_RE.search(text or "")
    return parse_build_number(match.group(1)) if match else None


def fetch_client_build_number(
    user_agent: Optional[str] = None,
    locale: str = DEFAULT_LOCALE,
    timeout: float = 8.0,
) -> Optional[int]:
    """Fetch Discord web's current client_build_number without sending any credentials."""
    ua = user_agent or build_user_agent(_detect_installed_chrome_version() or DEFAULT_CHROME_VERSION)
    loc = normalize_locale(locale)
    session = requests.Session()
    session.headers.update({
        "User-Agent": ua,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": f"{loc},en;q=0.9",
    })
    try:
        response = session.get(DISCORD_LOGIN_URL, timeout=timeout)
        if response.status_code != 200:
            return None
        html = response.text
        inline = _extract_build_number(html)
        if inline is not None:
            return inline
        assets = list(dict.fromkeys(_SCRIPT_ASSET_RE.findall(html)))
        preferred = [a for a in assets if "web" in a.lower() or "sentry" in a.lower()]
        others = [a for a in reversed(assets) if a not in preferred]
        for asset in (preferred + others)[:MAX_JS_ASSETS]:
            try:
                with session.get(f"{DISCORD_ORIGIN}{asset}", timeout=timeout, stream=True) as js_resp:
                    if js_resp.status_code != 200:
                        continue
                    chunks = []
                    size = 0
                    for chunk in js_resp.iter_content(chunk_size=65536):
                        if not chunk:
                            continue
                        size += len(chunk)
                        if size > MAX_JS_BYTES:
                            break
                        chunks.append(chunk)
                    found = _extract_build_number(b"".join(chunks).decode("utf-8", errors="ignore"))
                    if found is not None:
                        return found
            except requests.RequestException:
                continue
        return None
    except (requests.RequestException, OSError, ValueError):
        return None
    finally:
        session.close()


def _fetch_build_number_with_cooldown(user_agent: str, locale: str) -> Optional[int]:
    global _last_fetch_attempt
    with _fetch_lock:
        now = time.monotonic()
        if _last_fetch_attempt and (now - _last_fetch_attempt) < BUILD_NUMBER_RETRY_SECONDS:
            return None
        _last_fetch_attempt = now
    return fetch_client_build_number(user_agent=user_agent, locale=locale)


def build_client_properties(
    user_agent: str,
    chrome_version: str,
    build_number: int,
    locale: str = DEFAULT_LOCALE,
    os_version: Optional[str] = None,
) -> dict:
    """Build Discord web IDENTIFY / X-Super-Properties payload (never includes token)."""
    number = parse_build_number(build_number)
    if number is None:
        raise ValueError("client_build_number must be a positive integer")
    resolved_os_version = str(os_version).strip() if os_version not in (None, "") else detect_os_version()
    return {
        "os": "Windows",
        "browser": "Chrome",
        "device": "",
        "system_locale": normalize_locale(locale),
        "browser_user_agent": user_agent,
        "browser_version": _normalize_chrome_version(chrome_version) or chrome_version,
        "os_version": resolved_os_version,
        "referrer": "",
        "referring_domain": "",
        "referrer_current": "",
        "referring_domain_current": "",
        "release_channel": "stable",
        "client_build_number": number,
        "client_event_source": None,
    }


def encode_super_properties(properties: dict) -> str:
    """Base64-encode allowlisted primitive properties for X-Super-Properties."""
    clean = {}
    for key, value in dict(properties).items():
        name = str(key)
        if name not in SUPER_PROPERTIES_ALLOWLIST or name.lower() in _SENSITIVE_KEY_DENYLIST:
            continue
        if value is not None and not isinstance(value, (str, int, float, bool)):
            continue
        clean[name] = value
    raw = json.dumps(clean, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def gateway_handshake_headers(user_agent: str) -> dict:
    return {
        "User-Agent": user_agent,
        "Origin": DISCORD_ORIGIN,
    }


def client_options_from_config(cfg: Optional[dict]) -> dict:
    """Extract optional client profile overrides from the monitor config dict."""
    if not isinstance(cfg, dict):
        return {}
    opts = {}
    ua = str(cfg.get("discord_user_agent") or "").strip()
    if ua:
        opts["user_agent"] = ua
    chrome_version = str(cfg.get("discord_chrome_version") or "").strip()
    if chrome_version:
        opts["chrome_version"] = chrome_version
    locale = str(cfg.get("discord_locale") or "").strip()
    if locale:
        opts["locale"] = locale
    os_version = str(cfg.get("discord_os_version") or "").strip()
    if os_version:
        opts["os_version"] = os_version
    build_number = parse_build_number(cfg.get("client_build_number"))
    if build_number is not None:
        opts["build_number"] = build_number
    fallback_build = parse_build_number(cfg.get("fallback_build_number"))
    if fallback_build is not None:
        opts["fallback_build_number"] = fallback_build
    return opts


def resolve_client_profile(
    *,
    user_agent: Optional[str] = None,
    chrome_version: Optional[str] = None,
    locale: Optional[str] = None,
    os_version: Optional[str] = None,
    build_number: Optional[int] = None,
    fallback_build_number: Optional[int] = None,
    config: Optional[dict] = None,
    allow_fetch: bool = False,
    cache_path=None,
) -> dict:
    """Resolve one consistent browser/build profile for both Gateway and HTTP."""
    cfg_opts = client_options_from_config(config)

    resolved_locale = normalize_locale(
        locale or cfg_opts.get("locale") or os.environ.get("DISCORD_LOCALE")
    )
    resolved_os_version = resolve_os_version(
        os_version=os_version or cfg_opts.get("os_version"),
        config=config,
    )
    explicit_ua = str(
        user_agent or cfg_opts.get("user_agent") or os.environ.get("DISCORD_USER_AGENT") or ""
    ).strip()
    explicit_chrome = _normalize_chrome_version(
        chrome_version
        or cfg_opts.get("chrome_version")
        or os.environ.get("DISCORD_CHROME_VERSION")
    )

    ua_chrome = extract_chrome_version(explicit_ua)
    resolved_chrome = explicit_chrome or ua_chrome or _detect_installed_chrome_version() or DEFAULT_CHROME_VERSION
    resolved_ua = explicit_ua or build_user_agent(resolved_chrome)
    if explicit_ua:
        if explicit_chrome and ua_chrome and explicit_chrome.split(".")[0] != ua_chrome.split(".")[0]:
            _log.warning(
                "Discord browser_version (%s) differs from User-Agent Chrome version (%s)",
                explicit_chrome,
                ua_chrome,
            )

    source = "fallback"
    resolved_build = parse_build_number(build_number)
    if resolved_build is not None:
        source = "arg"
    elif "build_number" in cfg_opts:
        resolved_build = cfg_opts["build_number"]
        source = "config"
    else:
        env_build = parse_build_number(os.environ.get("DISCORD_CLIENT_BUILD_NUMBER"))
        if env_build is not None:
            resolved_build = env_build
            source = "env"
        else:
            fresh_entry = load_cached_build_entry(cache_path, max_age=BUILD_NUMBER_TTL_SECONDS)
            if fresh_entry is not None:
                resolved_build = fresh_entry["client_build_number"]
                source = "cache"
            elif allow_fetch:
                fetched = _fetch_build_number_with_cooldown(resolved_ua, resolved_locale)
                if fetched is not None:
                    save_cached_build_number(fetched, cache_path, source="live")
                    resolved_build = fetched
                    source = "live"
            if resolved_build is None:
                stale_entry = load_cached_build_entry(cache_path, max_age=None)
                if stale_entry is not None and stale_entry["source"] != "fallback":
                    resolved_build = stale_entry["client_build_number"]
                    source = "stale_cache"
                else:
                    resolved_build = _resolve_fallback_build_number(
                        fallback_build_number=fallback_build_number,
                        config=config,
                    )
                    source = "fallback"
                    _log.warning(
                        "Using fallback client_build_number=%d; configure client_build_number or "
                        "DISCORD_CLIENT_BUILD_NUMBER if discord.com/login is unreachable.",
                        resolved_build,
                    )
                    record_event("build_number_fallback", source="fallback", build_number=resolved_build)
                    if stale_entry is None and allow_fetch:
                        save_cached_build_number(resolved_build, cache_path, source="fallback")

    properties = build_client_properties(
        resolved_ua,
        resolved_chrome,
        resolved_build,
        resolved_locale,
        os_version=resolved_os_version,
    )
    super_properties = encode_super_properties(properties)
    return {
        "user_agent": resolved_ua,
        "chrome_version": resolved_chrome,
        "locale": resolved_locale,
        "os_version": resolved_os_version,
        "build_number": resolved_build,
        "build_number_source": source,
        "properties": properties,
        "super_properties": super_properties,
    }


def build_discord_session(
    user_agent: str,
    locale: str = DEFAULT_LOCALE,
    *,
    properties: Optional[dict] = None,
) -> requests.Session:
    """Create a requests.Session with Discord browser headers (no Authorization header)."""
    loc = normalize_locale(locale)
    s = requests.Session()
    headers = {
        "User-Agent": user_agent,
        "Accept": "*/*",
        "Accept-Language": f"{loc},en;q=0.9",
        "Origin": DISCORD_ORIGIN,
        "Referer": DISCORD_REFERER,
    }
    if properties is not None:
        headers["X-Super-Properties"] = encode_super_properties(properties)
    s.headers.update(headers)
    adapter = requests.adapters.HTTPAdapter(pool_connections=4, pool_maxsize=4)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s


def get_discord_session(
    *,
    user_agent: Optional[str] = None,
    chrome_version: Optional[str] = None,
    locale: Optional[str] = None,
    os_version: Optional[str] = None,
    build_number: Optional[int] = None,
    fallback_build_number: Optional[int] = None,
    config: Optional[dict] = None,
    properties: Optional[dict] = None,
) -> requests.Session:
    """Return a shared keep-alive Session configured from the active Discord client profile."""
    global _cached_session_key, _cached_session
    profile = resolve_client_profile(
        user_agent=user_agent,
        chrome_version=chrome_version,
        locale=locale,
        os_version=os_version,
        build_number=build_number,
        fallback_build_number=fallback_build_number,
        config=config,
        allow_fetch=False,
    )
    props = properties if properties is not None else profile["properties"]
    super_props = encode_super_properties(props)
    key = (profile["user_agent"], profile["locale"], super_props)
    with _session_lock:
        if _cached_session is None or _cached_session_key != key:
            _cached_session = build_discord_session(
                profile["user_agent"],
                profile["locale"],
                properties=props,
            )
            _cached_session_key = key
        return _cached_session


def probe_discord_token(
    token: str,
    *,
    client_options: Optional[dict] = None,
    session: Optional[requests.Session] = None,
    timeout: float = 5.0,
    cancelled=lambda: False,
) -> dict:
    """Single unretried /users/@me check before Gateway IDENTIFY during a rejection cooldown."""
    try:
        with request_slot(cancelled=cancelled) as cooldown:
            http = session if session is not None else get_discord_session(**(client_options or {}))
            response = http.get(
                f"{DISCORD_API_BASE}/users/@me",
                headers={"Authorization": token},
                timeout=timeout,
            )
            code = getattr(response, "status_code", None)
            if code == 200:
                return {"status": "ok", "http_status": 200, "retry_after": None}
            if code in (401, 403):
                return {"status": "rejected", "http_status": code, "retry_after": None}
            if code == 429:
                try:
                    delay = max(3.0, float(response.json().get("retry_after", 60)))
                except (ValueError, TypeError, AttributeError):
                    delay = 60.0
                cooldown(delay)
                return {"status": "rate_limited", "http_status": 429, "retry_after": delay}
            headers = getattr(response, "headers", None) or {}
            if headers.get("X-RateLimit-Remaining") == "0":
                try:
                    cooldown(float(headers.get("X-RateLimit-Reset-After", 3)))
                except (ValueError, TypeError):
                    pass
            return {"status": "error", "http_status": code, "retry_after": None}
    except (RequestCancelled, RuntimeError, requests.RequestException, OSError):
        return {"status": "error", "http_status": None, "retry_after": None}


def reset_discord_session() -> None:
    """Clear the cached session and fetch cooldown (used in tests)."""
    global _cached_session_key, _cached_session, _last_fetch_attempt
    with _session_lock:
        if _cached_session is not None:
            _cached_session.close()
        _cached_session = None
        _cached_session_key = None
    with _fetch_lock:
        _last_fetch_attempt = 0.0
