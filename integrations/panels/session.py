from typing import Any

from .base import PanelClient, PanelError
from .schemas import AccessTokenResponse


class SessionCookiePanelClient(PanelClient):
    """Reusable form/JSON login client for panels that authenticate with Set-Cookie.

    HTTPX keeps the cookie jar on the shared client. A login is cached for the configured
    TTL and repeated once after an authorization failure by the base transport.
    """

    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        *,
        login_path: str,
        login_payload: dict[str, Any] | None = None,
        login_as_json: bool = False,
        session_ttl_seconds: int = 3600,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            base_url,
            username,
            password,
            auth_cache_ttl_seconds=session_ttl_seconds,
            **kwargs,
        )
        self.login_path = login_path
        self.login_payload = login_payload or {"username": username, "password": password}
        self.login_as_json = login_as_json

    async def authenticate(self) -> AccessTokenResponse | None:
        kwargs: dict[str, Any]
        if self.login_as_json:
            kwargs = {"json": self.login_payload}
        else:
            kwargs = {"data": self.login_payload}
        response = await self.http.post(self.login_path, **kwargs)
        if response.is_error:
            raise PanelError(
                f"Panel session login failed with HTTP {response.status_code}",
                status_code=response.status_code,
                body=response.text[:2000],
            )

        # Support panels that set a cookie and optionally return a JWT in the login body.
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict) and payload.get("access_token"):
            try:
                return AccessTokenResponse.model_validate(payload)
            except ValueError as exc:
                raise PanelError(
                    "Panel returned a malformed access token", body=response.text[:2000]
                ) from exc
        return None

    def _auth_headers(self) -> dict[str, str]:
        return super()._auth_headers()
