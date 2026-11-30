from aiogram import Dispatcher

from .admin import router as admin_router
from .purchase import router as purchase_router
from .support import router as support_router
from .user import router as user_router
from .wallet import router as wallet_router


def register_routers(dispatcher: Dispatcher) -> None:
    # Specific feature routers are registered before the general user fallback.
    dispatcher.include_routers(
        admin_router,
        purchase_router,
        wallet_router,
        support_router,
        user_router,
    )
