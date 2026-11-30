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
