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
