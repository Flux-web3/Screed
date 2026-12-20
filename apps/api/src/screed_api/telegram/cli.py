"""``screed-telegram`` — operator commands for the Telegram bot.

    screed-telegram me              # verify the token (getMe)
    screed-telegram webhook-info    # current webhook registration
    screed-telegram set-webhook https://api.example.com/v1/telegram/webhook
    screed-telegram delete-webhook

Reads ``TELEGRAM_BOT_TOKEN`` and ``TELEGRAM_WEBHOOK_SECRET`` from the
environment. These commands change the live bot's configuration: run them
only for an authorized bot and deployment. Output never includes the token
or the webhook secret.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from screed_api.config import get_settings, require_safe_production
from screed_api.telegram.bot import MENU_COMMANDS
from screed_api.telegram.client import TelegramClient, TelegramError

SAFE_WEBHOOK_FIELDS = (
    "url",
    "has_custom_certificate",
    "pending_update_count",
    "last_error_date",
    "last_error_message",
    "max_connections",
    "allowed_updates",
)


def _redacted(info: Any) -> dict[str, Any]:
    if not isinstance(info, dict):
        return {}
    return {key: info[key] for key in SAFE_WEBHOOK_FIELDS if key in info}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="screed-telegram", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("me", help="verify the bot token")
    commands.add_parser("webhook-info", help="show the webhook registration")
    set_hook = commands.add_parser("set-webhook", help="register the webhook URL")
    set_hook.add_argument("url", help="public HTTPS URL ending in /v1/telegram/webhook")
    set_hook.add_argument("--drop-pending", action="store_true", help="discard queued updates")
    commands.add_parser("delete-webhook", help="remove the webhook registration")
    menu = commands.add_parser(
        "configure-menu", help="set the command list and the Mini App menu button"
    )
    menu.add_argument(
        "--web-app-url",
        help="public https:// URL of the Mini App (e.g. https://<web>/miniapp); "
        "omit to show the command list instead",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    require_safe_production(settings)
    client = TelegramClient.from_settings(settings)
    if client is None:
        print("TELEGRAM_BOT_TOKEN is not set", file=sys.stderr)
        return 2
    try:
        if args.command == "me":
            me = client.get_me()
            output: Any = {k: me.get(k) for k in ("id", "username", "can_join_groups")}
        elif args.command == "webhook-info":
            output = _redacted(client.get_webhook_info())
        elif args.command == "set-webhook":
            if not args.url.startswith("https://") or not args.url.endswith("/v1/telegram/webhook"):
                print("the URL must be https:// and end with /v1/telegram/webhook", file=sys.stderr)
                return 2
            if settings.telegram_webhook_secret is None:
                print("TELEGRAM_WEBHOOK_SECRET is not set", file=sys.stderr)
                return 2
            client.set_webhook(
                args.url,
                settings.telegram_webhook_secret.get_secret_value(),
                drop_pending=args.drop_pending,
            )
            output = _redacted(client.get_webhook_info())
        elif args.command == "configure-menu":
            url = args.web_app_url
            if url is not None and not url.startswith("https://"):
                print("the Mini App URL must be https://", file=sys.stderr)
                return 2
            client.set_my_commands(list(MENU_COMMANDS))
            client.set_chat_menu_button(url)
            output = {"commands": [c for c, _ in MENU_COMMANDS], "menu_button": url or "commands"}
        else:
            client.delete_webhook()
            output = {"deleted": True}
    except TelegramError as error:
        print(f"telegram error: {error.kind}: {error.description}", file=sys.stderr)
        return 1
    finally:
        client.close()
    print(json.dumps(output, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
