"""Tests for config flow and Token serialization compatibility."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

from custom_components.vaillant_plus.api import Device, InvalidCredentialsError, Token
from custom_components.vaillant_plus.config_flow import (
    VaillantPlusConfigFlow,
    _device_label,
    _device_title,
)
from custom_components.vaillant_plus.const import CONF_DID, CONF_PASSWORD, CONF_TOKEN, CONF_USERNAME


def _make_device(did: str = "gw-1", alias: str = "壁挂炉") -> Device:
    return Device(
        id=did,
        mac="AABBCCDDEEFF",
        product_key="pk-1",
        product_id=81,
        product_name="智能网关",
        product_verbose_name="WiFiGateway",
        is_online=True,
        is_manager=True,
        group_id=1,
        sno="123",
        create_time="2026-01-01",
        platform=1,
        dev_alias=alias,
    )


def test_token_serialization_roundtrip_and_equality() -> None:
    tok = Token("app-id", "13800138000", "pw123", "access-xyz", "uid-9")
    encoded = tok.serialize()
    decoded = Token.deserialize(encoded)
    assert Token.equals(tok, decoded)
    assert decoded.access_token == "access-xyz"


def test_device_title_and_label() -> None:
    dev = _make_device("gw-1", "客厅壁挂炉")
    assert _device_title(dev) == "客厅壁挂炉 (智能网关)"
    assert _device_label(dev, configured=False) == "客厅壁挂炉 (智能网关) - gw-1"
    assert _device_label(dev, configured=True) == "客厅壁挂炉 (智能网关) - gw-1 ✓"


async def test_config_flow_login_and_select_device() -> None:
    flow = VaillantPlusConfigFlow()
    flow.hass = object()  # type: ignore[assignment]
    flow.async_show_form = lambda **kwargs: {"type": "form", **kwargs}  # type: ignore[method-assign]
    flow.async_set_unique_id = AsyncMock(return_value=None)  # type: ignore[method-assign]
    flow._async_current_ids = lambda: set()  # type: ignore[method-assign]
    flow.async_create_entry = lambda **kwargs: {"type": "create_entry", **kwargs}  # type: ignore[method-assign]

    tok = Token("app", "user1", "pw1", "tok-1", "uid-1")
    dev = _make_device("gw-1")

    with patch("custom_components.vaillant_plus.config_flow.get_aiohttp_session", return_value=None), patch(
        "custom_components.vaillant_plus.config_flow.VaillantApiClient"
    ) as api_cls:
        api_inst = api_cls.return_value
        api_inst.login = AsyncMock(return_value=tok)
        api_inst.get_device_list = AsyncMock(return_value=[dev])

        res_select = await flow.async_step_user(
            {CONF_USERNAME: "user1", CONF_PASSWORD: "pw1"}
        )
        assert res_select["type"] == "form"
        assert res_select["step_id"] == "select"

        res_done = await flow.async_step_select({"select_device": "gw-1"})
        assert res_done["type"] == "create_entry"
        assert res_done["data"][CONF_DID] == "gw-1"
        assert Token.equals(Token.deserialize(res_done["data"][CONF_TOKEN]), tok)


async def test_config_flow_invalid_credentials() -> None:
    flow = VaillantPlusConfigFlow()
    flow.hass = object()  # type: ignore[assignment]
    flow.async_show_form = lambda **kwargs: {"type": "form", **kwargs}  # type: ignore[method-assign]

    with patch("custom_components.vaillant_plus.config_flow.get_aiohttp_session", return_value=None), patch(
        "custom_components.vaillant_plus.config_flow.VaillantApiClient"
    ) as api_cls:
        api_cls.return_value.login = AsyncMock(side_effect=InvalidCredentialsError())

        res = await flow.async_step_user({CONF_USERNAME: "user1", CONF_PASSWORD: "bad"})
        assert res["type"] == "form"
        assert res["errors"]["base"] == "invalid_auth"
