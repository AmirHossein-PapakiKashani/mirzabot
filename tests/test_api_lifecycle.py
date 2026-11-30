from fastapi.testclient import TestClient
from pydantic import SecretStr

import main


def test_webhooks_are_safe_before_adapters_are_configured(monkeypatch) -> None:
    monkeypatch.setattr(
        main.settings,
        "telegram_bot_token",
        SecretStr("123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijk"),
    )
    monkeypatch.setattr(main.settings, "telegram_webhook_secret", SecretStr("test-secret"))
    monkeypatch.setattr(main.settings, "scheduler_enabled", False)

    with TestClient(main.app) as client:
        payment_response = client.post("/webhooks/payments/zarinpal", json={})
        telegram_response = client.post("/webhooks/telegram", json={})

    assert payment_response.status_code == 503
    assert telegram_response.status_code == 403
