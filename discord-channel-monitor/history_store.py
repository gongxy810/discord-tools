"""Local, channel-scoped message history (SQLite).

Each successful page is committed with its cursor. A failed request cannot move
the cursor. Messages stay on disk for KEEP_DAYS days; the catch-up covers three sessions.
"""
import json
import sqlite3
from pathlib import Path
from datetime import datetime, timedelta, timezone

from account_profile import account_id_for_token, active_profile
from discord_http import get_discord_session
from discord_request_budget import request_slot
from alert_parser import embed_text
from trading_days import NY_TZ, recent_trading_days, history_window_start

DISCORD_EPOCH = 1420070400000
KEEP_DAYS = 10          # must stay longer than three trading sessions (holiday weekends included)


def snowflake(dt):
    return (int(dt.timestamp() * 1000) - DISCORD_EPOCH) << 22


def in_history_window(message, now=None):
    try:
        dt = datetime.fromisoformat(message['timestamp'].replace('Z', '+00:00'))
        if dt.tzinfo is None:
            return False
        return dt.astimezone(NY_TZ).date() in recent_trading_days(now)
    except (KeyError, ValueError, TypeError):
        return False


class HistorySyncStopped(RuntimeError):
    """Stop the whole history round and require an explicit user restart."""

    def __init__(self, message, *, http_status=None, account_id=None):
        super().__init__(message)
        self.http_status = http_status
        self.account_id = account_id


