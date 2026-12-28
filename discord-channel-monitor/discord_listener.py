import json
import asyncio
import inspect
import threading
import random
from contextlib import suppress
from typing import Callable, Optional, List, Union
import websockets
from account_profile import account_id_for_token, profile_for_token
from connection_diagnostics import record_status, record_event, exception_reason
from alert_parser import embed_text
from discord_http import gateway_handshake_headers, resolve_client_profile

AUTH_REJECTED_STATUS = "🔴 已停止自动监听。Discord 拒绝了当前凭据（Gateway 4004）。请检查设置。"
SESSION_REVOKED_STATUS = "🔴 已停止自动监听。Discord 终止了当前会话（Gateway 4003）。请检查设置。"
# Close codes after which the same token must not be submitted again.
AUTH_REJECTED_STATUSES = {4003: SESSION_REVOKED_STATUS, 4004: AUTH_REJECTED_STATUS}

def with_embed_text(data: dict) -> dict:
    """Add `embed_text` (embed title / description / fields, e.g. alert-bot ENTRY / COMMENT
    cards) so filters, the alert parser and history all see more than `content`."""
    if isinstance(data, dict) and data.get("embeds"):
        text = embed_text(data)
        if text:
            data["embed_text"] = text
    return data


def extract_self_user(ready: dict) -> dict:
    """The logged-in account from a Gateway READY payload (d["user"]):
    {id, avatar, username, global_name}; {} when absent."""
    user = (ready or {}).get("user") if isinstance(ready, dict) else None
    if not isinstance(user, dict) or not user.get("id"):
        return {}
    return {"id": str(user.get("id")), "avatar": user.get("avatar") or "",
            "username": str(user.get("username") or ""), "global_name": str(user.get("global_name") or ""),
            "discriminator": str(user.get("discriminator") or "0")}


def _connect_headers_kwarg(connect_fn=None) -> str:
    fn = websockets.connect if connect_fn is None else connect_fn
    try:
        params = inspect.signature(fn).parameters
        if "additional_headers" in params:
            return "additional_headers"
        if "extra_headers" in params:
            return "extra_headers"
    except (TypeError, ValueError):
        pass
    major = str(getattr(websockets, "__version__", "")).split(".", 1)[0]
    return "extra_headers" if major.isdigit() and int(major) < 12 else "additional_headers"


def _supports_user_agent_header(connect_fn=None) -> bool:
    fn = websockets.connect if connect_fn is None else connect_fn
    try:
        params = inspect.signature(fn).parameters
        if "user_agent_header" in params:
            return True
        if params and not any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
            return False
    except (TypeError, ValueError):
        pass
    major = str(getattr(websockets, "__version__", "")).split(".", 1)[0]
    return major.isdigit() and int(major) >= 10


