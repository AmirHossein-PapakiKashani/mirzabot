from decimal import Decimal


class ReferralService:
    """TODO: port referral attribution and commission rules from the PHP handlers."""

    async def calculate_reward(self, paid_amount_minor: int, commission_percent: Decimal) -> int:
        if paid_amount_minor < 0 or not Decimal(0) <= commission_percent <= Decimal(100):
            raise ValueError("Invalid referral reward inputs")
        return int(Decimal(paid_amount_minor) * commission_percent / Decimal(100))
