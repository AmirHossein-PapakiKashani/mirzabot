from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

router = Router(name="admin")


@router.message(Command("admin"))
async def admin(message: Message) -> None:
    # TODO: enforce the existing admin.rule authorization before exposing controls.
    await message.answer("Admin tools are not enabled yet.")
