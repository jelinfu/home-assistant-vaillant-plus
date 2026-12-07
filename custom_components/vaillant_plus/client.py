"""Resilient Vaillant Plus cloud client with real WS health tracking and retries."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
from typing import Any, Callable

import aiohttp
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)

from .api import (
    Device,
    EVT_DEVICE_ATTR_UPDATE,
    InvalidAuthError,
    RequestError,
    Token,
    TransientRequestError,
    VaillantApiClient,
    VaillantWebsocketClient,
)
from .const import (
    CONTROL_MAX_RETRIES,
    CONTROL_RETRY_BASE_DELAY,
    DISCONNECT_GRACE_SECONDS,
    EVT_CONNECTION_STATE,
    EVT_DEVICE_CONNECTED,
    EVT_DEVICE_UPDATED,
    EVT_TOKEN_UPDATED,
)
from .utils import get_aiohttp_session

_LOGGER = logging.getLogger(__name__)

# hass.data key for the per-account login state shared by config entries.
TOKEN_REFRESH = "vaillant_plus_token_refresh"


class _TokenRefresh:
    """Serialises logins for one account and remembers the newest token."""

    def __init__(self, token: Token) -> None:
        self.lock = asyncio.Lock()
        self.token = token


class VaillantClient:  # pylint: disable=too-many-instance-attributes
    """API client for communicating with the Vaillant cloud."""

    def __init__(
        self,
        hass: HomeAssistant,
        token: Token,
        device_id: str,
        *,
        grace_seconds: float = DISCONNECT_GRACE_SECONDS,
        retry_base_delay: float = CONTROL_RETRY_BASE_DELAY,
        heartbeat_interval: float = 15.0,
        receive_timeout: float = 45.0,
    ) -> None:
        self._hass = hass
        self._device_id = device_id
        self._device_attrs: dict[str, Any] = {}
        self._device: Device | None = None
        self._token = token

        self._grace_seconds = grace_seconds
        self._retry_base_delay = retry_base_delay
        self._heartbeat_interval = heartbeat_interval
        self._receive_timeout = receive_timeout

        self._api_client = VaillantApiClient(session=get_aiohttp_session(self._hass))
        self._api_client.update_token(token)

        self._websocket_client: VaillantWebsocketClient | None = None
        self._sleep_task: asyncio.Task[Any] | None = None
        self._grace_timer: asyncio.TimerHandle | None = None

        self._state = "INITED"
        self._ws_connected = False
        self._has_connected_once = False
        self._disconnected_since: datetime | None = None
        self._last_update_at: datetime | None = None
        self._reconnect_count = 0
        self._last_error: str | None = None

        self._unsub_token_update: Callable[[], None] | None = async_dispatcher_connect(
            self._hass,
            EVT_TOKEN_UPDATED.format(token.username),
            self._handle_token_update,
        )

    @callback
    def _handle_token_update(self, token_new: Token) -> None:
        """Adopt a token another config entry obtained for this account."""
        if Token.equals(self._token, token_new):
            return

        _LOGGER.debug("Adopting token refreshed by another config entry")
        self._token = token_new
        self._api_client.update_token(token_new)

    @property
    def device(self) -> Device | None:
        """Return the bound Device metadata."""
        return self._device

    @property
    def device_attrs(self) -> dict[str, Any]:
        """Return accumulated device attributes."""
        return self._device_attrs

    @property
    def ws_connected(self) -> bool:
        """Return True strictly when the WebSocket stream is actively subscribed."""
        return self._state != "CLOSED" and self._ws_connected

    @property
    def last_update_at(self) -> datetime | None:
        """Return UTC timestamp of the last received cloud payload."""
        return self._last_update_at

    @property
    def disconnected_since(self) -> datetime | None:
        """Return UTC timestamp when the current outage began, or None if connected."""
        return self._disconnected_since

    @property
    def reconnect_count(self) -> int:
        """Return total number of disconnect/reconnect episodes since startup."""
        return self._reconnect_count

    @property
    def last_error(self) -> str | None:
        """Return the last connection or control error description."""
        return self._last_error

    @property
    def is_connected(self) -> bool:
        """Return True if connected or within the brief reconnect grace period."""
        if self._state == "CLOSED" or self._device is None:
            return False
        if self._ws_connected:
            return True
        if self._disconnected_since is not None:
            elapsed = (datetime.now(timezone.utc) - self._disconnected_since).total_seconds()
            return elapsed < self._grace_seconds
        return False

    def _cancel_grace_timer(self) -> None:
        if self._grace_timer is not None:
            self._grace_timer.cancel()
            self._grace_timer = None

    def _emit_connection_state(self) -> None:
        async_dispatcher_send(
            self._hass,
            EVT_CONNECTION_STATE.format(self._device_id),
            {
                "ws_connected": self._ws_connected,
                "is_connected": self.is_connected,
                "last_error": self._last_error,
            },
        )

    @callback
    def _on_grace_expired(self) -> None:
        self._grace_timer = None
        if self._state == "CLOSED" or self._ws_connected:
            return
        _LOGGER.warning(
            "Vaillant device %s remained disconnected beyond %.0fs grace period; marking entities unavailable",
            self._device_id,
            self._grace_seconds,
        )
        self._emit_connection_state()

    @callback
    def _handle_ws_disconnect(self, reason: str) -> None:
        """Mark WebSocket disconnected and arm the availability grace timer."""
        if self._state == "CLOSED":
            return

        was_ws_connected = self._ws_connected
        self._ws_connected = False
        self._last_error = reason

        if was_ws_connected:
            self._reconnect_count += 1
            self._disconnected_since = datetime.now(timezone.utc)
            self._cancel_grace_timer()
            try:
                loop = asyncio.get_running_loop()
                self._grace_timer = loop.call_later(
                    self._grace_seconds, self._on_grace_expired
                )
            except RuntimeError:
                pass
        elif self._has_connected_once and self._disconnected_since is None:
            self._disconnected_since = datetime.now(timezone.utc)

        self._emit_connection_state()

    def _mark_ws_alive(self) -> None:
        was_disconnected = not self._ws_connected
        self._ws_connected = True
        self._has_connected_once = True
        self._disconnected_since = None
        self._last_error = None
        self._last_update_at = datetime.now(timezone.utc)
        self._cancel_grace_timer()
        if was_disconnected:
            self._emit_connection_state()

    async def _connect(self) -> None:
        device_list = await self._api_client.get_device_list()
        filtered_device_list = [device for device in device_list if device.id == self._device_id]
        if len(filtered_device_list) == 0:
            raise ShouldUpdateConfigEntry

        self._device = filtered_device_list[0]

        if self._websocket_client is not None:
            try:
                await self._websocket_client.close()
            except Exception:  # pylint: disable=broad-except
                pass

        @callback
        def device_connected(device_attrs: dict[str, Any]) -> None:
            self._device_attrs = device_attrs.copy()
            self._mark_ws_alive()
            async_dispatcher_send(
                self._hass,
                EVT_DEVICE_CONNECTED.format(self._device_id),
                device_attrs.copy(),
            )

        @callback
        def device_update(event: str, data: dict[str, Any]) -> None:
            if event == EVT_DEVICE_ATTR_UPDATE:
                device_attrs: dict[str, Any] = data.get("data", {})
                if len(device_attrs) > 0:
                    self._device_attrs.update(device_attrs)
                    self._mark_ws_alive()
                    async_dispatcher_send(
                        self._hass,
                        EVT_DEVICE_UPDATED.format(self._device_id),
                        device_attrs.copy(),
                    )

        @callback
        def device_disconnected(reason: str) -> None:
            self._handle_ws_disconnect(reason)

        self._websocket_client = VaillantWebsocketClient(
            token=self._token,
            device=self._device,
            session=get_aiohttp_session(self._hass),
            heartbeat_interval=self._heartbeat_interval,
            receive_timeout=self._receive_timeout,
        )
        self._websocket_client.on_subscribe(device_connected)
        self._websocket_client.on_update(device_update)
        self._websocket_client.on_disconnect(device_disconnected)

        await self._websocket_client.connect()

    def _token_refresh(self) -> _TokenRefresh:
        """Return the login state shared by this account's config entries."""
        accounts: dict[str, _TokenRefresh] = self._hass.data.setdefault(TOKEN_REFRESH, {})
        if self._token.username not in accounts:
            accounts[self._token.username] = _TokenRefresh(self._token)
        return accounts[self._token.username]

    async def _get_token(self, failed_token: Token | None = None) -> None:
        """Get a working token, logging in only if no sibling entry already refreshed it."""
        refresh = self._token_refresh()
        async with refresh.lock:
            if failed_token is not None and not Token.equals(refresh.token, failed_token):
                _LOGGER.debug("Token was refreshed by another config entry, adopting it")
                self._token = refresh.token
                self._api_client.update_token(refresh.token)
                return

            _LOGGER.info("Token expired, retrieving new token...")
            token_new = await self._api_client.login(
                self._token.username, self._token.password
            )
            refresh.token = token_new
            self._token = token_new
            self._api_client.update_token(token_new)

        async_dispatcher_send(
            self._hass, EVT_TOKEN_UPDATED.format(token_new.username), token_new
        )

    async def start(self) -> None:
        """Start persistent cloud connection loop with exponential backoff."""
        retry_delay = 5
        max_delay = 300
        while self._state != "CLOSED":
            token_in_use = self._token
            try:
                await self._connect()
                retry_delay = 5
            except InvalidAuthError as error:
                self._handle_ws_disconnect(f"auth expired: {error}")
                try:
                    await self._get_token(token_in_use)
                    retry_delay = 5
                except Exception as login_err:  # pylint: disable=broad-except
                    retry_delay = min(retry_delay * 2, max_delay)
                    self._last_error = f"token refresh failed: {login_err}"
                    _LOGGER.error(
                        "Failed to refresh the access token: %s, retrying in %ds",
                        login_err,
                        retry_delay,
                    )
            except ShouldUpdateConfigEntry:
                self._handle_ws_disconnect("device not found")
                _LOGGER.error("Device %s not found, config entry needs update", self._device_id)
                break
            except Exception as error:  # pylint: disable=broad-except
                self._handle_ws_disconnect(str(error) or type(error).__name__)
                _LOGGER.warning(
                    "Client connection loop interrupted: %s, retrying in %ds",
                    error,
                    retry_delay,
                )
                retry_delay = min(retry_delay * 2, max_delay)

            if self._state == "CLOSED":
                break

            self._sleep_task = asyncio.create_task(asyncio.sleep(retry_delay))
            try:
                await self._sleep_task
            except asyncio.CancelledError:
                break
            finally:
                self._sleep_task = None

    async def close(self) -> None:
        """Close connection to cloud and release timers/subscriptions."""
        self._state = "CLOSED"
        self._ws_connected = False
        self._cancel_grace_timer()

        if self._websocket_client is not None:
            try:
                await self._websocket_client.close()
            except Exception as error:  # pylint: disable=broad-except
                _LOGGER.exception("%s", error)
            self._websocket_client = None

        if self._sleep_task is not None:
            self._sleep_task.cancel()
            try:
                await self._sleep_task
            except asyncio.CancelledError:
                pass
            self._sleep_task = None

        if self._unsub_token_update is not None:
            self._unsub_token_update()
            self._unsub_token_update = None

    async def control_device(self, attrs: dict[str, Any]) -> bool:
        """Send command to control device with auth refresh and transient backoff retries."""
        for attempt in range(CONTROL_MAX_RETRIES):
            token_in_use = self._token
            try:
                await self._api_client.control_device(self._device_id, attrs)
                self._last_error = None
                return True
            except InvalidAuthError as err:
                self._last_error = f"auth error: {err}"
                _LOGGER.warning(
                    "Control device failed due to invalid token (attempt %d/%d)",
                    attempt + 1,
                    CONTROL_MAX_RETRIES,
                )
                try:
                    await self._get_token(token_in_use)
                except Exception as login_err:  # pylint: disable=broad-except
                    self._last_error = f"token refresh failed: {login_err}"
                    _LOGGER.error("Failed to refresh token during control: %s", login_err)
                    return False
                if attempt < CONTROL_MAX_RETRIES - 1 and attempt > 0:
                    await asyncio.sleep(self._retry_base_delay * attempt)
            except (TransientRequestError, aiohttp.ClientError, asyncio.TimeoutError) as err:
                self._last_error = str(err)
                _LOGGER.warning(
                    "Transient error sending command %s (attempt %d/%d): %s",
                    list(attrs),
                    attempt + 1,
                    CONTROL_MAX_RETRIES,
                    err,
                )
                if attempt < CONTROL_MAX_RETRIES - 1:
                    await asyncio.sleep(self._retry_base_delay * (2**attempt))
            except RequestError as err:
                self._last_error = str(err)
                _LOGGER.error("Non-retryable control error for %s: %s", list(attrs), err)
                return False

        return False


class ShouldUpdateConfigEntry(HomeAssistantError):
    """Error indicating the config entry should be reconfigured."""
