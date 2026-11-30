# VPN plan purchase & renewal — complete source snapshot

Complete code snapshot for the purchase/renewal implementation and the sandbox test suite. Individual files in the repository are authoritative.

## `bot/routers/purchase.py`

```python
"""Thin Telegram adapters for wallet-funded VPN purchase and renewal."""

from __future__ import annotations

import json
import secrets
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db.models.tables import Admin, Affiliate, Channel, Config, Invoice, Panel, Product, User
from integrations.panels.marzban import MarzbanPanelClient
from services.billing import BillingService
from services.provisioning import FailedProvision, ProvisioningService, PurchaseError

router = Router(name="purchase")


class PurchaseStates(StatesGroup):
    discount_code = State()


# These strings and row ordering mirror lang/fa.php and keyboard.php.
NO_PANEL = "⭕️ موقعیتی یافت نشد برای رفع مشکل با پشتیبانی در ارتباط باشید"
NO_PRODUCTS = "⭕️ محصولی یافت نشد برای رفع مشکل با پشتیبانی در ارتباط باشید"
PRE_INVOICE = (
    "\n📇 پیش فاکتور شما:\n"
    "👤 نام کاربری: <code>%s</code>\n🔐 نام سرویس: %s\n"
    "📆 مدت اعتبار: %s روز\n💶 قیمت اصلی : <del>%s تومان</del>\n"
    "💶 قیمت با تخفیف: %s  تومان\n👥 حجم اکانت: %s گیگ\n"
    "💵 موجودی کیف پول شما : %s\n                  \n        💰 سفارش شما آماده پرداخت است.  "
)
PRE_RENEW = (
    "📜 فاکتور تمدید شما برای نام کاربری %s ایجاد شد.\n        \n"
    "🛍 نام محصول :%s\n💸 مبلغ تمدید : %s تومان\n"
    "⏱ مدت زمان تمدید :%s روز\n🔋 حجم تمدید :%s گیگ\n"
    "✍️ توضیحات : %s\n💸 موجودی کیف پول : %s\n"
    "✅ برای تایید و تمدید سرویس روی دکمه زیر کلیک کنید"
)
PURCHASE_ERROR = "❌ خرید با خطا مواجه گردید مراحل را مجدد انجام  دهید."
RENEW_ERROR = "❌ تمدید با خطا مواجه گردید مراحل تمدید را مجددا انجام دهید."
INSUFFICIENT = "❌ موجودی شما برای این کار کافی نیست. ابتدا حساب خود را شارژ کنید."
PANEL_FAILURE = "❌ خطایی در ساخت اشتراک رخ داده است برای رفع مشکل با پشتیبانی در ارتباط باشد."


def _panel_provider(panel: Panel):
    @asynccontextmanager
    async def open_client():
        if (panel.type or "").lower() != "marzban":
            raise PurchaseError("unsupported panel type")
        client = MarzbanPanelClient(
            str(panel.url_panel), str(panel.username_panel), str(panel.password_panel)
        )
        try:
            yield client
        finally:
            await client.close()

    return open_client()


def _fmt(value: object) -> str:
    try:
        return f"{int(Decimal(str(value or 0))):,}"
    except (ValueError, ArithmeticError):
        return str(value or "0")


async def _config(session: AsyncSession, scope: str, name: str, default: str = "0") -> str:
    row = await session.get(Config, {"scope": scope, "name": name})
    return str(row.value if row and row.value is not None else default)


async def _member_check(bot: Bot, session: AsyncSession, user_id: str) -> bool:
    """Match PHP channel(): member/creator/administrator are accepted; admins bypass elsewhere."""
    admin = await session.scalar(select(Admin.id_admin).where(Admin.id_admin == user_id))
    if admin is not None:
        return True
    user = await session.scalar(select(User).where(User.id == user_id))
    if user is None or user.joinchannel == "active":
        return True
    channels = (await session.scalars(select(Channel))).all()
    for channel in channels:
        chat_id = str(channel.link or "").strip()
        if not chat_id:
            continue
        try:
            member = await bot.get_chat_member(
                chat_id=int(chat_id) if chat_id.lstrip("-").isdigit() else chat_id,
                user_id=int(user_id),
            )
        except Exception:
            # PHP treats unsuccessful Telegram API responses as non-blocking.
            continue
        if member.status not in {"member", "creator", "administrator"}:
            return False
    return True


@router.message(Command("buy"))
async def begin_purchase(
    message: Message, session_factory: async_sessionmaker[AsyncSession], state: FSMContext
) -> None:
    async with session_factory() as session:
        user = await session.scalar(select(User).where(User.id == str(message.from_user.id)))
        if user is None:
            await message.answer(PURCHASE_ERROR)
            return
        panels = (
            await session.scalars(
                select(Panel)
                .where(Panel.status == "active", Panel.agent.in_([user.agent, "all"]))
                .order_by(Panel.display_order, Panel.id)
            )
        ).all()
        buttons = []
        for panel in panels:
            try:
                hidden_users = json.loads(panel.hide_user or "[]")
            except (ValueError, TypeError):
                hidden_users = []
            if str(message.from_user.id) in {str(value) for value in hidden_users}:
                continue
            buttons.append(
                [
                    InlineKeyboardButton(
                        text=str(panel.name_panel), callback_data=f"vpn:p:{panel.id}"
                    )
                ]
            )
    if not buttons:
        await message.answer(NO_PANEL)
        return
    await state.clear()
    await message.answer(
        "🛍️ لطفاً موقعیت سرویس مورد نظر را انتخاب نمایید",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@router.callback_query(F.data.startswith("vpn:p:"))
async def select_purchase_panel(
    query: CallbackQuery, session_factory: async_sessionmaker[AsyncSession], state: FSMContext
) -> None:
    panel_id = int(query.data.rsplit(":", 1)[1])
    async with session_factory() as session:
        user = await session.scalar(select(User).where(User.id == str(query.from_user.id)))
        panel = await session.get(Panel, panel_id)
        if user is None or panel is None or panel.status != "active":
            await query.answer(PURCHASE_ERROR, show_alert=True)
            return
        if str(panel.limit_panel or "").isdigit() and int(panel.limit_panel) > 0:
            capacity_used = int(
                await session.scalar(
                    select(func.count())
                    .select_from(Invoice)
                    .where(
                        Invoice.Service_location == panel.name_panel,
                        Invoice.Status.in_(
                            ["active", "end_of_time", "end_of_volume", "sendedwarn", "send_on_hold"]
                        ),
                    )
                )
                or 0
            )
            if capacity_used >= int(panel.limit_panel):
                await query.answer(
                    "❌  متاسفانه ظرفیت ساخت اکانت به پایان رسیده است  "
                    "ساعاتی دیگر مجددا امتحان کنید.",
                    show_alert=True,
                )
                return
        products = (
            await session.scalars(
                select(Product)
                .where(
                    Product.agent == user.agent,
                    Product.Location.in_([panel.name_panel, "/all"]),
                )
                .order_by(Product.display_order, Product.id)
            )
        ).all()
        paid = int(
            await session.scalar(
                select(func.count())
                .select_from(Invoice)
                .where(Invoice.id_user == str(user.id), Invoice.Status != "Unpaid")
            )
            or 0
        )
        rows = []
        show_price = await _config(session, "shop", "statusshowprice") == "onshowprice"
        for product in products:
            try:
                hidden = json.loads(product.hide_panel or "[]")
            except (ValueError, TypeError):
                hidden = []
            if panel.name_panel in hidden or (product.one_buy_status == "1" and paid):
                continue
            label = str(product.name_product)
            if show_price:
                visible_price = BillingService.quote(
                    Decimal(str(product.price_product or 0)),
                    user_discount=Decimal(str(user.pricediscount or 0)),
                ).amount
                label = f"{label} - {_fmt(visible_price)} تومان"
            if product.status_product == "disable":
                label += " | ❌ این محصول در حال حاضر ناموجود است."
                callback_data = "productsoldout"
            else:
                callback_data = f"vpn:b:{panel.id}:{product.id}"
            rows.append([InlineKeyboardButton(text=label, callback_data=callback_data)])
        await state.update_data(panel_name=panel.name_panel, panel_id=panel.id)
    rows.append([InlineKeyboardButton(text="▶️ بازگشت به منوی قبل", callback_data="vpn:back")])
    if len(rows) == 1:
        await query.message.edit_text(
            NO_PRODUCTS, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
        )
    else:
        await query.message.edit_text(
            "🛍️ لطفاً سرویسی که می‌خواهید خریداری کنید را انتخاب کنید!",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        )
    await query.answer()


@router.callback_query(F.data.startswith("vpn:b:"))
async def preview_purchase(
    query: CallbackQuery, session_factory: async_sessionmaker[AsyncSession], state: FSMContext
) -> None:
    _, _, panel_id, product_id = query.data.split(":")
    async with session_factory() as session:
        user = await session.scalar(select(User).where(User.id == str(query.from_user.id)))
        product = await session.get(Product, int(product_id))
        panel = await session.get(Panel, int(panel_id))
        if user is None or product is None or panel is None:
            await query.answer(PURCHASE_ERROR, show_alert=True)
            return
        price = BillingService.quote(
            Decimal(str(product.price_product or 0)),
            user_discount=Decimal(str(user.pricediscount or 0)),
        ).amount
        username = f"{user.id}_{secrets.token_hex(4)}"
        idempotency_key = secrets.token_urlsafe(24)
        await state.update_data(
            action="purchase",
            panel_name=panel.name_panel,
            product_code=product.code_product,
            product_name=product.name_product,
            service_time=str(product.Service_time or "0"),
            volume=str(product.Volume_constraint or "0"),
            username=username,
            idempotency_key=idempotency_key,
            discount_code=None,
        )
        await state.set_state(None)
        service_time = str(product.Service_time or "0")
        volume = str(product.Volume_constraint or "0")
        text = PRE_INVOICE % (
            username,
            product.name_product,
            service_time,
            _fmt(product.price_product),
            _fmt(price),
            volume,
            _fmt(user.Balance),
        )
        if Decimal(volume) == 0:
            text = text.replace(" گیگ", "")
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💰 پرداخت و دریافت سرویس", callback_data="vpn:confirm")],
            [InlineKeyboardButton(text="🎁 ثبت کد تخفیف", callback_data="vpn:discount")],
            [InlineKeyboardButton(text="🏠 بازگشت به منوی اصلی", callback_data="vpn:back")],
        ]
    )
    await query.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
    await query.answer()


@router.callback_query(F.data == "vpn:confirm")
async def confirm_purchase(
    query: CallbackQuery, session_factory: async_sessionmaker[AsyncSession], state: FSMContext
) -> None:
    data = await state.get_data()
    if data.get("action") != "purchase":
        await query.answer("❌ لطفا مراحل خرید را مجددا انجام دهید", show_alert=True)
        return
    await query.answer("♻️ در حال ساختن سرویس شما...")
    await query.message.edit_reply_markup(reply_markup=None)
    async with session_factory() as session:
        service = ProvisioningService(session, lambda panel: _panel_provider(panel))
        try:
            affiliate = await session.scalar(select(Affiliate).limit(1))
            score_enabled = await _config(session, "setting", "scorestatus") == "1"
            is_admin = (
                await session.scalar(
                    select(Admin.id_admin).where(Admin.id_admin == str(query.from_user.id))
                )
                is not None
            )
            await session.commit()
            result = await service.purchase(
                user_id=query.from_user.id,
                panel_name=data["panel_name"],
                product_code=str(data["product_code"]),
                username=data["username"],
                idempotency_key=data["idempotency_key"],
                required_channel_check=lambda uid: _member_check(query.bot, session, uid),
                referral_percent=(
                    Decimal(await _config(session, "setting", "affiliatespercentage"))
                    if affiliate and affiliate.status_commission == "oncommission"
                    else Decimal(0)
                ),
                first_purchase_commission_only=bool(
                    affiliate and affiliate.porsant_one_buy == "on_buy_porsant"
                ),
                score_enabled=score_enabled and not is_admin,
                discount_code=data.get("discount_code"),
            )
        except (PurchaseError, ValueError) as exc:
            text = INSUFFICIENT if "balance" in str(exc) else PURCHASE_ERROR
            await query.message.answer(text)
            return
    if isinstance(result, FailedProvision):
        await query.message.answer(PANEL_FAILURE)
        return
    days = data.get("service_time", "0") or "0"
    volume = data.get("volume", "0") or "0"
    days = "نامحدود" if Decimal(days) == 0 else days
    volume = "نامحدود" if Decimal(volume) == 0 else volume
    text = (
        "✅ سرویس با موفقیت ایجاد شد\n\n"
        "👤 نام کاربری سرویس : {username}\n🌿 نام سرویس:  {name_service}\n"
        "‏🇺🇳 لوکیشن: {location}\n⏳ مدت زمان: {day}  روز\n"
        "🗜 حجم سرویس:  {volume} گیگابایت\n\nلینک اتصال:\n"
        "{config}\n\n🧑‍🦯 شما میتوانید شیوه اتصال را  با فشردن دکمه زیر و"
        " انتخاب سیستم عامل خود را دریافت کنید"
    ).format(
        username=f"<code>{result.username}</code>",
        name_service=data.get("product_name", ""),
        location=data.get("panel_name", ""),
        day=days,
        volume=volume,
        config=f"<code>{result.subscription_url or ''}</code>",
    )
    await query.message.answer(
        text,
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="📚 مشاهده آموزش استفاده ", callback_data="helpbtn")]
            ]
        ),
    )
    await state.clear()


@router.callback_query(F.data == "vpn:discount")
async def request_discount_code(query: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(PurchaseStates.discount_code)
    await query.message.answer("🧑‍💻 کد تخفیف خود را ارسال کنید")
    await query.answer()


@router.message(PurchaseStates.discount_code, F.text)
async def apply_discount_code(
    message: Message, session_factory: async_sessionmaker[AsyncSession], state: FSMContext
) -> None:
    from db.repositories.purchases import PurchaseRepository

    code = (message.text or "").strip()
    data = await state.get_data()
    async with session_factory() as session:
        user = await session.scalar(select(User).where(User.id == str(message.from_user.id)))
        if user is None:
            await message.answer("❌ امکان خرید با این کد کد تخفیف وجود ندارد")
            return
        if data.get("action") == "purchase":
            panel = await session.scalar(
                select(Panel).where(Panel.name_panel == data.get("panel_name"))
            )
            product_code = str(data.get("product_code"))
            kind = "buy"
        elif data.get("action") == "renew":
            invoice = await session.scalar(
                select(Invoice).where(
                    Invoice.id_invoice == data.get("invoice_id"), Invoice.id_user == str(user.id)
                )
            )
            panel = (
                await session.scalar(
                    select(Panel).where(Panel.name_panel == invoice.Service_location)
                )
                if invoice
                else None
            )
            product_code = str(data.get("product_code"))
            kind = "extend"
        else:
            panel = None
            product_code = ""
            kind = "buy"
        repo = PurchaseRepository(session)
        discount = (
            await repo.discount(
                code, product_code, str(panel.code_panel or "") if panel else "", user.agent, kind
            )
            if panel
            else None
        )
        uses = await repo.discount_use_count(code, str(user.id)) if discount else 0
        previous = (
            await repo.prior_paid_count(str(user.id), "سرویس تست")
            if discount and kind == "buy"
            else 0
        )
        invalid = (
            (
                discount is None
                or (
                    int(discount.time or 0)
                    and int(datetime.now(UTC).timestamp()) >= int(discount.time)
                )
                or int(discount.usedDiscount) >= int(discount.limitDiscount)
                or uses >= int(discount.useuser or 0)
                or (kind == "buy" and discount.usefirst == "1" and previous > 0)
            )
            if discount is not None
            else True
        )
        if invalid:
            await message.answer("❌ امکان خرید با این کد کد تخفیف وجود ندارد")
            return
        product = await session.scalar(
            select(Product).where(
                Product.code_product == product_code,
                Product.agent == user.agent,
                Product.Location.in_([panel.name_panel, "/all"]),
            )
        )
        if product is None:
            await message.answer("❌ امکان خرید با این کد کد تخفیف وجود ندارد")
            return
        data["discount_code"] = code
        await state.update_data(discount_code=code)
        await state.set_state(None)
        amount = BillingService.quote(
            Decimal(str(product.price_product or 0)),
            discount_percent=Decimal(str(discount.price)),
            user_discount=Decimal(str(user.pricediscount or 0)),
        ).amount
        if kind == "buy":
            text = PRE_INVOICE % (
                data["username"],
                product.name_product,
                product.Service_time or "0",
                _fmt(product.price_product),
                _fmt(amount),
                product.Volume_constraint or "0",
                _fmt(user.Balance),
            )
            buttons = [
                [
                    InlineKeyboardButton(
                        text="💰 پرداخت و دریافت سرویس", callback_data="vpn:confirm"
                    )
                ],
                [InlineKeyboardButton(text="🏠 بازگشت به منوی اصلی", callback_data="vpn:back")],
            ]
        else:
            text = PRE_RENEW % (
                data.get("username", ""),
                product.name_product,
                _fmt(amount),
                product.Service_time or "0",
                product.Volume_constraint or "0",
                product.note or "",
                _fmt(user.Balance),
            )
            buttons = [[InlineKeyboardButton(text="تایید تمدید", callback_data="vpn:renew")]]
    await message.answer(
        text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode="HTML"
    )


@router.message(Command("renew"))
async def begin_renewal(
    message: Message, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        services = (
            await session.scalars(
                select(Invoice)
                .where(
                    Invoice.id_user == str(message.from_user.id),
                    Invoice.Status.in_(
                        ["active", "end_of_time", "end_of_volume", "sendedwarn", "send_on_hold"]
                    ),
                )
                .order_by(Invoice.time_sell.desc())
            )
        ).all()
    rows = [
        [InlineKeyboardButton(text=str(item.username), callback_data=f"vpn:r:{item.id_invoice}")]
        for item in services
    ]
    if not rows:
        await message.answer("⛔️شما هیچ سرویس فعالی ندارید")
        return
    await message.answer(
        " 🛍 محصول خود را برای تمدید انتخاب نمایید",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data.startswith("vpn:r:"))
async def select_renewal(
    query: CallbackQuery, session_factory: async_sessionmaker[AsyncSession], state: FSMContext
) -> None:
    invoice_id = query.data.split(":", 2)[2]
    async with session_factory() as session:
        invoice = await session.scalar(
            select(Invoice).where(
                Invoice.id_invoice == invoice_id, Invoice.id_user == str(query.from_user.id)
            )
        )
        if invoice is None:
            await query.answer(RENEW_ERROR, show_alert=True)
            return
        user = await session.scalar(select(User).where(User.id == str(query.from_user.id)))
        panel = await session.scalar(
            select(Panel).where(Panel.name_panel == invoice.Service_location)
        )
        products = (
            await session.scalars(
                select(Product)
                .where(
                    Product.agent == user.agent,
                    Product.Location.in_([invoice.Service_location, "/all"]),
                    Product.one_buy_status == "0",
                    Product.status_product != "disable",
                )
                .order_by(Product.display_order, Product.id)
            )
        ).all()
        await state.update_data(action="renew-select", invoice_id=invoice_id)
        rows = [
            [InlineKeyboardButton(text=str(p.name_product), callback_data=f"vpn:rp:{p.id}")]
            for p in products
        ]
    if panel is None or panel.status_extend == "off_extend":
        await query.answer("❌ امکان تمدید در این پنل وجود ندارد", show_alert=True)
        return
    await query.message.edit_text(
        " 🛍 محصول خود را برای تمدید انتخاب نمایید",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await query.answer()


@router.callback_query(F.data.startswith("vpn:rp:"))
async def preview_renewal(
    query: CallbackQuery, session_factory: async_sessionmaker[AsyncSession], state: FSMContext
) -> None:
    data = await state.get_data()
    async with session_factory() as session:
        user = await session.scalar(select(User).where(User.id == str(query.from_user.id)))
        invoice = await session.scalar(
            select(Invoice).where(
                Invoice.id_invoice == data.get("invoice_id"),
                Invoice.id_user == str(query.from_user.id),
            )
        )
        product = await session.get(Product, int(query.data.rsplit(":", 1)[1]))
        if user is None or invoice is None or product is None:
            await query.answer(RENEW_ERROR, show_alert=True)
            return
        amount = BillingService.quote(
            Decimal(str(product.price_product or 0)),
            user_discount=Decimal(str(user.pricediscount or 0)),
        ).amount
        key = secrets.token_urlsafe(24)
        await state.update_data(
            action="renew",
            product_code=product.code_product,
            product_name=product.name_product,
            username=invoice.username,
            idempotency_key=key,
            discount_code=None,
        )
        await state.set_state(None)
        text = PRE_RENEW % (
            invoice.username,
            product.name_product,
            _fmt(amount),
            product.Service_time or "0",
            product.Volume_constraint or "0",
            product.note or "",
            _fmt(user.Balance),
        )
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="تایید تمدید", callback_data="vpn:renew"),
                InlineKeyboardButton(text="🎁 ثبت کد تخفیف", callback_data="vpn:discount"),
            ],
            [InlineKeyboardButton(text="🏠 بازگشت به منوی اصلی", callback_data="vpn:back")],
        ]
    )
    await query.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
    await query.answer()


@router.callback_query(F.data == "vpn:renew")
async def confirm_renewal(
    query: CallbackQuery, session_factory: async_sessionmaker[AsyncSession], state: FSMContext
) -> None:
    data = await state.get_data()
    if data.get("action") != "renew":
        await query.answer(RENEW_ERROR, show_alert=True)
        return
    await query.message.edit_reply_markup(reply_markup=None)
    async with session_factory() as session:
        service = ProvisioningService(session, lambda panel: _panel_provider(panel))
        cashback_raw = await _config(session, "shop", "chashbackextend")
        agent = await session.scalar(select(User.agent).where(User.id == str(query.from_user.id)))
        if agent != "f":
            try:
                cashback_raw = json.loads(
                    await _config(session, "shop", "chashbackextend_agent", "{}")
                ).get(agent, "0")
            except (ValueError, TypeError):
                cashback_raw = "0"
        score_enabled = await _config(session, "setting", "scorestatus") == "1"
        is_admin = (
            await session.scalar(
                select(Admin.id_admin).where(Admin.id_admin == str(query.from_user.id))
            )
            is not None
        )
        await session.commit()
        try:
            result = await service.renew(
                user_id=query.from_user.id,
                invoice_id=data["invoice_id"],
                product_code=str(data["product_code"]),
                idempotency_key=data["idempotency_key"],
                cashback_percent=Decimal(str(cashback_raw)),
                score_enabled=score_enabled and not is_admin,
                discount_code=data.get("discount_code"),
                required_channel_check=lambda uid: _member_check(query.bot, session, uid),
            )
        except (PurchaseError, ValueError) as exc:
            await query.message.answer(INSUFFICIENT if "balance" in str(exc) else RENEW_ERROR)
            return
    if isinstance(result, FailedProvision):
        await query.message.answer("❌خطایی در تمدید سرویس رخ داده با پشتیبانی در ارتباط باشید")
        return
    text = (
        "✅ تمدید برای سرویس شما با موفقیت صورت گرفت\n \n"
        f"▫️نام سرویس : {data.get('username', '')}\n"
        f"▫️نام محصول : {data.get('product_name', '')}\n"
        f"▫️مبلغ تمدید {_fmt(result.charged)} تومان\n"
    )
    await query.message.answer(
        text,
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="🏠 بازگشت به لیست سرویس ها", callback_data="backorder"
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="🏠 بازگشت به مشخصات سرویس",
                        callback_data=f"product_{data['invoice_id']}",
                    )
                ],
            ]
        ),
    )
    await state.clear()


@router.callback_query(F.data == "vpn:back")
async def purchase_back(query: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await query.answer()
```

