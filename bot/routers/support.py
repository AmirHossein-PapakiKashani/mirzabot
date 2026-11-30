from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

router = Router(name="support")


@router.message(Command("support"))
async def support(message: Message) -> None:
    # TODO: migrate department/ticket creation and attachments from support_message.
    await message.answer("Support ticketing is not enabled yet.")
