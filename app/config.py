from __future__ import annotations

import os
import re
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()

SECRET_PATTERN = re.compile(r"^[A-Za-z0-9_-]{32,256}$")
BOT_TOKEN_PATTERN = re.compile(r"^\d+:[A-Za-z0-9_-]{30,}$")


class ConfigError(RuntimeError):
    pass


def _validate_path(path: str) -> str:
    if (
        not path.startswith("/")
        or "//" in path
        or ".." in path
        or "?" in path
        or "#" in path
        or "\\" in path
    ):
        raise ConfigError("WEBHOOK_PATH must be a simple path starting with /")
    return path


WEBHOOK_PATH = _validate_path(os.getenv("WEBHOOK_PATH", "/webhook"))


@dataclass(frozen=True)
class Settings:
    bot_token: str
    webhook_secret: str
    allowed_user_ids: frozenset[int]
    contact_chat_id: int | None


def _require(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is required")
    return value


def _allowed_ids() -> frozenset[int]:
    raw = os.getenv("ALLOWED_USER_IDS", "").strip()
    if not raw:
        return frozenset()
    ids: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.add(int(part))
        except ValueError:
            raise ConfigError(
                "ALLOWED_USER_IDS must be a comma-separated list of integers"
            ) from None
    return frozenset(ids)


def load_settings() -> Settings:
    secret = _require("WEBHOOK_SECRET")
    if not SECRET_PATTERN.fullmatch(secret):
        raise ConfigError(
            "WEBHOOK_SECRET must be 32-256 characters from A-Z a-z 0-9 _ -"
        )
    token = _require("BOT_TOKEN")
    if not BOT_TOKEN_PATTERN.fullmatch(token):
        raise ConfigError("BOT_TOKEN does not look like a Telegram bot token")
    return Settings(
        bot_token=token,
        webhook_secret=secret,
        allowed_user_ids=_allowed_ids(),
        contact_chat_id=_contact_chat_id(),
    )


def _contact_chat_id() -> int | None:
    raw = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        raise ConfigError("TELEGRAM_CHAT_ID must be an integer") from None