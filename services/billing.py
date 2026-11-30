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
