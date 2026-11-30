import hmac

from aiogram import Bot, Dispatcher
from aiogram.types import Update
from fastapi import HTTPException, Request, status


async def telegram_webhook(request: Request) -> dict[str, bool]:
    expected_secret: str = request.app.state.settings.webhook_secret
    received_secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not expected_secret or not hmac.compare_digest(received_secret, expected_secret):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid webhook secret")

    try:
        payload = await request.json()
        update = Update.model_validate(payload, context={"bot": request.app.state.bot})
    except (ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid Telegram update"
        ) from exc

    bot: Bot = request.app.state.bot
    dispatcher: Dispatcher = request.app.state.dispatcher
    await dispatcher.feed_update(bot, update)
    return {"ok": True}
