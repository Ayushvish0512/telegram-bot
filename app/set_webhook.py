from __future__ import annotations

import argparse
import logging
import os
import sys
from urllib.parse import urlparse

import httpx

from app.config import BOT_TOKEN_PATTERN, SECRET_PATTERN, WEBHOOK_PATH

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


def main() -> int:
    parser = argparse.ArgumentParser(description="Register the Telegram webhook")
    parser.add_argument(
        "--drop-pending-updates",
        action="store_true",
        help="discard updates queued before registration",
    )
    args = parser.parse_args()

    token = os.getenv("BOT_TOKEN", "").strip()
    secret = os.getenv("WEBHOOK_SECRET", "").strip()
    base_url = os.getenv("WEBHOOK_URL", "").strip()

    missing = [
        name
        for name, value in (
            ("BOT_TOKEN", token),
            ("WEBHOOK_SECRET", secret),
            ("WEBHOOK_URL", base_url),
        )
        if not value
    ]
    if missing:
        print(f"Missing environment variables: {', '.join(missing)}", file=sys.stderr)
        return 2

    if not BOT_TOKEN_PATTERN.fullmatch(token):
        print("BOT_TOKEN does not look like a Telegram bot token", file=sys.stderr)
        return 2

    if not SECRET_PATTERN.fullmatch(secret):
        print(
            "WEBHOOK_SECRET must be 32-256 characters from A-Z a-z 0-9 _ -",
            file=sys.stderr,
        )
        return 2

    parsed = urlparse(base_url)
    if parsed.scheme != "https" or not parsed.netloc:
        print("WEBHOOK_URL must be an HTTPS URL", file=sys.stderr)
        return 2

    webhook_url = base_url.rstrip("/") + WEBHOOK_PATH
    payload = {
        "url": webhook_url,
        "secret_token": secret,
        "allowed_updates": ["message"],
    }
    if args.drop_pending_updates:
        payload["drop_pending_updates"] = "true"

    try:
        response = httpx.post(
            f"https://api.telegram.org/bot{token}/setWebhook",
            data=payload,
            timeout=15.0,
        )
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError):
        print("Failed to contact Telegram. Check BOT_TOKEN and network.", file=sys.stderr)
        return 1

    if body.get("ok") is True:
        print(f"Webhook registered: {webhook_url}")
        return 0

    print(
        f"Telegram rejected the webhook: {body.get('description', 'unknown error')}",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())