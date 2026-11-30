import httpx
import pytest

from config import Settings
from integrations.panels.base import PanelClient
from integrations.panels.schemas import AccessTokenResponse
from integrations.panels.session import SessionCookiePanelClient


class FakePanelClient(PanelClient):
    def __init__(self, **kwargs):
        self.auth_calls = 0
        super().__init__("https://panel.example", "user", "password", **kwargs)

    async def authenticate(self) -> AccessTokenResponse:
        self.auth_calls += 1
        return AccessTokenResponse(access_token=f"jwt-{self.auth_calls}", expires_in=3600)


@pytest.mark.asyncio
async def test_401_refreshes_token_and_retries_once() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("Authorization") == "Bearer jwt-1":
            return httpx.Response(401, request=request, json={"detail": "expired"})
        return httpx.Response(200, request=request, json={"ok": True})

    http = httpx.AsyncClient(
        base_url="https://panel.example",
        transport=httpx.MockTransport(handler),
    )
    client = FakePanelClient(settings_=Settings(panel_auth_refresh_skew_seconds=0), client=http)
    try:
        response = await client.request("GET", "/api/test")
        assert response.status_code == 200
        assert client.auth_calls == 2
    finally:
        await http.aclose()


@pytest.mark.asyncio
async def test_cookie_session_is_cached_and_reauthenticated_after_403() -> None:
    login_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal login_calls
        if request.url.path == "/login":
            login_calls += 1
            return httpx.Response(
                200, request=request, headers={"Set-Cookie": f"sid={login_calls}; Path=/"}
            )
        if request.headers.get("Cookie") == "sid=1":
            return httpx.Response(403, request=request, json={"detail": "session expired"})
        return httpx.Response(200, request=request, json={"ok": True})

    http = httpx.AsyncClient(
        base_url="https://panel.example",
        transport=httpx.MockTransport(handler),
    )
    client = SessionCookiePanelClient(
        "https://panel.example",
        "user",
        "password",
        login_path="/login",
        client=http,
    )
    try:
        response = await client.request("GET", "/api/test")
        assert response.status_code == 200
        assert login_calls == 2
    finally:
        await http.aclose()
