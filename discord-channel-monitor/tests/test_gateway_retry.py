import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from websockets.exceptions import ConnectionClosedError
from websockets.frames import Close

from discord_listener import AUTH_REJECTED_STATUSES, DiscordGatewayClient


def closed(code):
    """Discord closed the connection with this code."""
    return ConnectionClosedError(Close(code, ''), None)


class Socket:
    def __init__(self, messages):
        self.recv = AsyncMock(side_effect=[json.dumps(m) for m in messages])
        self.send = AsyncMock()
        self.close = AsyncMock()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass


class TestGatewayRetry(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        for name in ('record_status', 'record_event'):
            diagnostic = patch(f'discord_listener.{name}')
            setattr(self, name, diagnostic.start())
            self.addCleanup(diagnostic.stop)
        fetch = patch('discord_http.fetch_client_build_number', return_value=None)
        fetch.start()
        self.addCleanup(fetch.stop)

    async def test_final_status_keeps_close_codes(self):
        exc = RuntimeError('secret-token must not be logged')
        exc.sent = SimpleNamespace(code=1009)
        exc.rcvd = SimpleNamespace(code=1000)
        statuses = []
        client = DiscordGatewayClient('offline', '123', lambda m: None, statuses.append)
        client.is_running = True
        with patch('discord_listener.websockets.connect', side_effect=exc), \
             patch.object(client, '_wait_before_retry', AsyncMock(side_effect=[True, True, True, True, False])):
            await client._connect_gateway()
        self.assertIn('client=1009', statuses[-1])
        self.assertIn('server=1000', statuses[-1])
        self.assertNotIn('secret-token', '\n'.join(statuses))

    def test_uncaught_thread_error_is_terminal(self):
        statuses = []
        client = DiscordGatewayClient('offline', '123', lambda m: None, statuses.append)
        client.is_running = True
        with patch.object(client, '_connect_gateway', AsyncMock(side_effect=RuntimeError('private'))):
            client._run_loop()
        self.assertFalse(client.is_running)
        self.assertIn('已停止自动监听', statuses[-1])
        self.assertNotIn('private', statuses[-1])

    async def run_failures(self, factory):
        statuses = []
        client = DiscordGatewayClient('offline-test', ['123', '456'], lambda msg: None, statuses.append)
        client.is_running = True
        with patch('discord_listener.websockets.connect', side_effect=factory) as connect, \
             patch.object(client, '_wait_before_retry', AsyncMock(side_effect=[True, True, True, True, False])) as wait, \
             patch('discord_listener.random.uniform', return_value=0):
            await client._connect_gateway()
        self.assertFalse(client.is_running)
        self.assertEqual(connect.call_count, 5)
        self.assertEqual(connect.call_args.kwargs["max_size"], 16 * 1024 * 1024)
        self.assertEqual([c.args[0] for c in wait.call_args_list], [10, 20, 40, 60, 300])
        self.assertIn('等待网络恢复', statuses[-1])
        return client

    async def test_missing_proxy_dependency_stops_without_retry(self):
        statuses = []
        client = DiscordGatewayClient('offline', '123', lambda m: None, statuses.append)
        client.is_running = True
        with patch('discord_listener.websockets.connect', side_effect=ImportError('python-socks')), \
             patch.object(client, '_wait_before_retry', AsyncMock()) as wait:
            await client._connect_gateway()
        wait.assert_not_called()
        self.assertFalse(client.is_running)
        self.assertIn('python-socks', statuses[-1])

    async def test_network_failures_cool_down(self):
        await self.run_failures(OSError)

    async def test_network_retries_after_cooldown_without_manual_reset(self):
        client = DiscordGatewayClient('offline', '123', lambda m: None)
        client.is_running = True
        with patch('discord_listener.websockets.connect', side_effect=OSError) as connect, \
             patch.object(client, '_wait_before_retry', AsyncMock(side_effect=[True] * 5 + [False])) as wait, \
             patch('discord_listener.random.uniform', return_value=0):
            await client._connect_gateway()
        self.assertEqual(connect.call_count, 6)
        self.assertEqual([c.args[0] for c in wait.call_args_list], [10, 20, 40, 60, 300, 10])

    async def test_invalid_hello_uses_same_budget(self):
        await self.run_failures(lambda *a, **k: Socket([{'op': 0}]))

    async def test_server_reconnects_and_short_ready_do_not_reset(self):
        for opcode in (7, 9):
            with self.subTest(opcode=opcode):
                await self.run_failures(lambda *a, **k: Socket([
                    {'op': 10, 'd': {'heartbeat_interval': 45000}},
                    {'op': 0, 't': 'READY', 'd': {'session_id': 'offline'}},
                    {'op': opcode, 'd': False},
                ]))

    async def test_rate_limit_and_auth_stop_immediately(self):
        for code in (4003, 4004, 4008):
            exc = RuntimeError('offline')
            exc.rcvd = SimpleNamespace(code=code)
            client = DiscordGatewayClient('offline', '123', lambda m: None)
            client.is_running = True
            with patch('discord_listener.websockets.connect', side_effect=exc) as connect, \
                 patch.object(client, '_wait_before_retry', AsyncMock()) as wait:
                await client._connect_gateway()
            self.assertFalse(client.is_running)
            connect.assert_called_once()
            wait.assert_not_called()

    async def test_gateway_http_429_stops_without_retry(self):
        exc = RuntimeError('offline')
        exc.response = SimpleNamespace(status_code=429)
        client = DiscordGatewayClient('offline', '123', lambda m: None)
        client.is_running = True
        with patch('discord_listener.websockets.connect', side_effect=exc) as connect, \
             patch.object(client, '_wait_before_retry', AsyncMock()) as wait:
            await client._connect_gateway()
        connect.assert_called_once()
        wait.assert_not_called()
        self.assertFalse(client.is_running)

    async def test_stop_or_offhours_interrupt_wait(self):
        client = DiscordGatewayClient('offline', '123', lambda m: None)
        client.is_running = False
        self.assertFalse(await client._wait_before_retry(60))
        client.is_running = True
        client.should_connect = lambda: False
        self.assertFalse(await client._wait_before_retry(60))

    async def test_network_back_ends_only_a_wait_for_the_network(self):
        client = DiscordGatewayClient('offline', '123', lambda m: None)
        client.is_running, client.reconnect_count = True, 4
        client.network_restored()
        with patch('discord_listener.record_event'):
            self.assertTrue(await asyncio.wait_for(client._wait_before_retry(60, network=True), 1))
            self.assertEqual(client.reconnect_count, 0)
            with self.assertRaises(asyncio.TimeoutError):          # e.g. Discord ended the session
                await asyncio.wait_for(client._wait_before_retry(60), 0.05)

    async def test_only_network_failures_wait_for_the_network(self):
        for error, network in ((OSError('no route'), True), (closed(4000), False)):
            client = DiscordGatewayClient('offline', '123', lambda m: None)
            client.is_running = True
            client.network_restored()                              # from before this try: forgotten
            with patch('discord_listener.websockets.connect', side_effect=error), \
                 patch('discord_listener.record_event'), \
                 patch.object(client, '_wait_before_retry', AsyncMock(return_value=False)) as wait:
                await client._connect_gateway()
            self.assertEqual(wait.await_args.kwargs['network'], network)
            self.assertFalse(client._network_back.is_set())

    async def test_stable_session_resets_failure_count(self):
        client = DiscordGatewayClient('offline', '123', lambda m: None)
        client.is_running = True
        client.reconnect_count = 4
        client.STABLE_SECONDS = 0
        socket = Socket([
            {'op': 10, 'd': {'heartbeat_interval': 45000}},
            {'op': 0, 't': 'RESUMED', 'd': {}},
            {'op': 7},
        ])
        with patch('discord_listener.websockets.connect', return_value=socket), \
             patch.object(client, '_wait_before_retry', AsyncMock(return_value=False)) as wait:
            await client._connect_gateway()
        self.assertEqual(client.reconnect_count, 1)
        wait.assert_awaited_once()


HELLO = {'op': 10, 'd': {'heartbeat_interval': 45000}}
READY = {'op': 0, 't': 'READY', 's': 1, 'd': {'session_id': 'sess', 'resume_gateway_url': 'wss://resume.example'}}


class TestQuickResume(unittest.IsolatedAsyncioTestCase):
    """A working session that Discord ends (OP 7 / OP 9) or the network drops is resumed at once,
    with a close code that keeps the session alive, and every step is logged."""

    def setUp(self):
        self.events = []
        for name in ('record_status', 'record_event'):
            target = patch(f'discord_listener.{name}',
                           side_effect=(lambda e, path=None, **f: self.events.append(dict(f, event=e))) if name == 'record_event' else None)
            target.start()
            self.addCleanup(target.stop)
        fetch = patch('discord_http.fetch_client_build_number', return_value=None)
        fetch.start()
        self.addCleanup(fetch.stop)

    def client(self):
        statuses = []
        client = DiscordGatewayClient('offline', '123', lambda m: None, statuses.append)
        client.is_running = True
        client.QUICK_RESUME_AFTER_SECONDS = 0      # the session in these tests is only milliseconds old
        return client, statuses

    async def run_sockets(self, client, sockets, waits):
        with patch('discord_listener.websockets.connect', side_effect=sockets) as connect, \
             patch.object(client, '_wait_before_retry', AsyncMock(side_effect=waits)) as wait:
            await client._connect_gateway()
        return connect, wait

    async def test_op7_closes_with_4000_and_resumes_quickly(self):
        client, statuses = self.client()
        first = Socket([HELLO, READY, {'op': 0, 't': 'MESSAGE_CREATE', 's': 2, 'd': {'channel_id': '9'}}, {'op': 7, 'd': None}])
        second = Socket([HELLO, {'op': 0, 't': 'MESSAGE_CREATE', 's': 3, 'd': {'channel_id': '9'}},
                         {'op': 0, 't': 'RESUMED', 's': 4, 'd': {}}, {'op': 7, 'd': None}])
        connect, wait = await self.run_sockets(client, [first, second], [True, False])
        first.close.assert_awaited_with(code=4000)
        self.assertEqual(wait.call_args_list[0].args[0], 0)                # Discord asked for it: no wait
        self.assertEqual(client.reconnect_count, 0)
        self.assertEqual(connect.call_args_list[1].args[0], 'wss://resume.example/?v=9&encoding=json')
        resume = json.loads(second.send.await_args_list[0].args[0])
        self.assertEqual((resume['op'], resume['d']['session_id'], resume['d']['seq']), (6, 'sess', 2))
        self.assertIn('快速重连 (OP 7 Reconnect)', '\n'.join(statuses))
        drop = next(e for e in self.events if e['event'] == 'disconnected')
        self.assertEqual((drop['reason'], drop['op'], drop['will_resume']), ('op7_reconnect', 7, True))
        up = [e for e in self.events if e['event'] == 'connected']
        self.assertEqual([(e['mode'], e.get('replayed_events')) for e in up], [('identify', None), ('resume', 1)])
        self.assertIsNotNone(up[1]['downtime_s'])
        self.assertNotIn('offline', json.dumps(self.events))                 # never the token

    async def test_identifies_as_the_windows_chrome_client_with_handshake_headers(self):
        ua = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36'
        client = DiscordGatewayClient(
            'offline', '123', lambda m: None,
            user_agent=ua, locale='en-US', os_version='11', build_number=432100, auto_fetch_build_number=False,
        )
        client.is_running = True
        client.QUICK_RESUME_AFTER_SECONDS = 0
        socket = Socket([HELLO, READY, {'op': 7}])
        connect, _wait = await self.run_sockets(client, [socket], [False])
        self.assertEqual(
            connect.call_args.kwargs['additional_headers'],
            {'User-Agent': ua, 'Origin': 'https://discord.com'},
        )
        self.assertEqual(connect.call_args.kwargs['user_agent_header'], ua)
        identify = json.loads(socket.send.await_args_list[0].args[0])
        self.assertEqual(identify['op'], 2)
        properties = identify['d']['properties']
        self.assertEqual(properties['os'], 'Windows')
        self.assertEqual(properties['browser'], 'Chrome')
        self.assertEqual(properties['os_version'], '11')
        self.assertEqual(properties['system_locale'], 'en-US')
        self.assertEqual(properties['browser_user_agent'], ua)
        self.assertEqual(properties['browser_version'], '151.0.0.0')
        self.assertEqual(properties['release_channel'], 'stable')
        self.assertEqual(properties['client_build_number'], 432100)
        self.assertIsNone(properties['client_event_source'])
        self.assertNotIn('token', properties)

    async def test_legacy_websockets_uses_extra_headers(self):
        ua = 'Mozilla/5.0 Chrome/151.0.0.0 Safari/537.36'
        client = DiscordGatewayClient(
            'offline', '123', lambda m: None,
            user_agent=ua, build_number=432100, auto_fetch_build_number=False,
        )
        client.is_running = True
        client.QUICK_RESUME_AFTER_SECONDS = 0
        calls = []

        def legacy_connect(uri, extra_headers=None, ping_interval=None, open_timeout=None, close_timeout=None, max_size=None):
            calls.append((uri, extra_headers))
            return Socket([HELLO, READY, {'op': 7}])

        with patch('discord_listener.websockets.connect', new=legacy_connect), \
             patch.object(client, '_wait_before_retry', AsyncMock(return_value=False)):
            await client._connect_gateway()
        self.assertEqual(calls[0][1], {'User-Agent': ua, 'Origin': 'https://discord.com'})

    async def test_op9_not_resumable_identifies_after_a_short_wait(self):
        client, _statuses = self.client()
        first = Socket([HELLO, READY, {'op': 9, 'd': False}])
        second = Socket([HELLO, READY, {'op': 7}])
        with patch('discord_listener.random.uniform', side_effect=lambda a, b: b):
            _connect, wait = await self.run_sockets(client, [first, second], [True, False])
        self.assertEqual(wait.call_args_list[0].args[0], 5)                  # Discord: wait 1-5 s
        self.assertEqual(json.loads(second.send.await_args_list[0].args[0])['op'], 2)
        drop = next(e for e in self.events if e['event'] == 'disconnected')
        self.assertEqual((drop['reason'], drop['resumable'], drop['will_resume']), ('op9_invalid_session', False, False))

    async def test_network_drop_logs_close_code_and_reason(self):
        client, _statuses = self.client()
        closed = ConnectionError('gone')
        closed.rcvd = SimpleNamespace(code=1006, reason='abnormal')
        first = Socket([HELLO, READY])
        first.recv.side_effect = [json.dumps(HELLO), json.dumps(READY), closed]
        await self.run_sockets(client, [first], [False])
        drop = next(e for e in self.events if e['event'] == 'disconnected')
        self.assertEqual((drop['close_code'], drop['close_reason']), (1006, 'abnormal'))
        self.assertEqual(drop['error'], 'ConnectionError server=1006')

    async def test_a_rejected_token_is_never_submitted_twice(self):
        for code, reason in ((4003, 'not_authenticated'), (4004, 'authentication_failed')):
            with self.subTest(code=code):
                self.events.clear()
                client, statuses = self.client()
                first = Socket([HELLO, READY])
                closed = ConnectionError('private request')
                closed.rcvd = SimpleNamespace(code=code, reason='private close reason')
                first.recv.side_effect = [json.dumps(HELLO), json.dumps(READY), closed]
                connect, wait = await self.run_sockets(client, [first], [])
                connect.assert_called_once()
                wait.assert_not_awaited()
                drops = [event for event in self.events if event['event'] == 'disconnected']
                self.assertEqual([(d['close_code'], d['reason'], d['will_resume']) for d in drops],
                                 [(code, reason, False)])
                self.assertEqual((client.session_id, client.seq, client.resume_url), (None, None, None))
                self.assertFalse(client.is_running)
                self.assertEqual(statuses[-1], AUTH_REJECTED_STATUSES[code])
                self.assertNotIn('private', json.dumps([self.events, statuses]))
                self.assertNotIn('offline', json.dumps([self.events, statuses]))

    async def test_short_sessions_still_back_off(self):
        client, _statuses = self.client()
        client.QUICK_RESUME_AFTER_SECONDS = 3600
        await self.run_sockets(client, [Socket([HELLO, READY, {'op': 7}])], [False])
        retry = next(e for e in self.events if e['event'] == 'retry')
        self.assertFalse(retry['quick'])
        self.assertGreaterEqual(retry['delay_s'], 10)


class TestDiagnosticsFile(unittest.TestCase):
    def test_events_are_appended_and_rotated(self):
        import tempfile
        from pathlib import Path
        import connection_diagnostics as diag
        with tempfile.TemporaryDirectory() as tmp, patch.object(diag, 'PATH', Path(tmp) / 'c.jsonl'), \
                patch.object(diag, 'MAX_BYTES', 200):
            for i in range(6):
                diag.record_event('disconnected', reason='op7_reconnect', close_code=None, attempt=i)
            lines = [json.loads(l) for l in diag.PATH.read_text(encoding='utf-8').splitlines()]
            self.assertTrue(diag.PATH.with_name('c.jsonl.1').exists())
            self.assertEqual(lines[-1]['attempt'], 5)
            self.assertNotIn('close_code', lines[-1])
