from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.telegram import TelegramPermanentError, TelegramTransientError

SECRET = "s3cret-s3cret-s3cret-s3cret-s3cret"
TOKEN = "123456789:AAHtestTokenTestTokenTestToken"


class FakeTelegram:
    def __init__(self) -> None:
        self.messages: list[tuple[int, str]] = []
        self.fail_next: Exception | None = None

    async def send_message(self, chat_id: int, text: str) -> None:
        if self.fail_next is not None:
            error = self.fail_next
            self.fail_next = None
            raise error
        self.messages.append((chat_id, text))


def _start_client(monkeypatch, **env):
    monkeypatch.setenv("BOT_TOKEN", TOKEN)
    monkeypatch.setenv("WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("WEBHOOK_URL", "https://example.com")
    monkeypatch.delenv("ALLOWED_USER_IDS", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    client = TestClient(app)
    client.__enter__()
    fake = FakeTelegram()
    app.state.telegram = fake
    client.fake = fake
    return client


@pytest.fixture
def client(monkeypatch):
    test_client = _start_client(monkeypatch)
    yield test_client
    test_client.__exit__(None, None, None)


@pytest.fixture
def locked_client(monkeypatch):
    test_client = _start_client(monkeypatch, ALLOWED_USER_IDS="2")
    yield test_client
    test_client.__exit__(None, None, None)


def make_update(update_id: int, text: str | None, user_id: int = 2) -> dict:
    message = {
        "message_id": update_id,
        "chat": {"id": user_id, "type": "private"},
        "date": 0,
        "from": {"id": user_id, "is_bot": False, "first_name": "Tester"},
    }
    if text is not None:
        message["text"] = text
    return {"update_id": update_id, "message": message}


def post(client, payload, secret: str | None = SECRET):
    headers = {}
    if secret is not None:
        headers["X-Telegram-Bot-Api-Secret-Token"] = secret
    return client.post("/webhook", json=payload, headers=headers)


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_missing_secret_rejected(client):
    response = post(client, make_update(1, "/start"), secret=None)
    assert response.status_code == 401
    assert client.fake.messages == []


def test_wrong_secret_rejected(client):
    response = post(client, make_update(1, "/start"), secret="wrong-secret-value")
    assert response.status_code == 401
    assert client.fake.messages == []


def test_non_ascii_secret_rejected(client):
    response = client.post(
        "/webhook",
        json=make_update(1, "/start"),
        headers={
            "X-Telegram-Bot-Api-Secret-Token": "sécret-with-é".encode("latin-1")
        },
    )
    assert response.status_code == 401
    assert client.fake.messages == []


def test_start_reply(client):
    response = post(client, make_update(1, "/start"))
    assert response.status_code == 200
    assert len(client.fake.messages) == 1
    chat_id, text = client.fake.messages[0]
    assert chat_id == 2
    assert "Welcome" in text


def test_start_with_bot_username(client):
    response = post(client, make_update(2, "/start@MyBot"))
    assert response.status_code == 200
    assert "Welcome" in client.fake.messages[-1][1]


def test_help_reply(client):
    response = post(client, make_update(3, "/help"))
    assert response.status_code == 200
    assert "/help" in client.fake.messages[-1][1]


def test_hi_reply_is_case_insensitive(client):
    response = post(client, make_update(4, "  HI  "))
    assert response.status_code == 200
    assert client.fake.messages[-1][1] == "Hello!"


def test_unknown_text_gets_fallback(client):
    response = post(client, make_update(5, "tell me a joke"))
    assert response.status_code == 200
    assert client.fake.messages[-1][1] == "Sorry, I didn't understand that. Try /help."


def test_unknown_command_gets_fallback(client):
    response = post(client, make_update(6, "/nope"))
    assert response.status_code == 200
    assert client.fake.messages[-1][1] == "Unknown command. Try /help."


def test_duplicate_update_responded_once(client):
    payload = make_update(7, "Hi")
    assert post(client, payload).status_code == 200
    assert post(client, payload).status_code == 200
    assert len(client.fake.messages) == 1


def test_non_text_message_ignored(client):
    response = post(client, make_update(8, None))
    assert response.status_code == 200
    assert client.fake.messages == []


def test_bot_messages_ignored(client):
    payload = make_update(9, "Hi")
    payload["message"]["from"]["is_bot"] = True
    assert post(client, payload).status_code == 200
    assert client.fake.messages == []


def test_disallowed_user_ignored(locked_client):
    response = post(locked_client, make_update(10, "Hi", user_id=1))
    assert response.status_code == 200
    assert locked_client.fake.messages == []


def test_allowed_user_responds(locked_client):
    response = post(locked_client, make_update(11, "Hi", user_id=2))
    assert response.status_code == 200
    assert len(locked_client.fake.messages) == 1


def test_invalid_json_rejected(client):
    response = client.post(
        "/webhook",
        content="{not json",
        headers={**({"X-Telegram-Bot-Api-Secret-Token": SECRET}), "Content-Type": "application/json"},
    )
    assert response.status_code == 400
    assert client.fake.messages == []


def test_malformed_update_rejected(client):
    response = post(client, {"message": make_update(12, "Hi")["message"]})
    assert response.status_code == 400
    assert client.fake.messages == []


def test_oversized_body_rejected(client):
    response = client.post(
        "/webhook",
        content=b"x" * 70_000,
        headers={**({"X-Telegram-Bot-Api-Secret-Token": SECRET}), "Content-Type": "application/json"},
    )
    assert response.status_code == 413


def test_transient_failure_allows_retry(client):
    payload = make_update(13, "Hi")
    client.fake.fail_next = TelegramTransientError("test")
    assert post(client, payload).status_code == 502
    assert client.fake.messages == []
    assert post(client, payload).status_code == 200
    assert len(client.fake.messages) == 1


def test_permanent_failure_is_acknowledged(client):
    payload = make_update(14, "Hi")
    client.fake.fail_next = TelegramPermanentError("test")
    assert post(client, payload).status_code == 200
    client.fake.fail_next = TelegramPermanentError("test")
    assert post(client, payload).status_code == 200
    assert client.fake.messages == []