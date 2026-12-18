from __future__ import annotations

import httpx


class TelegramError(Exception):
    retryable = False


class TelegramTransientError(TelegramError):
    retryable = True


class TelegramPermanentError(TelegramError):
    retryable = False


class TelegramClient:
    def __init__(self, http: httpx.AsyncClient, bot_token: str) -> None:
        self._http = http
        self._token = bot_token

    async def send_message(self, chat_id: int, text: str) -> None:
        url = f"https://api.telegram.org/bot{self._token}/sendMessage"
        payload = {"chat_id": chat_id, "text": text[:4096]}
        try:
            response = await self._http.post(url, json=payload, timeout=10.0)
        except httpx.RequestError:
            raise TelegramTransientError("telegram request failed") from None

        if response.status_code == 200:
            try:
                body = response.json()
            except ValueError:
                raise TelegramTransientError("invalid telegram response") from None
            if body.get("ok") is True:
                return
            raise TelegramPermanentError("telegram rejected message")

        if response.status_code == 429 or 500 <= response.status_code < 600:
            raise TelegramTransientError("telegram unavailable")
        raise TelegramPermanentError("telegram rejected message")