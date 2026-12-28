"""guild/channel/user ID -> display name cache, fed by Gateway events and (rate-limited) REST."""
from i18n import tr
import json
import threading
import time
from pathlib import Path

from account_profile import active_profile
from discord_request_budget import RequestCancelled, request_slot
FAILED_RETRY_SECONDS = 6 * 3600


def member_display_name(message: dict) -> str:
    """Server nickname > global display name > username > ID."""
    member = message.get("member") or {}
    author = message.get("author") or {}
    if isinstance(member, dict) and member.get("nick"):
        return str(member["nick"])
    if isinstance(author, dict):
        for key in ("global_name", "username", "id"):
            if author.get(key):
                return str(author[key])
        return tr("card.unknown_author")
    return str(author) or tr("card.unknown_author")


class NameCache:
    def __init__(self, path=None, *, account_id=None):
        if path is None:
            profile = active_profile()
            path = profile.names_path
            if account_id is None:
                account_id = profile.account_id
        self.path = Path(path)
        self.account_id = str(account_id or "").strip()
        self._lock = threading.Lock()
        # guild_icons: guild id -> icon hash, "" = known to have no icon.
        # user_avatars: user id -> avatar hash, "" = known to use the default avatar.
        # roles: role id -> name (readable <@&role> mentions); role_guilds: guild ids whose
        # role list is known; channel_guilds: channel id -> guild id (REST messages carry no
        # guild_id, so a <@&role> there is resolved through its channel's server).
        self._data = {"guilds": {}, "channels": {}, "users": {}, "roles": {}, "role_guilds": {},
                      "channel_guilds": {}, "guild_icons": {}, "user_avatars": {}}
        self._failed = {}
        self._pending = set()
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            for key in self._data:
                if isinstance(loaded.get(key), dict):
                    self._data[key].update({str(k): str(v) for k, v in loaded[key].items()})
        except (OSError, ValueError, AttributeError):
            pass

    # ---- lookups
    def guild_name(self, guild_id) -> str:
        return self._data["guilds"].get(str(guild_id or ""), "")

    def channel_name(self, channel_id) -> str:
        return self._data["channels"].get(str(channel_id or ""), "")

    def user_name(self, key) -> str:
        return self._data["users"].get(str(key or "").strip().lower(), "")

    def role_name(self, role_id) -> str:
        return self._data["roles"].get(str(role_id or ""), "")

    def guild_of(self, channel_id) -> str:
        return self._data["channel_guilds"].get(str(channel_id or ""), "")

    def message_guild(self, message: dict) -> str:
        """The message's server: its own guild_id, else the one its channel belongs to."""
        message = message or {}
        return str(message.get("guild_id") or "") or self.guild_of(message.get("channel_id"))

    def roles_known(self, guild_id) -> bool:
        return str(guild_id or "") in self._data["role_guilds"]

    def guild_icon_url(self, guild_id, size=64) -> str:
        icon = self._data["guild_icons"].get(str(guild_id or ""), "")
        if not icon:
            return ""
        # PNG works for animated ("a_") icons too (first frame).
        return f"https://cdn.discordapp.com/icons/{guild_id}/{icon}.png?size={size}"

    def user_avatar_url(self, user_id, size=64) -> str:
        """CDN avatar of a user ID ("" until the avatar hash is known)."""
        key = str(user_id or "").strip()
        if key not in self._data["user_avatars"]:
            return ""
        from avatar_cache import avatar_url
        return avatar_url({"id": key, "avatar": self._data["user_avatars"][key] or None}, size)

    def guild_label(self, guild_id) -> str:
        return self.guild_name(guild_id) or tr("card.server", id=guild_id)

    def channel_label(self, channel_id) -> str:
        return f"#{self.channel_name(channel_id) or channel_id}"

    # ---- updates
    def _set(self, kind, key, name) -> bool:
        key, name = str(key or "").strip(), str(name or "").strip()
        if not key or not name:
            return False
        with self._lock:
            if self._data[kind].get(key) == name:
                return False
            self._data[kind][key] = name
            self._failed.pop((kind, key), None)
            return True

    def save(self):
        with self._lock:
            payload = json.dumps(self._data, ensure_ascii=False)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(payload, encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass

    def _set_icon(self, guild_id, icon) -> bool:
        key = str(guild_id or "").strip()
        if not key:
            return False
        value = str(icon or "").strip()
        with self._lock:
            if self._data["guild_icons"].get(key) == value:
                return False
            self._data["guild_icons"][key] = value
            return True

    def update_from_guild(self, guild: dict) -> bool:
        """Accepts Gateway READY/GUILD_CREATE guilds (name/icon at top level or under
        "properties") and REST /guilds/{id} bodies."""
        if not isinstance(guild, dict):
            return False
        props = guild.get("properties") if isinstance(guild.get("properties"), dict) else {}
        gid = guild.get("id") or props.get("id")
        changed = self._set("guilds", gid, guild.get("name") or props.get("name"))
        if "icon" in guild or "icon" in props:
            changed |= self._set_icon(gid, guild.get("icon") or props.get("icon"))
        for channel in (guild.get("channels") or []) + (guild.get("threads") or []):
            if isinstance(channel, dict):
                changed |= self._set("channels", channel.get("id"), channel.get("name"))
                changed |= self._set("channel_guilds", channel.get("id"), gid)
        if isinstance(guild.get("roles"), list):
            changed |= self.set_roles(gid, guild["roles"])
        return changed

    def set_roles(self, guild_id, roles) -> bool:
        """A server's role list (Gateway guild payload or GET /guilds/{id}/roles)."""
        changed = False
        for role in roles or []:
            if isinstance(role, dict):
                changed |= self._set("roles", role.get("id"), role.get("name"))
        return self._set("role_guilds", guild_id, "1") | changed

    def update_from_event(self, event_type: str, data) -> bool:
        """Handle READY / GUILD_CREATE / GUILD_UPDATE / CHANNEL_* / THREAD_* dispatches."""
        changed = False
        if not isinstance(data, dict):
            return False
        if event_type == "READY":
            for guild in data.get("guilds") or []:
                changed |= self.update_from_guild(guild)
        elif event_type in ("GUILD_CREATE", "GUILD_UPDATE"):
            changed = self.update_from_guild(data)
        elif event_type in ("CHANNEL_CREATE", "CHANNEL_UPDATE", "THREAD_CREATE", "THREAD_UPDATE"):
            changed = self._set("channels", data.get("id"), data.get("name"))
            changed |= self._set("channel_guilds", data.get("id"), data.get("guild_id"))
        elif event_type in ("GUILD_ROLE_CREATE", "GUILD_ROLE_UPDATE"):
            role = data.get("role") if isinstance(data.get("role"), dict) else {}
            changed = self._set("roles", role.get("id"), role.get("name"))
        if changed:
            self.save()
        return changed

    def _set_user_avatar(self, user_id, avatar) -> bool:
        key = str(user_id or "").strip()
        if not key.isdigit():
            return False
        value = str(avatar or "").strip()
        with self._lock:
            if self._data["user_avatars"].get(key) == value:
                return False
            self._data["user_avatars"][key] = value
            return True

    def learn_from_message(self, message: dict) -> bool:
        """Remember how to label configured member tokens (ID / username / global name)."""
        author = message.get("author") or {}
        if not isinstance(author, dict):
            return False
        name = member_display_name(message)
        # REST messages carry no `member`: their name may hide a server nickname, so it only
        # fills gaps. (Webhooks never have a member; their own name is the right one.)
        certain = isinstance(message.get("member"), dict) or bool(message.get("webhook_id"))
        changed = False
        for key in ("id", "username", "global_name"):
            if author.get(key):
                changed |= self._learn_name(str(author[key]).strip().lower(), name, certain)
        if author.get("id") and "avatar" in author:
            changed |= self._set_user_avatar(author["id"], author.get("avatar"))
        changed |= self._set("channel_guilds", message.get("channel_id"), message.get("guild_id"))
        for user in message.get("mentions") or []:      # readable <@id> mentions later
            if isinstance(user, dict) and user.get("id"):
                nick = (user.get("member") or {}).get("nick") if isinstance(user.get("member"), dict) else ""
                changed |= self._learn_name(str(user["id"]), nick or user.get("global_name") or user.get("username"),
                                            certain=bool(nick))
        return changed

    def _learn_name(self, key, name, certain) -> bool:
        """`certain` names replace a known one; others are only used while none is known."""
        known = self.user_name(key)
        if known and known != key and not certain:         # (an ID standing in for a name is no name)
            return False
        return self._set("users", key, name)

    # ---- REST fallback
    def missing(self, guild_ids=(), channel_ids=(), role_guild_ids=()):
        """(kind, id) pairs worth one REST lookup: not cached, not in flight, not recently failed.
        kind "roles" = a server whose role list is unknown (GET /guilds/{id}/roles)."""
        now = time.time()
        out = []
        known_in = {"guilds": "guilds", "channels": "channels", "roles": "role_guilds"}
        with self._lock:
            for kind, ids in (("guilds", guild_ids), ("channels", channel_ids), ("roles", role_guild_ids)):
                for raw in ids:
                    key = str(raw or "").strip()
                    known = key in self._data[known_in[kind]] and (kind != "guilds" or key in self._data["guild_icons"])
                    if not key.isdigit() or known or (kind, key) in self._pending:
                        continue
                    if now - self._failed.get((kind, key), 0) < FAILED_RETRY_SECONDS:
                        continue
                    self._pending.add((kind, key))
                    out.append((kind, key))
        return out

    def missing_users(self, pairs):
        """[(guild_id, user_id)] of configured numeric user IDs without a cached name or avatar,
        not in flight and not recently failed. guild_id may be "" (then only /users is tried)."""
        now = time.time()
        out, seen = [], set()
        with self._lock:
            for guild_id, user_id in pairs:
                key = str(user_id or "").strip()
                if not key.isdigit() or key in seen:
                    continue
                seen.add(key)
                known = key in self._data["users"] and key in self._data["user_avatars"]
                if known or ("users", key) in self._pending:
                    continue
                if now - self._failed.get(("users", key), 0) < FAILED_RETRY_SECONDS:
                    continue
                self._pending.add(("users", key))
                out.append((str(guild_id or "").strip(), key))
        return out

    def resolve_user(self, guild_id: str, user_id: str, fetch_json) -> bool:
        """Profile of one user ID: GET /guilds/{g}/members/{u} first (server nickname + user),
        falling back to GET /users/{u} when there is no server or no access.
        Name: nick > global_name > username. Saves on change; failures are not retried soon."""
        key = str(user_id or "").strip()
        try:
            user, nick = None, ""
            if guild_id:
                body = fetch_json(f"/guilds/{guild_id}/members/{key}")
                if isinstance(body, dict) and isinstance(body.get("user"), dict):
                    user, nick = body["user"], str(body.get("nick") or "")
            if user is None:
                body = fetch_json(f"/users/{key}")
                if isinstance(body, dict) and body.get("id"):
                    user = body
            if user is None:
                self._failed[("users", key)] = time.time()
                return False
            name = nick or user.get("global_name") or user.get("username") or ""
            changed = self._set("users", key, name)
            if user.get("username"):
                changed |= self._set("users", str(user["username"]).strip().lower(), name)
            changed |= self._set_user_avatar(key, user.get("avatar"))
            if not name:
                self._failed[("users", key)] = time.time()
            if changed:
                self.save()
            return changed
        except RequestCancelled:
            return False  # release the reservation without caching a six-hour lookup failure
        except Exception:
            self._failed[("users", key)] = time.time()
            return False
        finally:
            with self._lock:
                self._pending.discard(("users", key))

    def resolve(self, kind: str, key: str, fetch_json) -> bool:
        """fetch_json(path) -> dict or None. Records failures so the ID is not re-requested soon."""
        try:
            if kind == "roles":
                body = fetch_json(f"/guilds/{key}/roles")
                if not isinstance(body, list):
                    self._failed[(kind, key)] = time.time()
                    return False
                changed = self.set_roles(key, body)
                if changed:
                    self.save()
                return changed
            body = fetch_json(f"/{kind}/{key}")
            name = body.get("name") if isinstance(body, dict) else None
            if kind == "channels" and isinstance(body, dict) and body.get("guild_id"):
                if self._set("channel_guilds", key, body["guild_id"]):
                    self.save()
            if kind == "guilds" and isinstance(body, dict) and name:
                changed = self.update_from_guild(dict(body, id=key))
                changed |= self._set_icon(key, body.get("icon"))  # absent/None -> known "no icon"
                if changed:
                    self.save()
            else:
                changed = self._set(kind, key, name) if name else False
            if not name:
                self._failed[(kind, key)] = time.time()
            elif changed:
                self.save()
            return changed
        except RequestCancelled:
            return False
        except Exception:
            self._failed[(kind, key)] = time.time()
            return False
        finally:
            with self._lock:
                self._pending.discard((kind, key))


def discord_json_fetcher(token, cancelled=lambda: False, *, session=None, client_options=None):
    """GET https://discord.com/api/v9{path} under the shared request budget (3s spacing, 429-aware)."""
    from discord_http import get_discord_session

    def fetch(path):
        with request_slot(cancelled=cancelled) as cooldown:
            if cancelled():
                raise RequestCancelled('Discord request cancelled')
            http = session if session is not None else get_discord_session(**(client_options or {}))
            response = http.get(f"https://discord.com/api/v9{path}",
                                headers={"Authorization": token}, timeout=15)
            if response.status_code == 429:
                try:
                    cooldown(max(3.0, float(response.json().get("retry_after", 60))))
                except (ValueError, TypeError):
                    cooldown(60.0)
                return None
            if response.headers.get("X-RateLimit-Remaining") == "0":
                cooldown(float(response.headers.get("X-RateLimit-Reset-After", 3)))
            return response.json() if response.status_code == 200 else None
    return fetch