## `services/billing.py`

```python
"""Wallet billing primitives shared by plan purchase and renewal."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal


@dataclass(frozen=True, slots=True)
class PriceQuote:
    amount: Decimal
    currency: str = "TOMAN"
    discount: Decimal = Decimal("0")


def apply_percentage_discount(amount: Decimal | int | str, percentage: Decimal) -> Decimal:
    base = Decimal(str(amount))
    if base < 0 or not Decimal("0") <= percentage <= Decimal("100"):
        raise ValueError("Invalid amount or discount percentage")
    return max(
        Decimal("0"),
        (base * (100 - percentage) / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP),
    )


class InsufficientFunds(ValueError):
    """The wallet cannot pay for the requested plan."""


class BillingService:
    @staticmethod
    def quote(
        amount: Decimal | int | str,
        *,
        discount_percent: Decimal = Decimal(0),
        user_discount: Decimal = Decimal(0),
    ) -> PriceQuote:
        original = Decimal(str(amount))
        after_code = apply_percentage_discount(original, discount_percent)
        payable = apply_percentage_discount(after_code, user_discount)
        return PriceQuote(amount=payable, discount=original - payable)

    @staticmethod
    def deduct(user: object, amount: Decimal) -> None:
        balance = Decimal(str(getattr(user, "Balance", "0")))
        agent = getattr(user, "agent", "f")
        credit = Decimal(str(getattr(user, "maxbuyagent", "0") or "0"))
        floor = -credit if agent == "n2" and credit != 0 else Decimal(0)
        unbounded_agent_credit = agent == "n2" and credit == 0
        if amount > 0 and not unbounded_agent_credit and balance - amount < floor:
            raise InsufficientFunds("wallet balance is insufficient")
        if amount > 0:
            if amount != amount.to_integral_value():
                raise ValueError("Legacy wallet stores whole tomans only")
            user.Balance = int(balance - amount)
```

