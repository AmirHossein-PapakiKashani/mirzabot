from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PanelResponse(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


class AccessTokenResponse(PanelResponse):
    access_token: str = Field(min_length=1)
    token_type: str = "bearer"
    expires_in: int = 3600


class PanelUser(PanelResponse):
    username: str | None = None
    status: str | None = None
    used_traffic: int | None = None
    data_limit: int | None = None
    expire: int | datetime | None = None
    subscription_url: str | None = None
    proxies: dict[str, Any] | None = None
    links: list[str] | None = None


class PanelNode(PanelResponse):
    id: int | str | None = None
    name: str | None = None
    status: str | None = None
    usage: int | None = None


class PanelErrorResponse(PanelResponse):
    detail: str | None = None
    error: str | None = None
    message: str | None = None
