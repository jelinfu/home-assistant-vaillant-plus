"""Tests for the vendored and hardened Vaillant CN API and WebSocket layer."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import aiohttp
from aiohttp import ClientError, ClientTimeout
import pytest

from custom_components.vaillant_plus.api import (
    Device,
    InvalidAuthError,
    InvalidCredentialsError,
    RequestError,
    Token,
    TransientRequestError,
    VaillantApiClient,
    VaillantWebsocketClient,
    WebsocketServerClosedConnectionError,
)
from custom_components.vaillant_plus.api.const import STATE_DISCONNECTED


class _FakeResponse:
    def __init__(self, status: int, json_body: Any = None, text_body: str = "") -> None:
        self.status = status
        self._json_body = json_body
        self._text_body = text_body

    async def json(self, content_type: Any = None) -> Any:
        if isinstance(self._json_body, Exception):
            raise self._json_body
        return self._json_body

    async def text(self) -> str:
        return self._text_body

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None


class _FakeSession:
    def __init__(self, outcome: Any) -> None:
        self.closed = False
        self.outcome = outcome
        self.calls: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> Any:
        self.calls.append({"method": method, "url": url, "kwargs": kwargs})
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


class _FakeWSMessage:
    def __init__(self, msg_type: aiohttp.WSMsgType, data: Any = None) -> None:
        self.type = msg_type
        self.data = data

    def json(self) -> Any:
        import json
        if isinstance(self.data, str):
            return json.loads(self.data)
        return self.data


class _FakeWS:
    def __init__(self, messages: list[_FakeWSMessage], *, raise_on_iter: Exception | None = None) -> None:
        self._messages = list(messages)
        self._raise_on_iter = raise_on_iter
        self.closed = False
        self.sent: list[dict[str, Any]] = []
        self.close_called = False

    async def send_json(self, payload: dict[str, Any]) -> None:
        self.sent.append(payload)

    async def close(self) -> None:
        self.closed = True
        self.close_called = True

    def exception(self) -> Exception | None:
        return RuntimeError("boom")

    def __aiter__(self) -> _FakeWS:
        return self

    async def __anext__(self) -> _FakeWSMessage:
        if self._messages:
            return self._messages.pop(0)
        if self._raise_on_iter is not None:
            raise self._raise_on_iter
        raise StopAsyncIteration

    async def __aenter__(self) -> _FakeWS:
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None


class _FakeWSSession:
    def __init__(self, ws: _FakeWS) -> None:
        self.closed = False
        self.ws = ws
        self.ws_connect_kwargs: dict[str, Any] = {}

    def ws_connect(self, url: str, **kwargs: Any) -> _FakeWS:
        self.ws_connect_kwargs = {"url": url, **kwargs}
        return self.ws


def _sample_device() -> Device:
    return Device(
        id="dev-1",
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


async def test_api_explicit_timeout_and_debug_logging(caplog: pytest.LogCaptureFixture) -> None:
    session = _FakeSession(_FakeResponse(200, {"code": 200, "data": []}))
    logger = logging.getLogger("test_vaillant_api_debug")
    logger.setLevel(logging.DEBUG)
    client = VaillantApiClient(session=session, logger=logger, request_timeout=15)
    client.update_token(Token("app", "user1", "secret123", "tok-abc", "u1"))

    with caplog.at_level(logging.DEBUG):
        devices = await client.get_device_list()

    assert devices == []
    assert len(session.calls) == 1
    timeout = session.calls[0]["kwargs"]["timeout"]
    assert isinstance(timeout, ClientTimeout)
    assert timeout.total == 15
    assert "secret123" not in caplog.text
    assert "tok-abc" not in caplog.text


@pytest.mark.parametrize("status", [401, 424])
async def test_api_auth_error_statuses(status: int) -> None:
    session = _FakeSession(_FakeResponse(status, text_body="unauthorized"))
    client = VaillantApiClient(session=session)
    with pytest.raises(InvalidAuthError):
        await client.get_device_list()


async def test_api_code_9006_raises_invalid_auth() -> None:
    session = _FakeSession(_FakeResponse(200, {"code": 9006, "msg": "token 过期"}))
    client = VaillantApiClient(session=session)
    with pytest.raises(InvalidAuthError):
        await client.control_device("dev-1", {"Flow_Temperature_Setpoint": 50.0})


@pytest.mark.parametrize("status", [429, 500, 502, 503])
async def test_api_transient_http_statuses(status: int) -> None:
    session = _FakeSession(_FakeResponse(status, text_body="busy"))
    client = VaillantApiClient(session=session)
    with pytest.raises(TransientRequestError):
        await client.control_device("dev-1", {"Flow_Temperature_Setpoint": 50.0})


async def test_api_400_is_not_misclassified_as_invalid_auth() -> None:
    session = _FakeSession(_FakeResponse(400, text_body="bad parameter"))
    client = VaillantApiClient(session=session)
    with pytest.raises(RequestError) as exc_info:
        await client.control_device("dev-1", {"Flow_Temperature_Setpoint": 50.0})
    assert not isinstance(exc_info.value, InvalidAuthError)
    assert not isinstance(exc_info.value, TransientRequestError)


@pytest.mark.parametrize("err", [asyncio.TimeoutError(), ClientError("reset")])
async def test_api_network_errors_are_transient(err: Exception) -> None:
    session = _FakeSession(err)
    client = VaillantApiClient(session=session)
    with pytest.raises(TransientRequestError):
        await client.get_device_list()


async def test_api_login_missing_fields_raises_invalid_credentials() -> None:
    session = _FakeSession(_FakeResponse(200, {"code": 500, "msg": "bad login"}))
    client = VaillantApiClient(session=session)
    with pytest.raises(InvalidCredentialsError):
        await client.login("user", "wrong")


async def test_websocket_receive_timeout_triggers_disconnect_and_cancels_heartbeat() -> None:
    sub_msg = _FakeWSMessage(
        aiohttp.WSMsgType.TEXT,
        {"type": "2", "did": "dev-1", "data": {"Flow_temperature": 45.0}},
    )
    fake_ws = _FakeWS([sub_msg], raise_on_iter=asyncio.TimeoutError())
    ws_session = _FakeWSSession(fake_ws)
    token = Token("app", "user", "pw", "tok", "uid")
    device = _sample_device()

    ws_client = VaillantWebsocketClient(
        token=token,
        device=device,
        session=ws_session,  # type: ignore[arg-type]
        heartbeat_interval=0.02,
        receive_timeout=45.0,
    )

    subscribed: list[dict[str, Any]] = []
    disconnected: list[str] = []
    ws_client.on_subscribe(lambda d: subscribed.append(d))
    ws_client.on_disconnect(lambda reason: disconnected.append(reason))

    with pytest.raises(WebsocketServerClosedConnectionError):
        await ws_client.connect()

    assert ws_session.ws_connect_kwargs["receive_timeout"] == 45.0
    assert "verify_ssl" not in ws_session.ws_connect_kwargs
    assert subscribed == [{"Flow_temperature": 45.0}]
    assert len(disconnected) == 1
    assert "timeout" in disconnected[0]
    assert ws_client.state == STATE_DISCONNECTED
    assert ws_client._heartbeat_task is None
    assert fake_ws.close_called is True


async def test_websocket_graceful_close_sends_heartbeat_and_emits_disconnect() -> None:
    sub_msg = _FakeWSMessage(
        aiohttp.WSMsgType.TEXT,
        {"type": "2", "did": "dev-1", "data": {"Flow_temperature": 46.5}},
    )
    close_msg = _FakeWSMessage(aiohttp.WSMsgType.CLOSE, 1000)

    class _DelayedCloseWS(_FakeWS):
        async def __anext__(self) -> _FakeWSMessage:
            if len(self._messages) == 1 and self._messages[0].type == aiohttp.WSMsgType.CLOSE:
                await asyncio.sleep(0.05)
            return await super().__anext__()

    fake_ws = _DelayedCloseWS([sub_msg, close_msg])
    ws_session = _FakeWSSession(fake_ws)
    ws_client = VaillantWebsocketClient(
        token=Token("app", "user", "pw", "tok", "uid"),
        device=_sample_device(),
        session=ws_session,  # type: ignore[arg-type]
        heartbeat_interval=0.015,
        receive_timeout=45.0,
    )

    disconnected: list[str] = []
    ws_client.on_disconnect(lambda reason: disconnected.append(reason))

    await ws_client.connect()

    assert any(p == {"type": "ping"} for p in fake_ws.sent)
    assert len(disconnected) == 1
    assert ws_client.state == STATE_DISCONNECTED
    assert ws_client._heartbeat_task is None