## `services/provisioning.py`

```python
"""Transactional orchestration for wallet-funded VPN plan purchase and renewal."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from functools import wraps
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from db.models.tables import Invoice, ServiceOther
from db.repositories.purchases import PurchaseRepository, php_utc_now
from integrations.panels.base import PanelError
from integrations.panels.marzban import MarzbanPanelClient

from .billing import BillingService


@dataclass(slots=True)
class _UserLock:
    lock: asyncio.Lock
    references: int = 0


_USER_LOCKS: dict[tuple[int, str], _UserLock] = {}


def _serialize_user_operation(method):
    @wraps(method)
    async def serialized(self, *args, **kwargs):
        user_id = str(kwargs.get("user_id", "unknown"))
        lock_key = (id(asyncio.get_running_loop()), user_id)
        entry = _USER_LOCKS.get(lock_key)
        if entry is None:
            entry = _USER_LOCKS[lock_key] = _UserLock(asyncio.Lock())
        entry.references += 1
        try:
            async with entry.lock:
                return await method(self, *args, **kwargs)
        finally:
            entry.references -= 1
            if entry.references == 0 and _USER_LOCKS.get(lock_key) is entry:
                del _USER_LOCKS[lock_key]

    return serialized


class PanelProvider(Protocol):
    def __call__(self, panel: Any) -> AbstractAsyncContextManager[MarzbanPanelClient]: ...


class PurchaseError(RuntimeError):
    """A validation, panel, or replay error from the purchase flow."""


@dataclass(frozen=True, slots=True)
class ProvisionedService:
    username: str
    subscription_url: str | None
    panel_type: str
    invoice_id: str
    charged: Decimal
    replayed: bool = False


@dataclass(frozen=True, slots=True)
class FailedProvision:
    username: str
    invoice_id: str
    refunded: Decimal
    message: str
    uncertain_remote_result: bool = False


class ProvisioningService:
    """Use existing SQL tables only; remote mutations run while account rows are locked.

    ``panel_provider`` must return a context manager that owns/reuses the configured client.
    Explicit stable idempotency keys are required; routers should persist them in FSM state.
    """

    def __init__(
        self,
        session: AsyncSession,
        panel_provider: PanelProvider,
        *,
        repository: Any | None = None,
    ) -> None:
        self.session = session
        self.repo = repository or PurchaseRepository(session)
        self.panel_provider = panel_provider

    @staticmethod
    def _stable_id(prefix: str, user_id: str, key: str) -> str:
        return hashlib.sha256(f"{prefix}:{user_id}:{key}".encode()).hexdigest()[:24]

    @_serialize_user_operation
    async def purchase(
        self,
        *,
        user_id: int | str,
        panel_name: str,
        product_code: str,
        username: str,
        idempotency_key: str,
        discount_code: str | None = None,
        test_service_name: str = "سرویس تست",
        referral_percent: Decimal = Decimal(0),
        first_purchase_commission_only: bool = False,
        score_enabled: bool = False,
        required_channel_check: Callable[[str], Awaitable[bool]] | None = None,
    ) -> ProvisionedService | FailedProvision:
        if not idempotency_key:
            raise ValueError("A stable idempotency key is required")
        user_id = str(user_id)
        async with self.session.begin():
            panel = await self.repo.panel(panel_name, lock=True)
            if panel is None or panel.status != "active":
                raise PurchaseError("panel is unavailable")
            user = await self.repo.lock_user(user_id)
            if user is None:
                raise PurchaseError("user not found")
            if required_channel_check is not None and not await required_channel_check(user_id):
                raise PurchaseError("required channel membership is missing")
            invoice_id = self._stable_id("buy", user_id, idempotency_key)
            existing = await self.repo.lock_invoice(invoice_id)
            if existing:
                if existing.Status == "active":
                    return ProvisionedService(
                        username,
                        existing.user_info,
                        "marzban",
                        invoice_id,
                        Decimal(str(existing.price_product or 0)),
                        True,
                    )
                return FailedProvision(
                    username,
                    invoice_id,
                    Decimal(str(existing.price_product or 0)),
                    "This order was already processed.",
                    True,
                )
            product = await self.repo.product(product_code, panel_name, user.agent)
            if product is None:
                raise PurchaseError("product not found or disabled")
            try:
                hidden_panels = json.loads(product.hide_panel or "[]")
            except (TypeError, ValueError):
                hidden_panels = []
            if panel_name in hidden_panels:
                raise PurchaseError("product is not offered at this panel")
            if str(panel.limit_panel or "").isdigit() and int(panel.limit_panel) > 0:
                if await self.repo.panel_invoice_count(panel_name) >= int(panel.limit_panel):
                    raise PurchaseError("panel capacity is full")
            if product.one_buy_status == "1" and await self.repo.one_buy_consumed(user_id):
                raise PurchaseError("first-purchase-only product already consumed")
            if await self.repo.invoice_for_username(username):
                raise PurchaseError("username already exists")
            if str(panel.type or "").lower() != "marzban":
                raise PurchaseError("This panel type is not supported by the Python purchase flow.")
            base = Decimal(str(product.price_product or 0))
            discount_percent = Decimal(0)
            discount = None
            if discount_code:
                discount = await self.repo.discount(
                    discount_code, product_code, str(panel.code_panel or ""), user.agent, "buy"
                )
                uses_by_user = await self.repo.discount_use_count(discount_code, user_id)
                previous = await self.repo.prior_paid_count(user_id, test_service_name)
                if (
                    discount is None
                    or (
                        int(discount.time or 0)
                        and int(datetime.now(UTC).timestamp()) >= int(discount.time)
                    )
                    or int(discount.usedDiscount) >= int(discount.limitDiscount)
                    or uses_by_user >= int(discount.useuser or 0)
                    or (discount.usefirst == "1" and previous)
                ):
                    raise PurchaseError("discount is not valid for this purchase")
                discount_percent = Decimal(str(discount.price))
            quote = BillingService.quote(
                base,
                discount_percent=discount_percent,
                user_discount=Decimal(str(user.pricediscount or 0)),
            )
            BillingService.deduct(user, quote.amount)
            if discount is not None:
                await self.repo.consume_discount(discount, discount_code or "", user_id)
            invoice = Invoice(
                id_invoice=invoice_id,
                id_user=user_id,
                username=username,
                time_sell=str(int(datetime.now(UTC).timestamp())),
                Service_location=panel_name,
                name_product=product.name_product,
                price_product=str(quote.amount),
                Volume=str(product.Volume_constraint or 0),
                Service_time=str(product.Service_time or 0),
                Status="provisioning",
                note=product.note,
                refral=user.affiliates,
                notifctions=json.dumps({"volume": False, "time": False}),
                discount_code=discount_code,
            )
            self.session.add(invoice)
            await self.session.flush()
            try:
                async with self.panel_provider(panel) as client:
                    result = await client.create_user(
                        username=username,
                        volume_gb=Decimal(str(product.Volume_constraint or 0)),
                        days=int(product.Service_time or 0),
                        note=product.note or "",
                        proxies=json.loads(product.proxies or panel.proxies or "{}"),
                        inbounds=json.loads(product.inbounds or panel.inbounds or "{}"),
                        reset_strategy=product.data_limit_reset or "no_reset",
                    )
                if not result.username:
                    raise PanelError("Panel create response did not include an account username")
                invoice.Status = "active"
                invoice.user_info = result.subscription_url
                await self._purchase_rewards(
                    user,
                    invoice,
                    quote.amount,
                    referral_percent,
                    first_purchase_commission_only,
                    score_enabled,
                    test_service_name,
                )
                return ProvisionedService(
                    username, result.subscription_url, "marzban", invoice_id, quote.amount
                )
            except Exception as exc:
                # Refund and retain a tombstone to prevent duplicate remote creates.
                user.Balance = int(Decimal(str(user.Balance)) + quote.amount)
                invoice.Status = "unpaid"
                if discount is not None:
                    await self.repo.release_discount(discount, discount_code or "", user_id)
                uncertain = isinstance(exc, TimeoutError) or getattr(
                    exc, "__class__", type(exc)
                ).__name__.lower().endswith("timeout")
                return FailedProvision(
                    username, invoice_id, quote.amount, str(exc)[:500], uncertain
                )

    async def _purchase_rewards(
        self,
        user: Any,
        invoice: Invoice,
        amount: Decimal,
        referral_percent: Decimal,
        first_only: bool,
        score_enabled: bool,
        test_name: str,
    ) -> None:
        if score_enabled:
            user.score = int(user.score or 0) + 1
        referrer_id = str(user.affiliates or "0")
        if referrer_id in {"", "0"} or referral_percent <= 0:
            return
        prior_invoices = await self.repo.prior_paid_count(
            str(user.id), test_name, exclude_invoice_id=invoice.id_invoice
        )
        if first_only and prior_invoices > 0:
            return
        referrer = await self.repo.lock_user(referrer_id)
        if referrer is not None:
            commission = (amount * referral_percent / Decimal(100)).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
            referrer.Balance = int(Decimal(str(referrer.Balance)) + commission)
            if score_enabled:
                referrer.score = int(referrer.score or 0) + 2

    @_serialize_user_operation
    async def renew(
        self,
        *,
        user_id: int | str,
        invoice_id: str,
        product_code: str,
        idempotency_key: str,
        discount_code: str | None = None,
        cashback_percent: Decimal = Decimal(0),
        score_enabled: bool = False,
        required_channel_check: Callable[[str], Awaitable[bool]] | None = None,
    ) -> ProvisionedService | FailedProvision:
        if not idempotency_key:
            raise ValueError("A stable idempotency key is required")
        user_id = str(user_id)
        async with self.session.begin():
            user = await self.repo.lock_user(user_id)
            invoice = await self.repo.lock_invoice(invoice_id)
            if user is None or invoice is None or str(invoice.id_user) != user_id:
                raise PurchaseError("invoice not found")
            if required_channel_check is not None and not await required_channel_check(user_id):
                raise PurchaseError("required channel membership is missing")
            request_key = self._stable_id("renew", user_id, idempotency_key)
            replay = await self.repo.existing_order(request_key)
            if replay:
                if replay.status == "paid":
                    return ProvisionedService(
                        str(invoice.username),
                        None,
                        "marzban",
                        invoice_id,
                        Decimal(str(replay.payable_amount or replay.price or 0)),
                        True,
                    )
                return FailedProvision(
                    str(invoice.username),
                    invoice_id,
                    Decimal(str(replay.payable_amount or replay.price or 0)),
                    "This renewal was already processed and compensated.",
                    True,
                )
            if invoice.Status not in {
                "active",
                "end_of_time",
                "end_of_volume",
                "sendedwarn",
                "send_on_hold",
            }:
                raise PurchaseError("service status does not permit renewal")
            panel = await self.repo.panel(str(invoice.Service_location))
            if panel is None or panel.status_extend == "off_extend":
                raise PurchaseError("renewal is not supported by this panel")
            product = await self.repo.product(
                product_code, str(invoice.Service_location), user.agent, renewal=True
            )
            if product is None:
                raise PurchaseError("renewal product not found")
            try:
                hidden_panels = json.loads(product.hide_panel or "[]")
            except (TypeError, ValueError):
                hidden_panels = []
            if invoice.Service_location in hidden_panels:
                raise PurchaseError("renewal product is not offered at this panel")
            if str(panel.type or "").lower() != "marzban":
                raise PurchaseError("This panel type is not supported by the Python renewal flow.")
            base = Decimal(str(product.price_product or 0))
            discount = None
            discount_percent = Decimal(0)
            if discount_code:
                discount = await self.repo.discount(
                    discount_code, product_code, str(panel.code_panel or ""), user.agent, "extend"
                )
                uses_by_user = (
                    await self.repo.discount_use_count(discount_code, user_id)
                    if discount is not None
                    else 0
                )
                if (
                    discount is None
                    or (
                        int(discount.time or 0)
                        and int(datetime.now(UTC).timestamp()) >= int(discount.time)
                    )
                    or int(discount.usedDiscount) >= int(discount.limitDiscount)
                    or uses_by_user >= int(discount.useuser or 0)
                ):
                    raise PurchaseError("discount is not valid for renewal")
                discount_percent = Decimal(str(discount.price))
            quote = BillingService.quote(
                base,
                discount_percent=discount_percent,
                user_discount=Decimal(str(user.pricediscount or 0)),
            )
            cashback = (quote.amount * cashback_percent / Decimal(100)).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
            charged = max(Decimal(0), quote.amount - cashback)
            BillingService.deduct(user, charged)
            if discount is not None:
                await self.repo.consume_discount(discount, discount_code or "", user_id)
            try:
                async with self.panel_provider(panel) as client:
                    result = await client.extend_user(
                        username=str(invoice.username),
                        volume_gb=Decimal(str(product.Volume_constraint or 0)),
                        days=int(product.Service_time or 0),
                        method=str(panel.Methodextend or "smartRenew"),
                    )
                if result.username != invoice.username:
                    raise PanelError("Panel renewal response did not confirm the service username")
                value = json.dumps(
                    {
                        "volumebuy": product.Volume_constraint,
                        "Service_time": product.Service_time,
                        "code_product": product_code,
                        "request_key": request_key,
                    },
                    ensure_ascii=False,
                )
                order = ServiceOther(
                    id_user=user_id,
                    username=str(invoice.username),
                    value=value,
                    type="extend_user",
                    time=php_utc_now(),
                    price=str(quote.amount),
                    status="paid",
                    output=json.dumps(result.model_dump(mode="json"), ensure_ascii=False),
                    payable_amount=str(charged),
                )
                self.session.add(order)
                invoice.Status = "active"
                if score_enabled:
                    user.score = int(user.score or 0) + 2
                return ProvisionedService(
                    str(invoice.username), result.subscription_url, "marzban", invoice_id, charged
                )
            except Exception as exc:
                user.Balance = int(Decimal(str(user.Balance)) + charged)
                if discount is not None:
                    await self.repo.release_discount(discount, discount_code or "", user_id)
                failure_value = json.dumps(
                    {"code_product": product_code, "request_key": request_key},
                    ensure_ascii=False,
                )
                self.session.add(
                    ServiceOther(
                        id_user=user_id,
                        username=str(invoice.username),
                        value=failure_value,
                        type="extend_user",
                        time=php_utc_now(),
                        price=str(quote.amount),
                        status="failed",
                        output=str(exc)[:1000],
                        payable_amount=str(charged),
                    )
                )
                uncertain = isinstance(exc, TimeoutError) or "timeout" in type(exc).__name__.lower()
                return FailedProvision(
                    str(invoice.username), invoice_id, charged, str(exc)[:500], uncertain
                )
```

