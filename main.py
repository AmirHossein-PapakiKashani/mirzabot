import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

import structlog
from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.base import DefaultKeyBuilder
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.redis import RedisStorage
from fastapi import FastAPI
from sqlalchemy import text

from api.routes import payments_router
from api.routes.telegram import telegram_webhook
from bot.routers import register_routers
from config import get_settings
from db.session import Database
from workers.scheduler import create_scheduler

settings = get_settings()


def configure_logging() -> None:
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, settings.log_level.upper(), logging.INFO)
        ),
        cache_logger_on_first_use=True,
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    logger = structlog.get_logger(__name__)

    if not settings.telegram_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN must be configured before starting the app")
    if settings.environment == "production" and not settings.webhook_secret:
        raise RuntimeError("TELEGRAM_WEBHOOK_SECRET is required in production")

    database = Database(settings)
    bot = Bot(token=settings.telegram_token)
    if settings.redis_dsn:
        storage = RedisStorage.from_url(
            settings.redis_dsn,
            key_builder=DefaultKeyBuilder(prefix=settings.redis_fsm_key_prefix),
            state_ttl=timedelta(seconds=settings.fsm_state_ttl_seconds),
            data_ttl=timedelta(seconds=settings.fsm_state_ttl_seconds),
        )
    else:
        logger.warning("redis_not_configured_using_in_memory_fsm")
        storage = MemoryStorage()

    dispatcher = Dispatcher(storage=storage)
    register_routers(dispatcher)
    dispatcher["session_factory"] = database.session_factory
    dispatcher["database"] = database

    scheduler = create_scheduler(settings)
    app.state.settings = settings
    app.state.database = database
    app.state.bot = bot
    app.state.dispatcher = dispatcher
    app.state.scheduler = scheduler

    try:
        if settings.set_webhook_on_startup:
            if not settings.webhook_secret:
                raise RuntimeError("TELEGRAM_WEBHOOK_SECRET is required to register a webhook")
            await bot.set_webhook(
                url=f"{settings.public_base_url.rstrip('/')}{settings.telegram_webhook_path}",
                secret_token=settings.webhook_secret,
                drop_pending_updates=False,
            )
        if settings.scheduler_enabled:
            scheduler.start()
        logger.info("application_started", environment=settings.environment)
        yield
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=False)
        await dispatcher.storage.close()
        await bot.session.close()
        await database.dispose()
        logger.info("application_stopped")


app = FastAPI(title=settings.app_name, debug=settings.debug, lifespan=lifespan)
app.include_router(payments_router, prefix="/webhooks/payments")
app.add_api_route(
    settings.telegram_webhook_path,
    telegram_webhook,
    methods=["POST"],
    include_in_schema=False,
)


@app.get("/health/live", tags=["health"])
async def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
async def ready() -> dict[str, str]:
    database: Database | None = getattr(app.state, "database", None)
    if database is None:
        return {"status": "starting"}
    async with database.session_factory() as session:
        await session.execute(text("SELECT 1"))
    return {"status": "ready"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app", host=settings.webhook_host, port=settings.webhook_port, reload=settings.debug
    )