class DiscordGatewayClient:
    """
    轻量级 Discord Gateway 客户端，专门用于通过用户 Token 实时接收指定频道的消息。
    支持同时监控多个频道 (target_channels: list/set/string)。
    支持自动心跳保持、会话恢复与掉线重连。
    """
    MAX_MESSAGE_BYTES = 16 * 1024 * 1024
    MAX_FAILURES = 5
    NETWORK_COOLDOWN_SECONDS = 300.0
    STABLE_SECONDS = 300.0
    # Discord moves sessions between servers every few hours (OP 7) and network paths blip.
    # A session that ran at least this long is resumed at once instead of backing off.
    QUICK_RESUME_AFTER_SECONDS = 30.0
    # Why a connection ended or failed when the network, not Discord, was the cause: the wait before
    # the next try ends as soon as Windows reports the network is back (network_restored).
    NETWORK_REASONS = {"connect_failed", "connection_closed", "heartbeat_ack_timeout", "heartbeat_send_failed"}
    # Close code for leaving a session we want to RESUME: 1000 / 1001 would end the session
    # on Discord's side, so the RESUME that follows was always refused (OP 9).
    RESUME_CLOSE_CODE = 4000

    NAME_EVENTS = {"READY", "GUILD_CREATE", "GUILD_UPDATE", "CHANNEL_CREATE", "CHANNEL_UPDATE", "THREAD_CREATE", "THREAD_UPDATE",
                   "GUILD_ROLE_CREATE", "GUILD_ROLE_UPDATE"}
    GATEWAY_URL = "wss://gateway.discord.gg/?v=9&encoding=json"

    def __init__(self, token: str, target_channel_ids: Union[str, List[str]], on_message_callback: Callable[[dict], None], on_status_callback: Optional[Callable[[str], None]] = None, should_connect: Optional[Callable[[], bool]] = None, message_filter: Optional[Callable[[dict], bool]] = None, on_event_callback: Optional[Callable[[str, dict], None]] = None, user_agent: Optional[str] = None, chrome_version: Optional[str] = None, locale: Optional[str] = None, os_version: Optional[str] = None, build_number: Optional[int] = None, fallback_build_number: Optional[int] = None, auto_fetch_build_number: bool = True, account_id: Optional[str] = None, diagnostics_path=None):
        self.token = str(token or "").strip()
        self.account_id = str(account_id).strip() if account_id is not None else account_id_for_token(self.token)
        if diagnostics_path is not None:
            self.diagnostics_path = diagnostics_path
        elif self.token:
            self.diagnostics_path = profile_for_token(self.token).diagnostics_path
        else:
            self.diagnostics_path = None
        if isinstance(target_channel_ids, str):
            parts = [c.strip() for c in target_channel_ids.replace(",", " ").split() if c.strip()]
            self.target_channels = set(parts)
        else:
            self.target_channels = set(str(c).strip() for c in target_channel_ids if str(c).strip())

        self.on_message_callback = on_message_callback
        self.on_status_callback = on_status_callback
        self.should_connect = should_connect or (lambda: True)
        # Extra matcher (e.g. server + member watches); a message is forwarded if it matches either.
        self.message_filter = message_filter
        # Receives READY / GUILD_* / CHANNEL_* / THREAD_* dispatches (used for name caching).
        self.on_event_callback = on_event_callback
        self.user_agent = user_agent
        self.chrome_version = chrome_version
        self.locale = locale
        self.os_version = os_version
        self.build_number = build_number
        self.fallback_build_number = fallback_build_number
        self.auto_fetch_build_number = auto_fetch_build_number
        self._client_profile: Optional[dict] = None
        self.self_user = {}   # logged-in account, filled from READY
        self.session_id = None
        self.seq = None
        self.resume_url = None
        self._main_task = None
        self.is_running = False
        self.reconnect_count = 0
        self._network_back = threading.Event()
        self.down_since = None       # loop time the last working session was lost
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def wants_message(self, data: dict) -> bool:
        channel_id = str(data.get("channel_id", ""))
        if channel_id in self.target_channels:
            return True
        if self.message_filter is not None:
            try:
                if self.message_filter(data):
                    return True
            except Exception:
                pass
            return False
        return not self.target_channels

    def _diag_event(self, event: str, **fields):
        record_event(event, path=self.diagnostics_path, **fields)      # None = the active account's log

    def _notify_status(self, msg: str):
        record_status(msg, path=self.diagnostics_path)
        if self.on_status_callback:
            self.on_status_callback(msg)

    def start(self):
        if self.is_running:
            return
        self.is_running = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self.is_running = False
        if self._loop and self._loop.is_running():
            with suppress(RuntimeError):
                self._loop.call_soon_threadsafe(self._cancel_main)

    def network_restored(self):
        """Any thread: the network is back, so a wait caused by losing it is over. Without such a
        wait this does nothing; a try that starts later forgets it."""
        self._network_back.set()

    def _cancel_main(self):
        if self._main_task:
            self._main_task.cancel()

    def _run_loop(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._main_task = self._loop.create_task(self._connect_gateway())
            self._loop.run_until_complete(self._main_task)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            self._notify_status(f"🔴 已停止自动监听：连接线程异常 ({exception_reason(e)})，请点击恢复连接")
        finally:
            self.is_running = False
            self._loop.run_until_complete(self._loop.shutdown_asyncgens())
            self._loop.close()

    async def _wait_before_retry(self, delay, network=False):
        """False = stopped meanwhile. `network`: waiting for the network, see network_restored()."""
        deadline = asyncio.get_running_loop().time() + delay
        while self.is_running and self.should_connect():
            if network and self._network_back.is_set():
                self._diag_event("network_restored")
                self.reconnect_count = 0
                return True
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return True
            await asyncio.sleep(min(1.0, remaining))
        return False

    def _record_drop(self, info, session_age, attempt):
        """Log why the connection ended (no payloads): reason, opcode, close code, session age."""
        if self.down_since is None and session_age is not None:
            self.down_since = asyncio.get_running_loop().time()
        self._diag_event("disconnected", reason=info.get("reason"), op=info.get("op"),
                         resumable=info.get("resumable"), close_code=info.get("close_code"),
                         close_reason=info.get("close_reason"), error=info.get("error"),
                         session_age_s=None if session_age is None else round(session_age, 1),
                         attempt=attempt, seq=self.seq, will_resume=bool(self.session_id and self.seq is not None))

    def _record_up(self, mode, replayed):
        downtime = None
        if self.down_since is not None:
            downtime = round(asyncio.get_running_loop().time() - self.down_since, 1)
        self.down_since = None
        self._diag_event("connected", mode=mode, downtime_s=downtime, replayed_events=replayed)

    @staticmethod
    def _close_info(exc) -> dict:
        received = getattr(exc, "rcvd", None)
        reason = str(getattr(received, "reason", "") or "")[:80] or None
        return {"close_code": getattr(received, "code", None), "close_reason": reason,
                "sent_code": getattr(getattr(exc, "sent", None), "code", None)}

    def _resolve_client_profile(self) -> dict:
        if (
            self._client_profile is not None
            and self._client_profile.get("build_number_source") != "fallback"
        ):
            return self._client_profile
        profile = resolve_client_profile(
            user_agent=self.user_agent,
            chrome_version=self.chrome_version,
            locale=self.locale,
            os_version=self.os_version,
            build_number=self.build_number,
            fallback_build_number=self.fallback_build_number,
            allow_fetch=self.auto_fetch_build_number,
        )
        self._client_profile = profile
        return profile

    async def _connect_gateway(self):
        while self.is_running:
            if not self.should_connect():
                self._notify_status("非交易时段，监控休眠中")
                return
            self._notify_status("正在连接 Discord Gateway...")
            self._network_back.clear()
            ready_at = None
            reason = "服务器要求重连"
            info = {"reason": "server_closed"}           # why this connection ended
            replayed = 0                                 # dispatches before RESUMED = missed events
            mode = "resume" if self.session_id and self.seq is not None else "identify"
            try:
                profile = await asyncio.to_thread(self._resolve_client_profile)
                url = (self.resume_url.rstrip("/") + "/?v=9&encoding=json") if self.session_id and self.resume_url else self.GATEWAY_URL
                header_kwarg = _connect_headers_kwarg(websockets.connect)
                connect_kwargs = {
                    "ping_interval": None,
                    "open_timeout": 15,
                    "close_timeout": 3,
                    "max_size": self.MAX_MESSAGE_BYTES,
                    header_kwarg: gateway_handshake_headers(profile["user_agent"]),
                }
                if _supports_user_agent_header(websockets.connect):
                    connect_kwargs["user_agent_header"] = profile["user_agent"]
                async with websockets.connect(url, **connect_kwargs) as ws:
                    heartbeat_task = None
                    try:
                        hello_raw = await asyncio.wait_for(ws.recv(), timeout=15)
                        hello = json.loads(hello_raw)
                        if hello.get("op") != 10:
                            raise RuntimeError("Invalid Gateway HELLO")

                        interval_ms = hello["d"]["heartbeat_interval"]
                        heartbeat_interval = interval_ms / 1000.0

                        identify_payload = {
                            "op": 2,
                            "d": {
                                "token": self.token,
                                "capabilities": 8189,
                                "properties": dict(profile["properties"]),
                                "presence": {
                                    "status": "online",
                                    "since": 0,
                                    "activities": [],
                                    "afk": False
                                }
                            }
                        }
                        if self.session_id and self.seq is not None:
                            identify_payload = {"op": 6, "d": {"token": self.token, "session_id": self.session_id, "seq": self.seq}}
                        await ws.send(json.dumps(identify_payload))
                        acknowledged = True

                        async def send_heartbeat():
                            nonlocal acknowledged
                            acknowledged = False
                            await ws.send(json.dumps({"op": 1, "d": self.seq}))

                        async def heartbeat_loop():
                            await asyncio.sleep(heartbeat_interval * random.random())
                            while self.is_running:
                                if not acknowledged:
                                    info.update(reason="heartbeat_ack_timeout",
                                                heartbeat_s=round(heartbeat_interval, 1))
                                    self._notify_status("🟡 心跳未确认，恢复连接中...")
                                    await ws.close(code=self.RESUME_CLOSE_CODE)
                                    return
                                try:
                                    await send_heartbeat()
                                except Exception:
                                    info.update(reason="heartbeat_send_failed")
                                    await ws.close(code=self.RESUME_CLOSE_CODE)
                                    return
                                await asyncio.sleep(heartbeat_interval)

                        heartbeat_task = asyncio.create_task(heartbeat_loop())

                        while self.is_running:
                            raw_msg = await ws.recv()
                            msg = json.loads(raw_msg)
                            op = msg.get("op")
                            s = msg.get("s")
                            t = msg.get("t")

                            if s is not None:
                                self.seq = s

                            if op == 0 and mode == "resume" and ready_at is None and t != "RESUMED":
                                replayed += 1
                            if op == 0 and self.on_event_callback and t in self.NAME_EVENTS:
                                with suppress(Exception):
                                    self.on_event_callback(t, msg.get("d") or {})

                            if op == 11:
                                acknowledged = True
                            elif op == 1:
                                await send_heartbeat()
                            elif op == 0 and t == "READY":
                                self.self_user = extract_self_user(msg.get("d") or {})
                                self.session_id = msg["d"]["session_id"]
                                self.resume_url = msg["d"].get("resume_gateway_url")
                                if ready_at is None:
                                    ready_at = asyncio.get_running_loop().time()
                                self._record_up("identify", None)
                                self._notify_status("🟢 已连接，Discord 频道实时监控中")
                            elif op == 0 and t == "RESUMED":
                                if ready_at is None:
                                    ready_at = asyncio.get_running_loop().time()
                                self._record_up("resume", replayed)
                                self._notify_status("🟢 会话已恢复，Discord 频道实时监控中")
                            elif op == 0 and t == "MESSAGE_CREATE":
                                data = with_embed_text(msg.get("d", {}))
                                if self.wants_message(data):
                                    self.on_message_callback(data)

                            elif op in (7, 9):
                                resumable = op == 7 or bool(msg.get("d"))
                                info = {"reason": "op7_reconnect" if op == 7 else "op9_invalid_session",
                                        "op": op, "resumable": resumable}
                                self._notify_status("🟡 收到重新鉴权信号，重连中...")
                                if not resumable:
                                    self.session_id = self.seq = self.resume_url = None
                                    self._notify_status("🟡 会话失效，重新建立连接")
                                # Not 1000: that would end the session Discord asked us to resume.
                                with suppress(Exception):
                                    await ws.close(code=self.RESUME_CLOSE_CODE)
                                break

                    finally:
                        if heartbeat_task:
                            heartbeat_task.cancel()
                            with suppress(asyncio.CancelledError):
                                await heartbeat_task

            except ImportError:
                self.is_running = False
                self._notify_status("🔴 已停止自动监听：缺少代理依赖 python-socks，请安装依赖并重新打包应用")
                return
            except Exception as e:
                code = getattr(getattr(e, 'rcvd', None), 'code', None)
                http_status = getattr(getattr(e, 'response', None), 'status_code', None)
                if http_status is None:
                    http_status = getattr(e, 'status_code', None)
                if http_status in (401, 403, 429):
                    self.is_running = False
                    self._notify_status(f"🔴 已停止自动监听：Gateway HTTP {http_status}，请检查后在设置中保存以重试")
                    return
                if code in AUTH_REJECTED_STATUSES:
                    # After a 4003 the token is dead too: identifying again only earned a 4004.
                    self.session_id = self.seq = self.resume_url = None
                    self.is_running = False
                    age = None if ready_at is None else asyncio.get_running_loop().time() - ready_at
                    self._record_drop({"reason": "not_authenticated" if code == 4003 else "authentication_failed",
                                       "close_code": code},
                                      age, self.reconnect_count + 1)
                    self._notify_status(AUTH_REJECTED_STATUSES[code])
                    return
                if code in (4008, 4010, 4011, 4012, 4013, 4014):
                    self._notify_status(f"🔴 已停止自动监听：Gateway {code}，请检查后在设置中保存以重试")
                    self.is_running = False
                    return
                if code in (4007, 4009):
                    # A rejected session cannot be resumed, even if READY was just received.
                    self.session_id = self.seq = self.resume_url = None
                    self._notify_status("🟡 会话失效，重新连接中")

                reason = exception_reason(e)
                if info.get("reason") == "server_closed":
                    info = {"reason": "connect_failed" if ready_at is None and "Closed" not in type(e).__name__
                            else "connection_closed", "error": reason}
                info.update({k: v for k, v in self._close_info(e).items() if v is not None})

            now = asyncio.get_running_loop().time()
            session_age = None if ready_at is None else now - ready_at
            self._record_drop(info, session_age, self.reconnect_count + 1)
            if not self.is_running or not self.should_connect():
                return
            if session_age is not None and session_age >= self.QUICK_RESUME_AFTER_SECONDS:
                # A working session ended (OP 7 / OP 9 / heartbeat / network blip): come back at
                # once. Discord asks for a 1-5 s random wait after OP 9, and for none after OP 7.
                self.reconnect_count = 0
                delay = 0.0 if info.get("op") == 7 else random.uniform(1.0, 5.0 if info.get("op") == 9 else 3.0)
                label = {"op7_reconnect": "OP 7 Reconnect", "op9_invalid_session": "OP 9 Invalid Session",
                         "heartbeat_ack_timeout": "Heartbeat ACK timeout"}.get(info.get("reason"), reason)
                self._notify_status(f"🟡 快速重连 ({label})，{delay:.0f}秒后恢复会话")
                self._diag_event("retry", delay_s=round(delay, 1), quick=True)
                if not await self._wait_before_retry(delay):
                    return
                continue
            # A short READY/RESUMED must not reset a reconnect storm.
            if ready_at is not None and asyncio.get_running_loop().time() - ready_at >= self.STABLE_SECONDS:
                self.reconnect_count = 0
            self.reconnect_count += 1
            network = info.get("reason") in self.NETWORK_REASONS and info.get("close_code") is None
            if self.reconnect_count >= self.MAX_FAILURES:
                self._notify_status(f"🟡 等待网络恢复：连续失败 {self.reconnect_count} 次 ({reason})，5分钟后自动尝试")
                if not await self._wait_before_retry(self.NETWORK_COOLDOWN_SECONDS, network=network):
                    self.is_running = False
                    return
                self.reconnect_count = 0
                continue
            delay = min(60.0, 10.0 * 2 ** (self.reconnect_count - 1) + random.uniform(0, 3))
            self._diag_event("retry", delay_s=round(delay, 1), quick=False, failures=self.reconnect_count)
            self._notify_status(f"🟡 断开 ({reason})，{delay:.0f}秒后重连 ({self.reconnect_count}/{self.MAX_FAILURES})")
            if not await self._wait_before_retry(delay, network=network):
                return
