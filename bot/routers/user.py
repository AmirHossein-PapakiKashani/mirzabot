from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.types import Message

from bot.keyboards.builders import main_menu_keyboard

router = Router(name="user")


@router.message(CommandStart())
async def start(message: Message) -> None:
    # TODO: create/load the legacy-compatible user row and parse referral payload.
    await message.answer(
        "Welcome. The Python bot foundation is running.", reply_markup=main_menu_keyboard()
    )


@router.message(F.text)
async def unknown_text(message: Message) -> None:
    await message.answer(
        "Please choose an option from the menu.", reply_markup=main_menu_keyboard()
    )
