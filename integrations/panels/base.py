from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any

import httpx
import structlog

from config import Settings, settings

from .schemas import AccessTokenResponse

log = structlog.get_logger(__name__)


class PanelError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None, body: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class PanelClient(ABC):
    """Async panel transport with one-time auth refresh on 401/403.

    A client instance is tied to one panel and should be reused for the app lifetime to
    retain its httpx cookie jar and cached JWT. Per-panel clients should have separate
    instances. Calls are safe to overlap; authentication refresh is guarded by a lock.
    """

    token_header = "Authorization"

    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        *,
        settings_: Settings = settings,
        client: httpx.AsyncClient | None = None,
        token_header: str = "Authorization",
        auth_cache_ttl_seconds: int = 3600,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.settings = settings_
        self.token_header = token_header
        self.auth_cache_ttl_seconds = auth_cache_ttl_seconds
        self._token: str | None = None
        self._authenticated = False
        self._token_expires_at = 0.0
        self._auth_lock = asyncio.Lock()
        self._owns_client = client is None
        timeout = httpx.Timeout(
            connect=settings_.panel_connect_timeout_seconds,
            read=settings_.panel_read_timeout_seconds,
            write=settings_.panel_write_timeout_seconds,
            pool=settings_.panel_pool_timeout_seconds,
        )
        self.http = client or httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            follow_redirects=False,
            verify=True,
            headers={"Accept": "application/json"},
        )

    @abstractmethod
    async def authenticate(self) -> AccessTokenResponse | None:
        """Authenticate and return a token, or None for cookie/session authentication."""

    def _token_is_fresh(self) -> bool:
        skew = self.settings.panel_auth_refresh_skew_seconds
        return self._authenticated and time.monotonic() < self._token_expires_at - skew

    async def _ensure_authenticated(self) -> None:
        if self._token_is_fresh():
            return
        async with self._auth_lock:
            if self._token_is_fresh():
                return
            token_response = await self.authenticate()
            self._token = token_response.access_token if token_response else None
            lifetime = max(
                token_response.expires_in if token_response else self.auth_cache_ttl_seconds,
                1,
            )
            self._token_expires_at = time.monotonic() + lifetime
            self._authenticated = True

    def _auth_headers(self) -> dict[str, str]:
        if not self._token:
            return {}
        return {self.token_header: f"Bearer {self._token}"}

    async def request(
        self,
        method: str,
        path: str,
        *,
        headers: Mapping[str, str] | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        """Request a relative panel path, refreshing credentials once on 401/403."""
        await self._ensure_authenticated()
        request_headers = {**self._auth_headers(), **dict(headers or {})}
        response = await self.http.request(method, path, headers=request_headers, **kwargs)
        if response.status_code in (401, 403):
            log.info("panel_auth_refresh", base_url=self.base_url, status=response.status_code)
            used_auth_header = response.request.headers.get(self.token_header)
            current_auth_header = self._auth_headers().get(self.token_header)
            async with self._auth_lock:
                # Another concurrent request may already have refreshed the token.
                if used_auth_header == current_auth_header:
                    self._token = None
                    self._authenticated = False
                    self._token_expires_at = 0.0
            await self._ensure_authenticated()
            request_headers = {**self._auth_headers(), **dict(headers or {})}
            response = await self.http.request(method, path, headers=request_headers, **kwargs)
        if response.is_error:
            raise PanelError(
                f"Panel request failed: {method.upper()} {path} returned {response.status_code}",
                status_code=response.status_code,
                body=response.text[:2000],
            )
        return response

    async def close(self) -> None:
        if self._owns_client:
            await self.http.aclose()
