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