## `db/repositories/purchases.py`

```python
"""Repository queries for purchase and renewal; no schema changes are required."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models.tables import (
    DiscountSell,
    GiftCodeConsumed,
    Invoice,
    Panel,
    Product,
    ServiceOther,
    User,
)


def php_utc_now() -> str:
    """Legacy PHP DATETIME representation, expressed in UTC (never local server time)."""
    return datetime.now(UTC).strftime("%Y/%m/%d %H:%M:%S")


class PurchaseRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def lock_user(self, user_id: int | str) -> User | None:
        return await self.session.scalar(
            select(User).where(User.id == str(user_id)).with_for_update()
        )

    async def lock_invoice(self, invoice_id: str) -> Invoice | None:
        return await self.session.scalar(
            select(Invoice).where(Invoice.id_invoice == invoice_id).with_for_update()
        )

    async def panel(self, name: str, *, lock: bool = False) -> Panel | None:
        query = select(Panel).where(Panel.name_panel == name)
        if lock:
            query = query.with_for_update()
        return await self.session.scalar(query)

    async def product(
        self, code: str, location: str, agent: str, *, renewal: bool = False
    ) -> Product | None:
        query = select(Product).where(
            Product.code_product == code,
            Product.agent == agent,
            Product.Location.in_([location, "/all"]),
        )
        if renewal:
            query = query.where(Product.one_buy_status == "0")
        else:
            query = query.where(Product.status_product != "disable")
        return await self.session.scalar(query.limit(1))

    async def invoice_for_username(self, username: str) -> Invoice | None:
        return await self.session.scalar(
            select(Invoice).where(Invoice.username == username).limit(1)
        )

    async def discount(
        self, code: str, product_code: str, panel_code: str, agent: str, kind: str
    ) -> DiscountSell | None:
        return await self.session.scalar(
            select(DiscountSell)
            .where(
                DiscountSell.codeDiscount == code,
                DiscountSell.code_product.in_([product_code, "all"]),
                DiscountSell.code_panel.in_([panel_code, "/all"]),
                DiscountSell.agent.in_([agent, "allusers"]),
                DiscountSell.type.in_([kind, "all"]),
            )
            .with_for_update()
        )

    async def consumed_discount(self, code: str, user_id: str) -> bool:
        return await self.discount_use_count(code, user_id) > 0

    async def discount_use_count(self, code: str, user_id: str) -> int:
        return int(
            await self.session.scalar(
                select(func.count())
                .select_from(GiftCodeConsumed)
                .where(GiftCodeConsumed.code == code, GiftCodeConsumed.id_user == user_id)
            )
            or 0
        )

    async def consume_discount(self, row: DiscountSell, code: str, user_id: str) -> None:
        row.usedDiscount = str(int(row.usedDiscount) + 1)
        self.session.add(GiftCodeConsumed(code=code, id_user=user_id))
        await self.session.flush()

    async def release_discount(self, row: DiscountSell, code: str, user_id: str) -> None:
        from sqlalchemy import delete

        row.usedDiscount = str(max(0, int(row.usedDiscount) - 1))
        await self.session.execute(
            delete(GiftCodeConsumed).where(
                GiftCodeConsumed.code == code, GiftCodeConsumed.id_user == user_id
            )
        )

    async def existing_order(self, key: str) -> ServiceOther | None:
        # The legacy table has no idempotency column. Keep a namespaced key in its JSON value.
        return await self.session.scalar(
            select(ServiceOther)
            .where(ServiceOther.value.like(f'%"request_key": "{key}"%'))
            .limit(1)
        )

    async def active_invoice_count(self, user_id: str) -> int:
        return int(
            await self.session.scalar(
                select(func.count())
                .select_from(Invoice)
                .where(
                    Invoice.id_user == user_id,
                    Invoice.Status.in_(["active", "sendedwarn", "send_on_hold"]),
                )
            )
            or 0
        )

    async def panel_invoice_count(self, location: str) -> int:
        return int(
            await self.session.scalar(
                select(func.count())
                .select_from(Invoice)
                .where(
                    Invoice.Service_location == location,
                    Invoice.Status.in_(
                        ["active", "end_of_time", "end_of_volume", "sendedwarn", "send_on_hold"]
                    ),
                )
            )
            or 0
        )

    async def prior_paid_count(
        self, user_id: str, test_name: str, *, exclude_invoice_id: str | None = None
    ) -> int:
        query = (
            select(func.count())
            .select_from(Invoice)
            .where(
                Invoice.id_user == user_id,
                Invoice.name_product != test_name,
                Invoice.Status != "Unpaid",
            )
        )
        if exclude_invoice_id is not None:
            query = query.where(Invoice.id_invoice != exclude_invoice_id)
        return int(await self.session.scalar(query) or 0)

    async def one_buy_consumed(self, user_id: str) -> bool:
        count = await self.session.scalar(
            select(func.count())
            .select_from(Invoice)
            .where(
                Invoice.id_user == user_id,
                or_(Invoice.Status != "unpaid", Invoice.id_payment.is_not(None)),
            )
        )
        return bool(count)

    async def save(self, value: Any) -> None:
        self.session.add(value)
        await self.session.flush()

    @staticmethod
    def money(value: Any) -> Decimal:
        return Decimal(str(value or "0"))
```

