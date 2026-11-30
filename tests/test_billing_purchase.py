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
