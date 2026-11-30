from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

router = Router(name="wallet")


@router.message(Command("wallet"))
async def wallet(message: Message) -> None:
    # TODO: retrieve balance through the repository; do not infer balance from messages.
    await message.answer("Wallet management is not enabled yet.")
