"""guild/channel/user ID -> display name cache, fed by Gateway events and (rate-limited) REST."""
from i18n import tr
import json
import threading
import time
from pathlib import Path

NAMES_PATH = Path.home() / '.local/state/dennis-tape-monitor/names.json'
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
    def __init__(self, path=NAMES_PATH):
        self.path = Path(path)
        self._lock = threading.Lock()
        # guild_icons: guild id -> icon hash, "" = known to have no icon.
        self._data = {"guilds": {}, "channels": {}, "users": {}, "guild_icons": {}}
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

    def guild_icon_url(self, guild_id, size=64) -> str:
        icon = self._data["guild_icons"].get(str(guild_id or ""), "")
        if not icon:
            return ""
        # PNG works for animated ("a_") icons too (first frame).
        return f"https://cdn.discordapp.com/icons/{guild_id}/{icon}.png?size={size}"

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
        return changed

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
        if changed:
            self.save()
        return changed

    def learn_from_message(self, message: dict) -> bool:
        """Remember how to label configured member tokens (ID / username / global name)."""
        author = message.get("author") or {}
        if not isinstance(author, dict):
            return False
        name = member_display_name(message)
        changed = False
        for key in ("id", "username", "global_name"):
            if author.get(key):
                changed |= self._set("users", str(author[key]).strip().lower(), name)
        return changed

    # ---- REST fallback
    def missing(self, guild_ids=(), channel_ids=()):
        """(kind, id) pairs worth one REST lookup: not cached, not in flight, not recently failed."""
        now = time.time()
        out = []
        with self._lock:
            for kind, ids in (("guilds", guild_ids), ("channels", channel_ids)):
                for raw in ids:
                    key = str(raw or "").strip()
                    known = key in self._data[kind] and (kind != "guilds" or key in self._data["guild_icons"])
                    if not key.isdigit() or known or (kind, key) in self._pending:
                        continue
                    if now - self._failed.get((kind, key), 0) < FAILED_RETRY_SECONDS:
                        continue
                    self._pending.add((kind, key))
                    out.append((kind, key))
        return out

    def resolve(self, kind: str, key: str, fetch_json) -> bool:
        """fetch_json(path) -> dict or None. Records failures so the ID is not re-requested soon."""
        try:
            body = fetch_json(f"/{kind}/{key}")
            name = body.get("name") if isinstance(body, dict) else None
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
        except Exception:
            self._failed[(kind, key)] = time.time()
            return False
        finally:
            with self._lock:
                self._pending.discard((kind, key))


def discord_json_fetcher(token):
    """GET https://discord.com/api/v9{path} under the shared request budget (3s spacing, 429-aware)."""
    import requests
    from discord_request_budget import request_slot

    def fetch(path):
        with request_slot() as cooldown:
            response = requests.get(f"https://discord.com/api/v9{path}",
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
