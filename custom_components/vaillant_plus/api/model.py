"""Data models for credentials and bound Vaillant devices."""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
import json

from .const import (
    CONF_APP_ID,
    CONF_PASSWORD,
    CONF_TOKEN,
    CONF_UID,
    CONF_USERNAME,
)


@dataclass
class Device:
    """Represents a bound Vaillant device in the cloud account."""

    id: str
    mac: str
    product_key: str
    product_id: int
    product_name: str
    product_verbose_name: str
    is_online: bool
    is_manager: bool
    group_id: int
    sno: str
    create_time: str
    model_alias: str = ""
    model: str = ""
    serial_number: str = ""
    services_count: int = 0
    last_offline_time: str = ""
    platform: int | None = None
    device_sn: str = ""
    sub_product_key: str = ""
    dev_alias: str = ""


@dataclass
class Token:
    """Access token and serialized credentials matching upstream format."""

    app_id: str
    username: str
    password: str
    access_token: str = ""
    uid: str = ""

    def serialize(self) -> str:
        """Serialize token object into a base64 JSON string."""
        s = json.dumps(
            {
                CONF_APP_ID: self.app_id,
                CONF_USERNAME: self.username,
                CONF_PASSWORD: self.password,
                CONF_TOKEN: self.access_token,
                CONF_UID: self.uid,
            }
        )
        return base64.b64encode(s.encode("ascii")).decode("ascii")

    @classmethod
    def deserialize(cls, token: str) -> Token:
        """Deserialize base64 JSON string into a Token object."""
        data = json.loads(base64.b64decode(token.encode("ascii")))
        return Token(
            app_id=data[CONF_APP_ID],
            username=data[CONF_USERNAME],
            password=data[CONF_PASSWORD],
            access_token=data[CONF_TOKEN],
            uid=data[CONF_UID],
        )

    @classmethod
    def equals(cls, token1: Token, token2: Token) -> bool:
        """Compare if two tokens are equal."""
        return (
            token1.app_id == token2.app_id
            and token1.username == token2.username
            and token1.password == token2.password
            and token1.access_token == token2.access_token
            and token1.uid == token2.uid
        )


@dataclass
class User:
    """Represents an authenticated user and their bound devices."""

    token: Token
    devices: list[Device] = field(default_factory=list)
