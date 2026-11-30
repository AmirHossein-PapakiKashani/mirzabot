from __future__ import annotations

import time
from types import SimpleNamespace

import httpx
import pytest
import respx
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Message
from fastapi import FastAPI
from sqlalchemy import select

from api.routes.payments import router as payments_router
from api.routes.telegram import telegram_webhook
from bot.routers.purchase import (
    begin_purchase,
    confirm_purchase,
    preview_purchase,
    select_purchase_panel,
)
from bot.routers.user import start
from db.models.tables import Channel, Panel, Product
from tests.test_purchase_sqlite import (
    PANEL_URL,
    mock_account,
    mock_token,
    seed_purchase,
)

USER = {"id": 42, "is_bot": False, "first_name": "Ava", "username": "ava"}


def update_message(update_id: int, text: str) -> dict:
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id + 100,
            "date": int(time.time()),
            "chat": {"id": 42, "type": "private"},
            "from": USER,
            "text": text,
        },
    }


def callback_update(update_id: int, data: str) -> dict:
    return {
        "update_id": update_id,
        "callback_query": {
            "id": f"callback-{update_id}",
            "from": USER,
            "chat_instance": "chat-instance-test",
            "message": {
                "message_id": 900,
                "date": int(time.time()),
                "chat": {"id": 42, "type": "private"},
                "text": "previous bot content",
            },
            "data": data,
        },
    }


