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