## `integrations/panels/marzban.py`

```python
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from urllib.parse import quote

from pydantic import ValidationError

from .base import PanelClient, PanelError
from .schemas import AccessTokenResponse, PanelUser


class MarzbanPanelClient(PanelClient):
    """Async Marzban API client using cached ``/api/admin/token`` JWT credentials."""

    async def authenticate(self) -> AccessTokenResponse:
        response = await self.http.post(
            "/api/admin/token",
            data={"username": self.username, "password": self.password},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if response.is_error:
            raise PanelError(
                f"Marzban authentication failed with HTTP {response.status_code}",
                status_code=response.status_code,
                body=response.text[:2000],
            )
        try:
            return AccessTokenResponse.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise PanelError(
                "Marzban returned an invalid token response", body=response.text[:2000]
            ) from exc

    async def get_user(self, username: str) -> PanelUser:
        response = await self.request("GET", f"/api/user/{quote(username, safe='')}")
        try:
            return PanelUser.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise PanelError(
                "Marzban returned an invalid user response", body=response.text[:2000]
            ) from exc

    async def create_user(
        self,
        *,
        username: str,
        volume_gb: Decimal,
        days: int,
        note: str = "",
        proxies: dict | None = None,
        inbounds: dict | None = None,
        reset_strategy: str = "no_reset",
    ) -> PanelUser:
        expire = None if days == 0 else datetime.now(UTC).timestamp() + days * 86400
        body: dict = {
            "username": username,
            "proxies": proxies or {},
            "inbounds": inbounds or {},
            "data_limit": int(volume_gb * Decimal(1024**3)) if volume_gb else 0,
            "expire": int(expire) if expire is not None else 0,
            "data_limit_reset_strategy": reset_strategy or "no_reset",
            "note": note,
        }
        response = await self.request("POST", "/api/user", json=body)
        try:
            return PanelUser.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise PanelError(
                "Marzban returned an invalid create-user response", body=response.text[:2000]
            ) from exc

    async def extend_user(
        self, *, username: str, volume_gb: Decimal, days: int, method: str = "smartRenew"
    ) -> PanelUser:
        current = await self.get_user(username)
        now = int(datetime.now(UTC).timestamp())
        old_expire = (
            int(current.expire.timestamp())
            if isinstance(current.expire, datetime)
            else int(current.expire or 0)
        )
        old_limit = int(current.data_limit or 0)
        used = int(current.used_traffic or 0)
        expired = old_expire > 0 and old_expire < now
        aliases = {
            "انتقال باقی‌مانده به ماه بعد": "addTimeConvertVolume",
            "تمدید هوشمند (قبل از اتمام: انتقال باقی‌مانده، "
            "بعد از اتمام: شروع از صفر)": "smartRenew",
            "افزودن حجم و زمان": "addTimeVolumeNextMonth",
            "ریست زمان، افزودن حجم": "resetTimeAddVolume",
            "ریست حجم، افزودن زمان": "resetVolumeAddTime",
            "ریست حجم و زمان": "resetVolumeTime",
        }
        method = aliases.get(method.strip(), method.strip())
        if method == "smartRenew":
            strategy = "resetVolumeTime" if expired else "addTimeConvertVolume"
        elif method in {
            "resetVolumeTime",
            "addTimeVolumeNextMonth",
            "resetTimeAddVolume",
            "resetVolumeAddTime",
            "addTimeConvertVolume",
        }:
            strategy = method
        else:
            strategy = "resetVolumeTime"
        extend_expiry = strategy in {
            "addTimeVolumeNextMonth",
            "resetVolumeAddTime",
            "addTimeConvertVolume",
        }
        expiry_base = max(now, old_expire) if extend_expiry else now
        new_expire = 0 if days == 0 else expiry_base + days * 86400
        requested_bytes = int(volume_gb * Decimal(1024**3)) if volume_gb else 0
        if volume_gb == 0:
            limit = 0
        elif strategy in {"addTimeVolumeNextMonth", "resetTimeAddVolume"}:
            limit = old_limit + requested_bytes
        elif strategy == "addTimeConvertVolume":
            limit = requested_bytes + max(old_limit - used, 0)
        else:
            limit = requested_bytes
        body = {"data_limit": limit, "expire": new_expire}
        response = await self.request("PUT", f"/api/user/{quote(username, safe='')}", json=body)
        try:
            return PanelUser.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise PanelError(
                "Marzban returned an invalid renewal response", body=response.text[:2000]
            ) from exc
```