@pytest.mark.asyncio
@respx.mock
async def test_telegram_and_payment_asgi_transcript(sqlite_database, monkeypatch, capsys):
    """Exercise real webhook parsing, router callbacks, SQL, and fake Telegram/panel transports."""
    await seed_purchase(sqlite_database)
    async with sqlite_database() as session, session.begin():
        session.add(
            Channel(remark="Announcements", linkjoin="https://t.me/example", link="-100123456")
        )
    async with sqlite_database() as session:
        panel = await session.scalar(select(Panel).where(Panel.name_panel == "eu"))
        product = await session.scalar(select(Product).where(Product.code_product == "basic"))
        panel_id, product_id = panel.id, product.id

    respx.post(f"{PANEL_URL}/api/admin/token").mock(side_effect=mock_token)
    respx.post(f"{PANEL_URL}/api/user").mock(side_effect=mock_account)

    bot = Bot(token="123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijk")
    outbound: list[tuple[str, dict]] = []

    def telegram_message(chat_id: int, text: str | None = None) -> Message:
        return Message.model_validate(
            {
                "message_id": 9000 + len(outbound),
                "date": int(time.time()),
                "chat": {"id": chat_id, "type": "private"},
                "text": text,
            },
            context={"bot": bot},
        )

    def last_chat_message():
        return next(
            item for item in reversed(outbound) if item[0] in {"sendMessage", "editMessageText"}
        )

    async def fake_telegram_api(_bot, method, timeout=None):
        del timeout
        api_name = method.__api_method__
        payload = {}
        for key in ("chat_id", "message_id", "text", "callback_query_id", "data", "user_id"):
            value = getattr(method, key, None)
            if value is not None:
                payload[key] = value
        markup = getattr(method, "reply_markup", None)
        if markup is not None:
            payload["reply_markup"] = markup.model_dump(mode="json")
        outbound.append((api_name, payload))
        if api_name in {"sendMessage", "editMessageText", "editMessageReplyMarkup"}:
            return telegram_message(int(payload.get("chat_id", 42)), payload.get("text"))
        if api_name == "getChatMember":
            return SimpleNamespace(status="member")
        return True

    monkeypatch.setattr(bot.session, "make_request", fake_telegram_api)

    dispatcher = Dispatcher(storage=MemoryStorage())
    purchase_test_router = Router(name="test-purchase")
    purchase_test_router.message.register(begin_purchase, Command("buy"))
    purchase_test_router.callback_query.register(select_purchase_panel, F.data.startswith("vpn:p:"))
    purchase_test_router.callback_query.register(preview_purchase, F.data.startswith("vpn:b:"))
    purchase_test_router.callback_query.register(confirm_purchase, F.data == "vpn:confirm")
    user_test_router = Router(name="test-user")
    user_test_router.message.register(start, CommandStart())
    dispatcher.include_routers(purchase_test_router, user_test_router)
    dispatcher["session_factory"] = sqlite_database
    app = FastAPI()
    app.state.settings = SimpleNamespace(webhook_secret="arena-test-secret")
    app.state.bot = bot
    app.state.dispatcher = dispatcher
    app.add_api_route("/webhooks/telegram", telegram_webhook, methods=["POST"])
    app.include_router(payments_router, prefix="/webhooks/payments")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = {"X-Telegram-Bot-Api-Secret-Token": "arena-test-secret"}

        response = await client.post(
            "/webhooks/telegram", json=update_message(1, "/start"), headers=headers
        )
        assert response.status_code == 200
        print("USER: /start")
        print("BOT:", last_chat_message()[1]["text"])

        response = await client.post(
            "/webhooks/telegram", json=update_message(2, "/buy"), headers=headers
        )
        assert response.status_code == 200
        panel_keyboard = last_chat_message()[1]["reply_markup"]
        assert panel_keyboard["inline_keyboard"][0][0]["callback_data"] == f"vpn:p:{panel_id}"
        print("USER: /buy")
        print("BOT:", last_chat_message()[1]["text"])
        print("BUTTONS:", panel_keyboard["inline_keyboard"])

        response = await client.post(
            "/webhooks/telegram", json=callback_update(3, f"vpn:p:{panel_id}"), headers=headers
        )
        assert response.status_code == 200
        plan_keyboard = last_chat_message()[1]["reply_markup"]
        assert (
            plan_keyboard["inline_keyboard"][0][0]["callback_data"]
            == f"vpn:b:{panel_id}:{product_id}"
        )
        print("USER taps:", f"vpn:p:{panel_id}")
        print("BOT:", last_chat_message()[1]["text"])
        print("BUTTONS:", plan_keyboard["inline_keyboard"])

        response = await client.post(
            "/webhooks/telegram",
            json=callback_update(4, f"vpn:b:{panel_id}:{product_id}"),
            headers=headers,
        )
        assert response.status_code == 200
        preview_payload = last_chat_message()[1]
        preview = preview_payload["text"]
        assert "📇 پیش فاکتور شما" in preview
        assert "<code>42_" in preview
        preview_keyboard = preview_payload["reply_markup"]
        assert [row[0]["callback_data"] for row in preview_keyboard["inline_keyboard"]] == [
            "vpn:confirm",
            "vpn:discount",
            "vpn:back",
        ]
        assert "💶 قیمت اصلی : <del>250 تومان</del>" in preview
        print("USER taps:", f"vpn:b:{panel_id}:{product_id}")
        print("BOT:", preview)
        print("BUTTONS:", preview_keyboard["inline_keyboard"])

        response = await client.post(
            "/webhooks/telegram", json=callback_update(5, "vpn:confirm"), headers=headers
        )
        assert response.status_code == 200
        success_text = last_chat_message()[1]["text"]
        assert "✅ سرویس با موفقیت ایجاد شد" in success_text
        assert "https://sub.test/42" in success_text
        print("USER taps: vpn:confirm")
        print("BOT:", success_text)

        # A photo receipt reaches the Telegram webhook parser; photo-based gateway receipts
        # remain outside this VPN-plan slice and must not create a wallet/order mutation.
        photo_update = {
            "update_id": 6,
            "message": {
                "message_id": 106,
                "date": int(time.time()),
                "chat": {"id": 42, "type": "private"},
                "from": USER,
                "photo": [
                    {
                        "file_id": "test-photo",
                        "file_unique_id": "test-photo-uniq",
                        "width": 100,
                        "height": 100,
                    }
                ],
            },
        }
        response = await client.post("/webhooks/telegram", json=photo_update, headers=headers)
        assert response.status_code == 200
        payment_response = await client.post(
            "/webhooks/payments/test-gateway", json={"status": "paid"}
        )
        assert payment_response.status_code == 503

    async with sqlite_database() as session:
        balance = await session.scalar(
            select(__import__("db.models.tables", fromlist=["User"]).User.Balance).where(
                __import__("db.models.tables", fromlist=["User"]).User.id == "42"
            )
        )
    assert balance == 750
    assert any(name == "getChatMember" for name, _ in outbound)
    await bot.session.close()

    transcript = capsys.readouterr().out
    assert "USER: /buy" in transcript
    assert "BUTTONS:" in transcript
    with capsys.disabled():
        print(transcript, end="")
