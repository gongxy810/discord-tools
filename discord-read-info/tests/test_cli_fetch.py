import argparse
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cli
import discord_api


def args(out):
    return argparse.Namespace(channel_id="111111111111111111", days=None, hours=None, out=str(out), author=None)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(cli, "_load_config", lambda: {})
    monkeypatch.setattr(discord_api, "get_token", lambda: "offline-test")


@pytest.mark.parametrize("error", [RuntimeError('HTTP 500: {"message": "bad \\ thing"}\n'), KeyboardInterrupt()])
def test_failed_fetch_keeps_every_page_and_reports_json(tmp_path, monkeypatch, capsys, error):
    pages = [[{"id": str(i)} for i in range(n)] for n in (1, 2, 3)]

    def fetch(*_a, on_page, **_k):
        for page in pages:
            on_page(page)
        raise error
    monkeypatch.setattr(discord_api, "fetch_messages", fetch)
    out = tmp_path / "out.json"
    if isinstance(error, Exception):
        assert cli.cmd_fetch(args(out)) == 1
        assert 'bad \\ thing' in json.loads(capsys.readouterr().err)["error"]
    else:
        with pytest.raises(KeyboardInterrupt):
            cli.cmd_fetch(args(out))
    assert json.loads(out.read_text(encoding="utf-8")) == pages[-1]


def test_token_error_is_valid_json(monkeypatch, capsys, tmp_path):
    def fail():
        raise RuntimeError('no "token" in C:\\x')
    monkeypatch.setattr(discord_api, "get_token", fail)
    assert cli.cmd_fetch(args(tmp_path / "o.json")) == 1
    assert json.loads(capsys.readouterr().err) == {"error": 'get_token failed: no "token" in C:\\x'}