class HistoryStore:
    def __init__(self, path=None, *, account_id=None):
        if path is None:
            profile = active_profile()
            path = profile.history_db_path
            if account_id is None:
                account_id = profile.account_id
        self.path = Path(path)
        self.account_id = str(account_id or "").strip()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._held = None
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS messages (
                    channel TEXT NOT NULL, id INTEGER NOT NULL, body TEXT NOT NULL,
                    PRIMARY KEY(channel, id));
                CREATE TABLE IF NOT EXISTS progress (
                    channel TEXT PRIMARY KEY, forward INTEGER, floor INTEGER);
                CREATE TABLE IF NOT EXISTS imports (path TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            ''')
            if self.account_id:
                row = db.execute("SELECT value FROM meta WHERE key='account_id'").fetchone()
                if row is None:
                    db.execute("INSERT INTO meta(key, value) VALUES ('account_id', ?)", (self.account_id,))
                elif row[0] != self.account_id:
                    raise ValueError('History store belongs to a different account')

    def hold_open(self):
        """For the running app: write-ahead log plus one idle connection until close(). A live
        message is then saved without waiting for the disk (8-90 ms on the UI thread before).
        A power cut can lose the last messages, never damage the file; the saved cursor is lost
        with them, so they are fetched again."""
        if self._held is None:
            db = sqlite3.connect(self.path, timeout=15)
            try:
                wal = db.execute('PRAGMA journal_mode=WAL').fetchone()[0] == 'wal'
                db.execute('SELECT COUNT(*) FROM progress').fetchone()    # really opens the log
            except sqlite3.Error:                    # busy right now: keep the safe default
                wal = False
            if wal:
                self._held = db
            else:
                db.close()

    def close(self):
        held, self._held = self._held, None
        if held is not None:
            held.close()

    def connect(self):
        # Callers use a short-lived connection per operation, including workers.
        from contextlib import contextmanager

        @contextmanager
        def connection():
            db = sqlite3.connect(self.path, timeout=15)
            try:
                if self._held is not None:
                    db.execute('PRAGMA synchronous=NORMAL')
                with db:
                    yield db
            finally:
                db.close()
        return connection()

    @staticmethod
    def _insert(db, channel, messages):
        for message in messages:
            if str(message.get('channel_id', channel)) != channel:
                raise ValueError('History channel mismatch')
            body = {k: v for k, v in message.items() if not k.startswith('_')}
            body['channel_id'] = channel
            if body.get('embeds') and not body.get('embed_text'):
                body['embed_text'] = embed_text(body)   # backfilled REST pages too
            db.execute('INSERT OR IGNORE INTO messages VALUES (?, ?, ?)',
                       (channel, int(body['id']), json.dumps(body, ensure_ascii=False)))

    def save(self, channel, messages, advance=False, filter_fn=None):
        if not messages:
            return
        to_save = [m for m in messages if filter_fn(m)] if filter_fn else messages
        with self.connect() as db:
            if to_save:
                self._insert(db, channel, to_save)
            if advance:
                self._forward(db, channel, max(int(m['id']) for m in messages))

    @staticmethod
    def _forward(db, channel, cursor):
        db.execute('''INSERT INTO progress(channel, forward) VALUES (?, ?)
                      ON CONFLICT(channel) DO UPDATE SET
                      forward=MAX(COALESCE(forward, 0), excluded.forward)''', (channel, cursor))

    def prune(self, now=None, days=KEEP_DAYS):
        """Delete messages older than `days` days for good; returns how many. The sync cursors
        stay, so nothing is downloaded again. The file keeps its size and reuses the space."""
        cutoff = snowflake((now or datetime.now(timezone.utc)) - timedelta(days=days))
        with self.connect() as db:
            return db.execute('DELETE FROM messages WHERE id<?', (cutoff,)).rowcount

    def channels(self):
        with self.connect() as db:
            return [row[0] for row in db.execute('SELECT DISTINCT channel FROM messages')]

    def recent(self, channel, limit=500):
        """Newest `limit` stored messages of a channel, oldest first, with no time window."""
        with self.connect() as db:
            rows = db.execute('SELECT body FROM messages WHERE channel=? ORDER BY id DESC LIMIT ?',
                              (channel, int(limit))).fetchall()
        return [json.loads(body) for (body,) in reversed(rows)]

    def visible(self, channel, now=None, allow_weekend=False):
        cutoff = snowflake(history_window_start(now))
        with self.connect() as db:
            rows = db.execute('SELECT body FROM messages WHERE channel=? AND id>=? ORDER BY id',
                              (channel, cutoff)).fetchall()
        if allow_weekend:
            start_dt = history_window_start(now)
            def _check(m):
                try:
                    dt = datetime.fromisoformat(m['timestamp'].replace('Z', '+00:00'))
                    return dt.astimezone(NY_TZ) >= start_dt
                except Exception:
                    return False
            return [m for (body,) in rows if _check(m := json.loads(body))]
        return [m for (body,) in rows if in_history_window(m := json.loads(body), now)]

    def sync(self, channel, fetch_page, now=None, cancelled=lambda: False, filter_fn=None):
        """Fill the older missing tail, then fetch strictly after the saved cursor.

        fetch_page accepts before/after/limit. Gateway messages must be buffered
        by the caller during sync so they cannot jump over a missing REST page.
        """
        now = now or datetime.now(timezone.utc)
        cutoff = snowflake(history_window_start(now))
        with self.connect() as db:
            bounds = db.execute('SELECT MIN(id), MAX(id) FROM messages WHERE channel=?', (channel,)).fetchone()
            state = db.execute('SELECT forward, floor FROM progress WHERE channel=?', (channel,)).fetchone()
        oldest, newest = bounds
        cursor, floor = state if state else (None, None)

        # Existing batches are reused. Only fetch BEFORE the oldest cached row.
        if newest is not None and newest >= cutoff and (floor is None or floor > cutoff):
            before = oldest
            while before > cutoff:
                if cancelled():
                    return False
                page = fetch_page(before=str(before), limit=100)
                if page and any(int(m['id']) >= before for m in page):
                    raise ValueError('History page did not advance backwards')
                self.save(channel, page, filter_fn=filter_fn)
                if not page or len(page) < 100:
                    break
                before = min(int(m['id']) for m in page)
            with self.connect() as db:
                db.execute('''INSERT INTO progress(channel, floor) VALUES (?, ?)
                              ON CONFLICT(channel) DO UPDATE SET floor=excluded.floor''', (channel, cutoff))
        elif newest is None or newest < cutoff:
            # A fresh window never requests all-time history.
            cursor = max(cursor or 0, cutoff - 1)
            with self.connect() as db:
                db.execute('''INSERT INTO progress(channel, floor) VALUES (?, ?)
                              ON CONFLICT(channel) DO UPDATE SET floor=excluded.floor''', (channel, cutoff))

        cursor = max(cursor or cutoff - 1, cutoff - 1)
        while True:
            if cancelled():
                return False
            page = fetch_page(after=str(cursor), limit=100)
            if page and any(int(m['id']) <= cursor for m in page):
                raise ValueError('History page did not advance forwards')
            self.save(channel, page, advance=True, filter_fn=filter_fn)
            if page:
                cursor = max(int(m['id']) for m in page)
            if len(page) < 100:
                break
        with self.connect() as db:
            # Covers an empty interval too; only after the complete scan succeeds.
            self._forward(db, channel, max(cursor, snowflake(now) - 1))
            db.execute('UPDATE progress SET floor=? WHERE channel=?', (cutoff, channel))
        return True


def discord_page_fetcher(token, channel, allowed=lambda: True, *, session=None, client_options=None, account_id=None):
    expected_account = str(account_id or "").strip() or account_id_for_token(token)

    def fetch(**params):
        with request_slot(cancelled=lambda: not allowed()) as cooldown:
            # Recheck AFTER waiting for the shared request budget.
            if not allowed():
                raise RuntimeError('History sync cancelled or outside monitoring hours')
            http = session if session is not None else get_discord_session(**(client_options or {}))
            response = http.get(
                f'https://discord.com/api/v9/channels/{channel}/messages',
                params=params, headers={'Authorization': token}, timeout=15)
            if response.status_code == 429:
                try:
                    delay = max(3.0, float(response.json().get('retry_after', 60)))
                except (ValueError, TypeError):
                    delay = 60.0
                cooldown(delay)
                raise HistorySyncStopped(
                    f'HTTP 429: 暂停补齐，保留进度，冷却 {delay:g} 秒',
                    http_status=429,
                    account_id=expected_account,
                )
            if response.status_code in (401, 403):
                raise HistorySyncStopped(
                    f'历史补齐 HTTP {response.status_code}，已停止自动补齐，请检查权限',
                    http_status=response.status_code,
                    account_id=expected_account,
                )
            if response.headers.get('X-RateLimit-Remaining') == '0':
                cooldown(float(response.headers.get('X-RateLimit-Reset-After', 3)))
            if response.status_code != 200:
                # Never log response bodies or authentication headers.
                raise RuntimeError(f'历史补齐 HTTP {response.status_code}，保留进度')
            page = response.json()
            if not isinstance(page, list):
                raise ValueError('Invalid history response')
            return page
    return fetch
