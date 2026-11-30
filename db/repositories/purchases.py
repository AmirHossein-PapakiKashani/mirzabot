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
