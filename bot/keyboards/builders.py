from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from .callbacks import MainMenuAction


def main_menu_keyboard() -> ReplyKeyboardMarkup:
    """Temporary English defaults; replace labels with the migrated locale catalog."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Buy VPN"), KeyboardButton(text="My services")],
            [KeyboardButton(text="Wallet"), KeyboardButton(text="Support")],
        ],
        resize_keyboard=True,
    )


def home_inline_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Home", callback_data=MainMenuAction(action="home").pack())]
        ]
    )
