"""Hardened WebSocket client for Vaillant CN real-time device pushes."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
import inspect
import logging
from typing import Any

import aiohttp

from .const import (
    API_HOST,
    APP_KEY,
    DEFAULT_HEARTBEAT_INTERVAL,
    DEFAULT_RECEIVE_TIMEOUT,
    EVT_DEVICE_ATTR_UPDATE,
    LOGGER,
    STATE_CONNECTED,
    STATE_CONNECTING,
    STATE_DISCONNECTED,
    STATE_STOPPED,
    STATE_SUBSCRIBED,
)
from .errors import (
    InvalidAuthError,
    InvalidTokenError,
    WebsocketServerClosedConnectionError,
)
from .model import Device, Token


async def _maybe_await(result: Any) -> None:
    if inspect.isawaitable(result):
        await result


class VaillantWebsocketClient:  # pylint: disable=too-many-instance-attributes
    """WebSocket client with periodic heartbeat, receive timeout, and clean teardown."""

    def __init__(
        self,
        token: Token,
        device: Device,
        *,
        application_key: str = APP_KEY,
        api_host: str = API_HOST,
        port: int | None = None,
        logger: logging.Logger = LOGGER,
        session: aiohttp.ClientSession | None = None,
        use_ssl: bool = True,
        verify_ssl: bool = True,
        heartbeat_interval: float = DEFAULT_HEARTBEAT_INTERVAL,
        receive_timeout: float = DEFAULT_RECEIVE_TIMEOUT,
    ) -> None:
        """Initialize the WebSocket client."""
        self._external_session = session is not None
        self._session: aiohttp.ClientSession = session or aiohttp.ClientSession()
        self._use_ssl = use_ssl
        self._verify_ssl = verify_ssl
        self._token = token
        self._device = device
        self._application_key = application_key

        self._async_on_subscribe_handler: Callable[[dict[str, Any]], Awaitable[None]] | None = None
        self._async_on_update_handler: Callable[..., Awaitable[None]] | None = None
        self._async_on_disconnect_handler: Callable[[str], Awaitable[None]] | None = None
        self._on_subscribe_handler: Callable[[dict[str, Any]], None] | None = None
        self._on_update_handler: Callable[..., None] | None = None
        self._on_disconnect_handler: Callable[[str], None] | None = None

        self._logger = logger
        self._state: str | None = None
        self._ws_client: aiohttp.ClientWebSocketResponse | None = None
        self._heartbeat_task: asyncio.Task[None] | None = None
        self._heartbeat_interval = heartbeat_interval
        self._receive_timeout = receive_timeout

        endpoint = api_host.removeprefix("https://").removeprefix("http://")
        scheme = "wss" if self._use_ssl else "ws"
        self._endpoint = f"{scheme}://{endpoint}"
        if port is not None:
            self._endpoint = f"{self._endpoint}:{port}"

    @property
    def state(self) -> str | None:
        """Return the current WebSocket client state."""
        return self._state

    async def _emit_disconnect(self, reason: str) -> None:
        if self._async_on_disconnect_handler is not None:
            await self._async_on_disconnect_handler(reason)
        elif self._on_disconnect_handler is not None:
            await _maybe_await(self._on_disconnect_handler(reason))

    async def _heartbeat_loop(self, ws_client: aiohttp.ClientWebSocketResponse) -> None:
        """Send periodic JSON pings while the WebSocket remains open."""
        try:
            while self._state != STATE_STOPPED and not ws_client.closed:
                await asyncio.sleep(self._heartbeat_interval)
                if self._state == STATE_STOPPED or ws_client.closed:
                    break
                await ws_client.send_json({"type": "ping"})
                self._logger.debug("Sent WebSocket ping for device %s", self._device.id)
        except asyncio.CancelledError:
            raise
        except Exception as err:  # pylint: disable=broad-except
            self._logger.debug("Heartbeat loop stopped for %s: %s", self._device.id, err)

    async def connect(self) -> None:
        """Connect to WebSocket server, subscribe, and listen until closed or timed out."""
        self._state = STATE_CONNECTING
        disconnect_reason = "connection closed"
        ws_connect_kwargs: dict[str, Any] = {
            "headers": {"Authorization": f"Bearer {self._token.access_token}"},
            "receive_timeout": self._receive_timeout,
        }
        if not self._verify_ssl:
            ws_connect_kwargs["ssl"] = False

        try:
            async with self._session.ws_connect(
                f"{self._endpoint}/monitor/ws/app",
                **ws_connect_kwargs,
            ) as ws_client:
                self._ws_client = ws_client

                await ws_client.send_json(
                    {
                        "type": "msg",
                        "productKey": self._device.product_key,
                        "mac": self._device.mac,
                        "did": self._device.id,
                    }
                )

                self._state = STATE_CONNECTED
                self._heartbeat_task = asyncio.create_task(self._heartbeat_loop(ws_client))

                async for message in ws_client:
                    if self._state == STATE_STOPPED:
                        disconnect_reason = "stopped"
                        break

                    if message.type == aiohttp.WSMsgType.TEXT:
                        try:
                            msg: dict[str, Any] = message.json()
                        except ValueError:
                            self._logger.warning("Ignoring non-JSON WS message: %s", message.data)
                            continue

                        if not isinstance(msg, dict):
                            continue

                        msg_type = msg.get("type", "")
                        data = msg.get("data", {})

                        if msg_type == "2":
                            device_id = msg.get("did")
                            if device_id == self._device.id and isinstance(data, dict):
                                self._logger.debug(
                                    "Recv attrs for device %s => %s", device_id, data
                                )
                                if self._state != STATE_SUBSCRIBED:
                                    if self._async_on_subscribe_handler is not None:
                                        await self._async_on_subscribe_handler(data)
                                    elif self._on_subscribe_handler is not None:
                                        self._on_subscribe_handler(data)
                                    self._state = STATE_SUBSCRIBED

                                if self._async_on_update_handler is not None:
                                    await self._async_on_update_handler(
                                        EVT_DEVICE_ATTR_UPDATE, {"data": data}
                                    )
                                elif self._on_update_handler is not None:
                                    self._on_update_handler(
                                        EVT_DEVICE_ATTR_UPDATE, {"data": data}
                                    )
                        elif msg_type == "pong":
                            self._logger.debug("Received WebSocket pong for %s", self._device.id)
                        else:
                            self._logger.debug("Unhandled WS message: %s", msg)
                    elif message.type in (
                        aiohttp.WSMsgType.CLOSE,
                        aiohttp.WSMsgType.CLOSED,
                        aiohttp.WSMsgType.CLOSING,
                    ):
                        disconnect_reason = f"server closed ({message.data})"
                        self._logger.info(
                            "WebSocket closed for %s: %s", self._device.id, disconnect_reason
                        )
                        break
                    elif message.type == aiohttp.WSMsgType.ERROR:
                        err = ws_client.exception()
                        disconnect_reason = f"ws error ({err})"
                        self._logger.warning(
                            "WebSocket error for %s: %s", self._device.id, err
                        )
                        break

        except InvalidTokenError as error:
            self._state = STATE_STOPPED
            disconnect_reason = f"invalid token ({error})"
            self._logger.warning("Websocket server auth failed: %s", error)
            raise InvalidAuthError from error
        except aiohttp.ClientResponseError as error:
            disconnect_reason = f"http {error.status}"
            if error.status in (401, 424):
                self._logger.error("Credentials rejected: %s", error)
                raise InvalidAuthError from error
            self._logger.error("Unexpected response received: %s", error)
            raise WebsocketServerClosedConnectionError(disconnect_reason) from error
        except asyncio.TimeoutError as error:
            disconnect_reason = "receive timeout (no pong or data)"
            self._logger.warning(
                "WebSocket receive timeout for %s after %ss; reconnecting",
                self._device.id,
                self._receive_timeout,
            )
            raise WebsocketServerClosedConnectionError(disconnect_reason) from error
        except (aiohttp.ClientConnectionError, WebsocketServerClosedConnectionError) as error:
            disconnect_reason = str(error) or "connection error"
            self._logger.warning("WebSocket connection lost for %s: %s", self._device.id, error)
            raise WebsocketServerClosedConnectionError(disconnect_reason) from error
        except asyncio.CancelledError:
            disconnect_reason = "cancelled"
            raise
        except Exception as error:  # pylint: disable=broad-except
            disconnect_reason = str(error) or type(error).__name__
            self._logger.exception("Unexpected WS exception for %s: %s", self._device.id, error)
            raise WebsocketServerClosedConnectionError(disconnect_reason) from error
        finally:
            if self._heartbeat_task is not None:
                self._heartbeat_task.cancel()
                with suppress(asyncio.CancelledError):
                    await self._heartbeat_task
                self._heartbeat_task = None

            if self._ws_client is not None:
                if not self._ws_client.closed:
                    with suppress(Exception):
                        await self._ws_client.close()
                self._ws_client = None

            if self._state != STATE_STOPPED:
                self._state = STATE_DISCONNECTED
                await self._emit_disconnect(disconnect_reason)

    async def close(self) -> None:
        """Close the listening WebSocket and cancel heartbeat."""
        self._state = STATE_STOPPED
        if self._heartbeat_task is not None:
            self._heartbeat_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._heartbeat_task
            self._heartbeat_task = None

        if self._ws_client is not None:
            with suppress(Exception):
                await self._ws_client.close()
            self._ws_client = None

        if not self._external_session and not self._session.closed:
            with suppress(Exception):
                await self._session.close()

    async def ping(self) -> None:
        """Send a single ping frame if WebSocket is open."""
        if self._ws_client is not None and not self._ws_client.closed:
            await self._ws_client.send_json({"type": "ping"})
        else:
            self._logger.debug("Cannot send ping: WebSocket not open")

    def async_on_subscribe(self, handler: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        self._async_on_subscribe_handler = handler

    def async_on_update(self, handler: Callable[..., Awaitable[None]]) -> None:
        self._async_on_update_handler = handler

    def async_on_disconnect(self, handler: Callable[[str], Awaitable[None]]) -> None:
        self._async_on_disconnect_handler = handler

    def on_subscribe(self, handler: Callable[[dict[str, Any]], None]) -> None:
        self._on_subscribe_handler = handler

    def on_update(self, handler: Callable[..., None]) -> None:
        self._on_update_handler = handler

    def on_disconnect(self, handler: Callable[[str], None]) -> None:
        self._on_disconnect_handler = handler
