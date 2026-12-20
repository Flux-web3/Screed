"""Bot menu and Mini App button configuration (mocked Bot API; no network)."""

from __future__ import annotations

import json

import httpx
import pytest

from screed_api.telegram import cli
from screed_api.telegram.bot import COMMANDS, HELP, MENU_COMMANDS
from screed_api.telegram.client import TelegramClient


def recording_client() -> tuple[TelegramClient, list[tuple[str, dict]]]:
    calls: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path.rsplit("/", 1)[1], json.loads(request.content or b"{}")))
        return httpx.Response(200, json={"ok": True, "result": True})

    return TelegramClient("123:ABC", transport=httpx.MockTransport(handler)), calls


def test_menu_commands_exist_and_are_documented() -> None:
    for command, description in MENU_COMMANDS:
        if command != "help":
            assert f"/{command}" in COMMANDS and f"/{command}" in HELP
        assert 0 < len(description) <= 256


def test_client_sets_commands_and_mini_app_button() -> None:
    client, calls = recording_client()
    client.set_my_commands(list(MENU_COMMANDS))
    client.set_chat_menu_button("https://web.example/miniapp")
    client.set_chat_menu_button(None)
    assert calls[0][0] == "setMyCommands"
    assert [c["command"] for c in calls[0][1]["commands"]] == [c for c, _ in MENU_COMMANDS]
    assert calls[1] == (
        "setChatMenuButton",
        {
            "menu_button": {
                "type": "web_app",
                "text": "Open SCREED",
                "web_app": {"url": "https://web.example/miniapp"},
            }
        },
    )
    assert calls[2][1] == {"menu_button": {"type": "commands"}}


def test_cli_configure_menu(monkeypatch, capsys) -> None:
    client, calls = recording_client()
    monkeypatch.setattr(cli.TelegramClient, "from_settings", classmethod(lambda c, s: client))
    assert cli.main(["configure-menu", "--web-app-url", "http://insecure"]) == 2
    assert calls == []
    client, calls = recording_client()
    monkeypatch.setattr(cli.TelegramClient, "from_settings", classmethod(lambda c, s: client))
    assert cli.main(["configure-menu", "--web-app-url", "https://web.example/miniapp"]) == 0
    assert [name for name, _ in calls] == ["setMyCommands", "setChatMenuButton"]
    assert "123:ABC" not in capsys.readouterr().out


@pytest.mark.parametrize("argv", [["configure-menu"]])
def test_cli_without_token(monkeypatch, argv) -> None:
    monkeypatch.setattr(cli.TelegramClient, "from_settings", classmethod(lambda c, s: None))
    assert cli.main(argv) == 2