## `tests/conftest.py`

```python
"""SQLite compatibility fixture for the legacy MySQL mappings (test-only dialect adapters)."""

from __future__ import annotations

import pytest_asyncio
from sqlalchemy.dialects import mysql
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

import db.models.tables  # noqa: F401 - populate Base.metadata with every legacy table
from db.models.base import Base


@compiles(mysql.TINYINT, "sqlite")
def _sqlite_tinyint(_type, _compiler, **_kwargs):
    return "INTEGER"


@compiles(mysql.ENUM, "sqlite")
def _sqlite_enum(_type, _compiler, **_kwargs):
    return "VARCHAR(100)"


@compiles(mysql.MEDIUMTEXT, "sqlite")
def _sqlite_mediumtext(_type, _compiler, **_kwargs):
    return "TEXT"


@compiles(mysql.TEXT, "sqlite")
def _sqlite_text(_type, _compiler, **_kwargs):
    return "TEXT"


@compiles(mysql.VARCHAR, "sqlite")
def _sqlite_varchar(type_, _compiler, **_kwargs):
    return f"VARCHAR({type_.length})" if type_.length else "VARCHAR"


@pytest_asyncio.fixture(autouse=True)
async def sqlite_database():
    """Build/drop the entire legacy metadata in isolated in-memory SQLite per test."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    try:
        yield factory
    finally:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
        await engine.dispose()
```

