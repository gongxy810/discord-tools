import asyncio
import os
import tempfile
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import aiosqlite
import pytest
from tweety.types import Tweet

from core.classes import ParsedTweet
from src.db_function.init_db import init_db
from src.notification import account_tracker as at
from src.notification.utils import is_match_media_type

OLD, NEW = '2026-01-01 00:00:00+00:00', '2026-01-02 00:00:00+00:00'
KEY = ('alice', 'acc1')


def fake_tweet():
    tweet = dict.__new__(Tweet)
    author = SimpleNamespace(username='alice', name='Alice', profile_image_url_https='https://x.test/a_normal.jpg')
    tweet.__dict__.update(author=author, text='hello', media=[], url='https://twitter.com/alice/status/1', is_retweet=False,
                          is_quoted=False, is_reply=False, created_on=datetime(2026, 1, 2, tzinfo=timezone.utc))
    return tweet


@pytest.fixture
async def tracker():
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'DATA_PATH': tmp}):
        await init_db()
        t = at.AccountTracker.__new__(at.AccountTracker)
        t.db_path = os.path.join(tmp, 'tracked_accounts.db')
        t.session, t.sending_retry_tasks, t.db_write_queue = None, set(), asyncio.Queue()
        t.timestamps_ready, t.latest_tweet_timestamps, t.tweets = asyncio.Event(), {}, {'acc1': []}
        t.bot, t._send_notification = MagicMock(), AsyncMock()
        yield t


async def add_rows(t, media_type='11', role='', msg=None):
    async with aiosqlite.connect(t.db_path) as db:
        await db.execute('INSERT INTO user VALUES (?, ?, ?, ?, 1)', ('1', 'alice', OLD, 'acc1'))
        await db.execute('INSERT INTO channel VALUES (?, ?)', ('10', '20'))
        await db.execute('INSERT INTO notification VALUES (?, ?, ?, 1, ?, ?, ?)', ('1', '10', role, '11', media_type, msg))
        await db.commit()


async def run_briefly(coro, seconds=0.3):
    task = asyncio.create_task(coro)
    await asyncio.sleep(seconds)
    crashed = task.done() and task.exception()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert not crashed, crashed


async def notify(t, **parse):
    t.latest_tweet_timestamps[KEY] = OLD
    t.tweets['acc1'] = [fake_tweet()]
    with patch.dict(at.configs, {'tweets_check_period': 0.01}), patch.object(at, 'get_parsed_tweet', AsyncMock(**parse)):
        await run_briefly(t.notification(*KEY))
    return t._send_notification


async def test_stale_db_timestamp_does_not_replace_newer_cache(tracker):
    await add_rows(tracker)
    tracker.latest_tweet_timestamps[KEY] = NEW
    await run_briefly(tracker.timestamp_updater())
    assert tracker.latest_tweet_timestamps[KEY] == NEW


async def test_newer_db_timestamp_is_loaded(tracker):
    await add_rows(tracker)
    tracker.latest_tweet_timestamps[KEY] = '2025-01-01 00:00:00+00:00'
    await run_briefly(tracker.timestamp_updater())
    assert tracker.latest_tweet_timestamps[KEY] == OLD


async def test_parse_failure_still_sends_tweet(tracker):
    await add_rows(tracker)
    send = await notify(tracker, side_effect=RuntimeError('fx down'))
    send.assert_awaited_once()


async def test_deleted_role_and_bad_custom_message_still_send(tracker):
    await add_rows(tracker, role='99', msg='{oops} {url}')
    tracker.bot.get_channel.return_value.guild.get_role.return_value = None
    send = await notify(tracker, side_effect=RuntimeError('fx down'))
    send.assert_awaited_once()
    assert 'https://twitter.com/alice/status/1' in send.await_args.args[1]


@pytest.mark.parametrize('media_type, sent', [('10', True), ('01', False)])
async def test_media_filter_on_parsed_tweet(tracker, media_type, sent):
    await add_rows(tracker, media_type=media_type)
    send = await notify(tracker, return_value=ParsedTweet({'tweet': {}}))
    assert send.await_count == int(sent)


def test_media_filter_with_media():
    parsed = ParsedTweet({'tweet': {'media': {'all': [{'type': 'photo', 'url': 'u'}]}}})
    assert is_match_media_type(parsed, '01') and not is_match_media_type(parsed, '10')


def test_retweet_without_text():
    parsed = ParsedTweet({'tweet': {'reposted_by': {'x': 1}, 'author': {'screen_name': 'bob'}}})
    assert parsed.text.startswith('RT [@bob]')
