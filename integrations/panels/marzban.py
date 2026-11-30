from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from urllib.parse import quote

from pydantic import ValidationError

from .base import PanelClient, PanelError
from .schemas import AccessTokenResponse, PanelUser


class MarzbanPanelClient(PanelClient):
    """Async Marzban API client using cached ``/api/admin/token`` JWT credentials."""

    async def authenticate(self) -> AccessTokenResponse:
        response = await self.http.post(
            "/api/admin/token",
            data={"username": self.username, "password": self.password},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if response.is_error:
            raise PanelError(
                f"Marzban authentication failed with HTTP {response.status_code}",
                status_code=response.status_code,
                body=response.text[:2000],
            )
        try:
            return AccessTokenResponse.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise PanelError(
                "Marzban returned an invalid token response", body=response.text[:2000]
            ) from exc

    async def get_user(self, username: str) -> PanelUser:
        response = await self.request("GET", f"/api/user/{quote(username, safe='')}")
        try:
            return PanelUser.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise PanelError(
                "Marzban returned an invalid user response", body=response.text[:2000]
            ) from exc

    async def create_user(
        self,
        *,
        username: str,
        volume_gb: Decimal,
        days: int,
        note: str = "",
        proxies: dict | None = None,
        inbounds: dict | None = None,
        reset_strategy: str = "no_reset",
    ) -> PanelUser:
        expire = None if days == 0 else datetime.now(UTC).timestamp() + days * 86400
        body: dict = {
            "username": username,
            "proxies": proxies or {},
            "inbounds": inbounds or {},
            "data_limit": int(volume_gb * Decimal(1024**3)) if volume_gb else 0,
            "expire": int(expire) if expire is not None else 0,
            "data_limit_reset_strategy": reset_strategy or "no_reset",
            "note": note,
        }
        response = await self.request("POST", "/api/user", json=body)
        try:
            return PanelUser.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise PanelError(
                "Marzban returned an invalid create-user response", body=response.text[:2000]
            ) from exc

    async def extend_user(
        self, *, username: str, volume_gb: Decimal, days: int, method: str = "smartRenew"
    ) -> PanelUser:
        current = await self.get_user(username)
        now = int(datetime.now(UTC).timestamp())
        old_expire = (
            int(current.expire.timestamp())
            if isinstance(current.expire, datetime)
            else int(current.expire or 0)
        )
        old_limit = int(current.data_limit or 0)
        used = int(current.used_traffic or 0)
        expired = old_expire > 0 and old_expire < now
        aliases = {
            "انتقال باقی‌مانده به ماه بعد": "addTimeConvertVolume",
            "تمدید هوشمند (قبل از اتمام: انتقال باقی‌مانده، "
            "بعد از اتمام: شروع از صفر)": "smartRenew",
            "افزودن حجم و زمان": "addTimeVolumeNextMonth",
            "ریست زمان، افزودن حجم": "resetTimeAddVolume",
            "ریست حجم، افزودن زمان": "resetVolumeAddTime",
            "ریست حجم و زمان": "resetVolumeTime",
        }
        method = aliases.get(method.strip(), method.strip())
        if method == "smartRenew":
            strategy = "resetVolumeTime" if expired else "addTimeConvertVolume"
        elif method in {
            "resetVolumeTime",
            "addTimeVolumeNextMonth",
            "resetTimeAddVolume",
            "resetVolumeAddTime",
            "addTimeConvertVolume",
        }:
            strategy = method
        else:
            strategy = "resetVolumeTime"
        extend_expiry = strategy in {
            "addTimeVolumeNextMonth",
            "resetVolumeAddTime",
            "addTimeConvertVolume",
        }
        expiry_base = max(now, old_expire) if extend_expiry else now
        new_expire = 0 if days == 0 else expiry_base + days * 86400
        requested_bytes = int(volume_gb * Decimal(1024**3)) if volume_gb else 0
        if volume_gb == 0:
            limit = 0
        elif strategy in {"addTimeVolumeNextMonth", "resetTimeAddVolume"}:
            limit = old_limit + requested_bytes
        elif strategy == "addTimeConvertVolume":
            limit = requested_bytes + max(old_limit - used, 0)
        else:
            limit = requested_bytes
        body = {"data_limit": limit, "expire": new_expire}
        response = await self.request("PUT", f"/api/user/{quote(username, safe='')}", json=body)
        try:
            return PanelUser.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise PanelError(
                "Marzban returned an invalid renewal response", body=response.text[:2000]
            ) from exc
