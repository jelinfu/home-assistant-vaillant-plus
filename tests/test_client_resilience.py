"""Tests for VaillantClient connection state machine, grace period, and retries."""
from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock

from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send

from custom_components.vaillant_plus.api import (
    Device,
    InvalidAuthError,
    RequestError,
    Token,
    TransientRequestError,
)
from custom_components.vaillant_plus.client import VaillantClient
from custom_components.vaillant_plus.const import EVT_CONNECTION_STATE, EVT_TOKEN_UPDATED


def _sample_device(did: str = "dev-1") -> Device:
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
    )


async def test_grace_period_and_reconnect_state_transitions() -> None:
    hass = HomeAssistant()
    token = Token("app", "user1", "pw", "tok-1", "u1")
    client = VaillantClient(hass, token, "dev-1", grace_seconds=0.08)
    client._device = _sample_device()

    events: list[dict[str, Any]] = []
    unsub = async_dispatcher_connect(
        hass, EVT_CONNECTION_STATE.format("dev-1"), lambda payload: events.append(payload)
    )

    try:
        # Simulate initial WS subscription becoming alive
        client._mark_ws_alive()
        assert client.ws_connected is True
        assert client.is_connected is True
        assert client.reconnect_count == 0
        assert client.last_update_at is not None

        # WS drops -> ws_connected flips False immediately, is_connected stays True during grace
        client._handle_ws_disconnect("receive timeout")
        assert client.ws_connected is False
        assert client.is_connected is True
        assert client.reconnect_count == 1
        assert client.last_error == "receive timeout"
        assert events[-1]["ws_connected"] is False
        assert events[-1]["is_connected"] is True

        # Wait for grace period to expire -> is_connected flips False and broadcasts
        await asyncio.sleep(0.12)
        assert client.ws_connected is False
        assert client.is_connected is False
        assert events[-1]["is_connected"] is False

        # Reconnect succeeds -> recovers immediately
        client._mark_ws_alive()
        assert client.ws_connected is True
        assert client.is_connected is True
        assert client.disconnected_since is None
        assert client.last_error is None
        assert events[-1]["is_connected"] is True
    finally:
        unsub()
        await client.close()


async def test_control_device_retries_transient_errors_and_succeeds() -> None:
    hass = HomeAssistant()
    token = Token("app", "user1", "pw", "tok-1", "u1")
    client = VaillantClient(hass, token, "dev-1", retry_base_delay=0.01)

    calls = 0

    async def flaky_control(device_id: str, attrs: dict[str, Any]) -> None:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise TransientRequestError("HTTP 502")

    client._api_client.control_device = flaky_control  # type: ignore[method-assign]

    try:
        ok = await client.control_device({"Flow_Temperature_Setpoint": 52.0})
        assert ok is True
        assert calls == 3
        assert client.last_error is None
    finally:
        await client.close()


async def test_control_device_does_not_retry_non_retryable_request_error() -> None:
    hass = HomeAssistant()
    token = Token("app", "user1", "pw", "tok-1", "u1")
    client = VaillantClient(hass, token, "dev-1", retry_base_delay=0.01)

    mock_ctrl = AsyncMock(side_effect=RequestError("HTTP 400 bad attr"))
    client._api_client.control_device = mock_ctrl  # type: ignore[method-assign]

    try:
        ok = await client.control_device({"Bad_Attr": 1})
        assert ok is False
        assert mock_ctrl.await_count == 1
        assert "HTTP 400" in (client.last_error or "")
    finally:
        await client.close()


async def test_control_device_refreshes_token_on_invalid_auth_and_shares_across_entries() -> None:
    hass = HomeAssistant()
    stale = Token("app", "shared_user", "pw", "tok-old", "u1")
    fresh = Token("app", "shared_user", "pw", "tok-new", "u1")

    client_a = VaillantClient(hass, stale, "dev-1", retry_base_delay=0.01)
    client_b = VaillantClient(hass, stale, "dev-2", retry_base_delay=0.01)

    login_calls = 0

    async def fake_login(username: str, password: str) -> Token:
        nonlocal login_calls
        login_calls += 1
        return fresh

    async def fake_control(device_id: str, attrs: dict[str, Any]) -> None:
        if client_a._api_client._access_token != "tok-new":
            raise InvalidAuthError("expired")

    client_a._api_client.login = fake_login  # type: ignore[method-assign]
    client_a._api_client.control_device = fake_control  # type: ignore[method-assign]

    try:
        ok = await client_a.control_device({"Flow_Temperature_Setpoint": 48.0})
        assert ok is True
        assert login_calls == 1
        assert client_a._token.access_token == "tok-new"
        # Sibling entry adopted the token via EVT_TOKEN_UPDATED without logging in again
        assert client_b._token.access_token == "tok-new"
    finally:
        await client_a.close()
        await client_b.close()


async def test_sibling_token_adoption_skips_redundant_login() -> None:
    hass = HomeAssistant()
    stale = Token("app", "shared_user", "pw", "tok-old", "u1")
    fresh = Token("app", "shared_user", "pw", "tok-new", "u1")
    client = VaillantClient(hass, stale, "dev-1")

    login_mock = AsyncMock(return_value=fresh)
    client._api_client.login = login_mock  # type: ignore[method-assign]

    try:
        # Simulate another entry refreshing and publishing the newer token first
        client._token_refresh().token = fresh
        async_dispatcher_send(hass, EVT_TOKEN_UPDATED.format("shared_user"), fresh)

        await client._get_token(failed_token=stale)
        assert login_mock.await_count == 0
        assert client._token.access_token == "tok-new"
    finally:
        await client.close()