## `tests/test_billing_purchase.py`

```python
from decimal import Decimal
from types import SimpleNamespace

import pytest

from services.billing import BillingService, InsufficientFunds


def test_price_discount_rounds_whole_toman_amount_half_up():
    assert BillingService.quote("100", discount_percent=Decimal("12.5")).amount == Decimal("88")


def test_n2_agent_without_credit_cap_keeps_legacy_unbounded_wallet_credit():
    user = SimpleNamespace(Balance=0, agent="n2", maxbuyagent="0")
    BillingService.deduct(user, Decimal("150"))
    assert user.Balance == -150


def test_n2_agent_credit_cap_is_enforced():
    user = SimpleNamespace(Balance=0, agent="n2", maxbuyagent="100")
    with pytest.raises(InsufficientFunds):
        BillingService.deduct(user, Decimal("101"))
```

## `tests/test_purchase_flow.py`

```python
from __future__ import annotations

from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace

import pytest

from services.provisioning import FailedProvision, ProvisionedService, ProvisioningService


class FakeTransaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False


class FakeSession:
    def __init__(self):
        self.added = []

    def begin(self):
        return FakeTransaction()

    def add(self, item):
        self.added.append(item)

    async def flush(self):
        return None


class FakeRepo:
    def __init__(self, session, *, balance=500, product_price="100"):
        self.session = session
        self.user = SimpleNamespace(
            id="7",
            Balance=balance,
            agent="f",
            maxbuyagent="0",
            pricediscount="0",
            affiliates="0",
            score=0,
        )
        self.plan = SimpleNamespace(
            name_panel="eu",
            code_panel="p1",
            type="marzban",
            status="active",
            status_extend="on_extend",
            limit_panel="unlimted",
            Methodextend="smartRenew",
            proxies="{}",
            inbounds="{}",
        )
        self.plan_product = SimpleNamespace(
            code_product="basic",
            name_product="Basic",
            price_product=product_price,
            Volume_constraint="5",
            Service_time="30",
            one_buy_status="0",
            status_product="active",
            note="",
            hide_panel="[]",
            data_limit_reset="no_reset",
            proxies="{}",
            inbounds="{}",
        )
        self.invoice = SimpleNamespace(
            id_invoice="inv-1",
            id_user="7",
            username="vpn_7",
            Service_location="eu",
            Status="active",
            price_product="100",
            user_info=None,
        )
        self.orders = {}

    async def lock_user(self, _):
        return self.user

    async def lock_invoice(self, invoice_id):
        if self.invoice.id_invoice == invoice_id:
            return self.invoice
        for obj in self.session.added:
            if getattr(obj, "id_invoice", None) == invoice_id:
                return obj
        return None

    async def panel(self, _, **_kwargs):
        return self.plan

    async def product(self, *_args, **_kwargs):
        return self.plan_product

    async def prior_paid_count(self, *_args, **_kwargs):
        return 0

    async def one_buy_consumed(self, _):
        return False

    async def invoice_for_username(self, _):
        return None

    async def panel_invoice_count(self, _):
        return 0

    async def discount(self, *_):
        return None

    async def consumed_discount(self, *_):
        return False

    async def discount_use_count(self, *_):
        return 0

    async def consume_discount(self, *_):
        return None

    async def release_discount(self, *_):
        return None

    async def existing_order(self, key):
        if key in self.orders:
            return self.orders[key]
        for order in self.session.added:
            if getattr(order, "type", None) == "extend_user" and key in order.value:
                self.orders[key] = order
                return order
        return None


class FakePanel:
    def __init__(self, failure=None):
        self.failure = failure
        self.create_calls = 0
        self.extend_calls = 0

    async def create_user(self, **_kwargs):
        self.create_calls += 1
        if self.failure:
            raise self.failure
        return SimpleNamespace(username="vpn_7", subscription_url="https://example.invalid/s/7")

    async def extend_user(self, **_kwargs):
        self.extend_calls += 1
        if self.failure:
            raise self.failure
        return SimpleNamespace(
            username="vpn_7",
            subscription_url="https://example.invalid/s/7",
            model_dump=lambda **_: {},
        )


@pytest.fixture
async def harness():
    session = FakeSession()
    repo = FakeRepo(session)
    panel = FakePanel()

    @asynccontextmanager
    async def provider(_panel):
        yield panel

    return session, repo, panel, ProvisioningService(session, provider, repository=repo)


@pytest.mark.asyncio
async def test_purchase_success_debits_wallet_and_provisions(harness):
    _session, repo, panel, service = harness
    result = await service.purchase(
        user_id=7,
        panel_name="eu",
        product_code="basic",
        username="vpn_7",
        idempotency_key="callback-1",
    )
    assert isinstance(result, ProvisionedService)
    assert result.charged == Decimal("100")
    assert repo.user.Balance == 400
    assert panel.create_calls == 1
    assert result.subscription_url == "https://example.invalid/s/7"


@pytest.mark.asyncio
async def test_insufficient_funds_is_rejected_before_panel_call(harness):
    _session, repo, panel, service = harness
    repo.user.Balance = 10
    with pytest.raises(ValueError, match="wallet balance"):
        await service.purchase(
            user_id=7,
            panel_name="eu",
            product_code="basic",
            username="vpn_7",
            idempotency_key="callback-2",
        )
    assert repo.user.Balance == 10
    assert panel.create_calls == 0


@pytest.mark.asyncio
async def test_panel_failure_refunds_and_persists_failure_tombstone(harness):
    _session, repo, panel, service = harness
    panel.failure = TimeoutError("read timed out")
    result = await service.purchase(
        user_id=7,
        panel_name="eu",
        product_code="basic",
        username="vpn_7",
        idempotency_key="callback-timeout",
    )
    assert isinstance(result, FailedProvision)
    assert result.uncertain_remote_result is True
    assert result.refunded == Decimal("100")
    assert repo.user.Balance == 500
    assert panel.create_calls == 1


@pytest.mark.asyncio
async def test_duplicate_callback_returns_existing_result_without_second_panel_call(harness):
    _session, repo, panel, service = harness
    first = await service.purchase(
        user_id=7,
        panel_name="eu",
        product_code="basic",
        username="vpn_7",
        idempotency_key="same-key",
    )
    second = await service.purchase(
        user_id=7,
        panel_name="eu",
        product_code="basic",
        username="vpn_7",
        idempotency_key="same-key",
    )
    assert first.invoice_id == second.invoice_id
    assert second.replayed is True
    assert panel.create_calls == 1
    assert repo.user.Balance == 400


@pytest.mark.asyncio
async def test_renewal_duplicate_replay_calls_panel_once(harness):
    _session, repo, panel, service = harness
    first = await service.renew(
        user_id=7, invoice_id="inv-1", product_code="basic", idempotency_key="renew-1"
    )
    second = await service.renew(
        user_id=7, invoice_id="inv-1", product_code="basic", idempotency_key="renew-1"
    )
    assert isinstance(first, ProvisionedService)
    assert second.replayed is True
    assert panel.extend_calls == 1
    assert repo.user.Balance == 400


@pytest.mark.asyncio
async def test_renewal_panel_failure_refunds(harness):
    _session, repo, panel, service = harness
    panel.failure = RuntimeError("panel rejected renewal")
    result = await service.renew(
        user_id=7, invoice_id="inv-1", product_code="basic", idempotency_key="renew-fail"
    )
    assert isinstance(result, FailedProvision)
    assert repo.user.Balance == 500
    replay = await service.renew(
        user_id=7, invoice_id="inv-1", product_code="basic", idempotency_key="renew-fail"
    )
    assert isinstance(replay, FailedProvision)
    assert isinstance(replay, FailedProvision)
    assert panel.extend_calls == 1
```

## `tests/test_purchase_sqlite.py`

