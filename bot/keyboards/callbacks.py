from aiogram.filters.callback_data import CallbackData


class MainMenuAction(CallbackData, prefix="menu"):
    action: str


class ProductAction(CallbackData, prefix="product"):
    action: str
    product_id: int | None = None
    location: str | None = None


class AdminAction(CallbackData, prefix="admin"):
    action: str
    subject_id: str | None = None