```python
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from sqlalchemy import select

from db.models.tables import Invoice, Panel, Product, User
from integrations.panels.marzban import MarzbanPanelClient
from services.provisioning import FailedProvision, ProvisionedService, ProvisioningService

PANEL_URL = "https://marzban.test"


def user_row(user_id: str = "42", balance: int = 1000) -> User:
    return User(
        id=user_id,
        limit_usertest=0,
        roll_Status=True,
        username=f"user{user_id}",
        Processing_value="",
        Processing_value_one="",
        Processing_value_tow="",
        Processing_value_four="",
        step="none",
        number="none",
        Balance=balance,
        User_Status="Active",
        pagenumber=1,
        message_count="0",
        last_message_time="0",
        agent="f",
        affiliatescount="0",
        affiliates="0",
        namecustom="none",
        number_username="100",
        register="0",
        verify="0",
        cardpayment="0",
        pricediscount="0",
        maxbuyagent="0",
        joinchannel="0",
        score=0,
    )


def panel_row(*, limit: str = "unlimited") -> Panel:
    return Panel(
        code_panel="panel-code",
        name_panel="eu",
        status="active",
        url_panel=PANEL_URL,
        username_panel="panel-admin",
        password_panel="panel-secret",
        agent="all",
        type="marzban",
        limit_panel=limit,
        status_extend="on_extend",
        Methodextend="resetVolumeTime",
        on_hold_test="1",
        version_panel="1",
        proxies="{}",
        inbounds="{}",
        hide_user="[]",
    )


def product_row() -> Product:
    return Product(
        code_product="basic",
        name_product="پلن پایه",
        price_product="250",
        Volume_constraint="5",
        Service_time="30",
        Location="eu",
        agent="f",
        note="customer note",
        data_limit_reset="no_reset",
        one_buy_status="0",
        inbounds="{}",
        proxies="{}",
        hide_panel="[]",
        status_product="active",
        display_order=1,
        limit_ip=0,
    )


@asynccontextmanager
async def panel_provider(panel: Panel):
    client = MarzbanPanelClient(
        str(panel.url_panel), str(panel.username_panel), str(panel.password_panel)
    )
    try:
        yield client
    finally:
        await client.close()


def mock_token(_request):
    return httpx.Response(
        200, json={"access_token": "jwt-test", "token_type": "bearer", "expires_in": 3600}
    )


def mock_account(_request):
    username = "42_test0001"
    return httpx.Response(
        200,
        json={"username": username, "status": "active", "subscription_url": "https://sub.test/42"},
    )


async def seed_purchase(factory, *, balance: int = 1000, with_invoice: bool = False):
    async with factory() as session, session.begin():
        user = user_row(balance=balance)
        panel = panel_row()
        product = product_row()
        session.add_all([user, panel, product])
        if with_invoice:
            session.add(
                Invoice(
                    id_invoice="invoice-42",
                    id_user="42",
                    username="42_existing",
                    Service_location="eu",
                    name_product="پلن پایه",
                    price_product="250",
                    Volume="5",
                    Service_time="30",
                    Status="active",
                    notifctions='{"volume":false,"time":false}',
                )
            )


@pytest.mark.asyncio
@respx.mock
async def test_real_sqlite_purchase_happy_path_and_wallet_update(sqlite_database):
    await seed_purchase(sqlite_database)
    respx.post(f"{PANEL_URL}/api/admin/token").mock(side_effect=mock_token)
    create_route = respx.post(f"{PANEL_URL}/api/user").mock(side_effect=mock_account)

    async with sqlite_database() as session:
        result = await ProvisioningService(session, panel_provider).purchase(
            user_id="42",
            panel_name="eu",
            product_code="basic",
            username="42_test0001",
            idempotency_key="sqlite-happy",
        )
        balance = await session.scalar(select(User.Balance).where(User.id == "42"))
        invoice = await session.scalar(
            select(Invoice).where(Invoice.id_invoice == result.invoice_id)
        )

    assert isinstance(result, ProvisionedService)
    assert result.subscription_url == "https://sub.test/42"
    assert balance == 750
    assert invoice.Status == "active"
    assert create_route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_real_sqlite_renewal_happy_path_creates_paid_service_order(sqlite_database):
    await seed_purchase(sqlite_database, with_invoice=True)
    respx.post(f"{PANEL_URL}/api/admin/token").mock(side_effect=mock_token)
    get_route = respx.get(f"{PANEL_URL}/api/user/42_existing").mock(
        return_value=httpx.Response(
            200,
            json={
                "username": "42_existing",
                "status": "active",
                "data_limit": 5 * 1024**3,
                "used_traffic": 1024**3,
                "expire": int((datetime.now(UTC) + timedelta(days=5)).timestamp()),
            },
        )
    )
    put_route = respx.put(f"{PANEL_URL}/api/user/42_existing").mock(
        return_value=httpx.Response(200, json={"username": "42_existing", "status": "active"})
    )

    async with sqlite_database() as session:
        result = await ProvisioningService(session, panel_provider).renew(
            user_id="42",
            invoice_id="invoice-42",
            product_code="basic",
            idempotency_key="sqlite-renew",
        )
        balance = await session.scalar(select(User.Balance).where(User.id == "42"))
        invoice = await session.get(Invoice, "invoice-42")
        orders = (await session.scalars(select(Invoice))).all()
        from db.models.tables import ServiceOther

        service_order = await session.scalar(
            select(ServiceOther).where(ServiceOther.type == "extend_user")
        )

    assert isinstance(result, ProvisionedService)
    assert get_route.call_count == 1
    assert put_route.call_count == 1
    assert balance == 750
    assert invoice.Status == "active"
    assert service_order.status == "paid"
    assert '"request_key"' in service_order.value
    assert len(orders) == 1


@pytest.mark.asyncio
@respx.mock
async def test_401_reauthenticates_and_retries_panel_create(sqlite_database):
    await seed_purchase(sqlite_database)
    auth_calls = 0
    create_calls = 0

    def auth(_request):
        nonlocal auth_calls
        auth_calls += 1
        return httpx.Response(
            200,
            json={"access_token": f"jwt-{auth_calls}", "token_type": "bearer", "expires_in": 3600},
        )

    def create(request):
        nonlocal create_calls
        create_calls += 1
        if request.headers.get("Authorization") == "Bearer jwt-1":
            return httpx.Response(401, json={"detail": "expired"})
        return mock_account(request)

    respx.post(f"{PANEL_URL}/api/admin/token").mock(side_effect=auth)
    respx.post(f"{PANEL_URL}/api/user").mock(side_effect=create)

    async with sqlite_database() as session:
        result = await ProvisioningService(session, panel_provider).purchase(
            user_id="42",
            panel_name="eu",
            product_code="basic",
            username="42_test0001",
            idempotency_key="auth-refresh",
        )

    assert isinstance(result, ProvisionedService)
    assert auth_calls == 2
    assert create_calls == 2


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    ("failure", "uncertain"),
    [
        (httpx.Response(500, json={"detail": "panel crashed"}), False),
        (httpx.ReadTimeout("panel timed out"), True),
    ],
)
async def test_panel_failure_refunds_wallet_and_leaves_replay_tombstone(
    sqlite_database, failure, uncertain
):
    await seed_purchase(sqlite_database)
    respx.post(f"{PANEL_URL}/api/admin/token").mock(side_effect=mock_token)
    create_route = respx.post(f"{PANEL_URL}/api/user").mock(side_effect=failure)

    async with sqlite_database() as session:
        service = ProvisioningService(session, panel_provider)
        first = await service.purchase(
            user_id="42",
            panel_name="eu",
            product_code="basic",
            username="42_test0001",
            idempotency_key="failure-case",
        )
        balance = await session.scalar(select(User.Balance).where(User.id == "42"))
        invoice = await session.scalar(
            select(Invoice).where(Invoice.id_invoice == first.invoice_id)
        )
        await session.commit()
        replay = await service.purchase(
            user_id="42",
            panel_name="eu",
            product_code="basic",
            username="42_test0001",
            idempotency_key="failure-case",
        )

    assert isinstance(first, FailedProvision)
    assert first.uncertain_remote_result is uncertain
    assert balance == 1000
    assert invoice.Status == "unpaid"
    assert isinstance(replay, FailedProvision)
    assert create_route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_concurrent_duplicate_buy_creates_one_account_and_debits_once(sqlite_database):
    await seed_purchase(sqlite_database)
    respx.post(f"{PANEL_URL}/api/admin/token").mock(side_effect=mock_token)
    create_route = respx.post(f"{PANEL_URL}/api/user").mock(side_effect=mock_account)

    async def click_buy():
        async with sqlite_database() as session:
            return await ProvisioningService(session, panel_provider).purchase(
                user_id="42",
                panel_name="eu",
                product_code="basic",
                username="42_test0001",
                idempotency_key="same-double-click",
            )

    first, second = await asyncio.gather(click_buy(), click_buy())
    async with sqlite_database() as session:
        balance = await session.scalar(select(User.Balance).where(User.id == "42"))
        invoices = (await session.scalars(select(Invoice))).all()

    assert isinstance(first, ProvisionedService)
    assert isinstance(second, ProvisionedService)
    assert first.invoice_id == second.invoice_id
    assert balance == 750
    assert len(invoices) == 1
    assert create_route.call_count == 1
```

## `tests/test_webhook_purchase_ux.py`

```python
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
```
