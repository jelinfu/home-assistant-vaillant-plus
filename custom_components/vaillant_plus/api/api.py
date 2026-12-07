"""Hardened HTTP API client to interact with the Vaillant CN cloud."""
from __future__ import annotations

import asyncio
import logging
from typing import Any, cast

from aiohttp import ClientSession, ClientTimeout, FormData
from aiohttp.client_exceptions import ClientError

from .const import (
    API_HOST,
    APP_AUTH,
    APP_KEY,
    DEFAULT_REQUEST_TIMEOUT,
    DEFAULT_USER_AGENT,
    LOGGER,
)
from .errors import (
    InvalidAuthError,
    InvalidCredentialsError,
    RequestError,
    TransientRequestError,
)
from .model import Device, Token

DEFAULT_LIMIT = 288
DEFAULT_TIMEOUT = DEFAULT_REQUEST_TIMEOUT


class VaillantApiClient:
    """Define the hardened Vaillant CN HTTP API client."""

    def __init__(
        self,
        *,
        app_key: str = APP_KEY,
        app_auth: str = APP_AUTH,
        user_agent: str = DEFAULT_USER_AGENT,
        logger: logging.Logger = LOGGER,
        session: ClientSession | None = None,
        request_timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        """Initialize the API client."""
        self._application_key: str = app_key
        self._application_auth: str = app_auth
        self._access_token: str = ""
        self._user_agent: str = user_agent
        self._logger = logger
        self._session: ClientSession | None = session
        self._request_timeout = request_timeout

    def _new_session(self) -> ClientSession:
        return ClientSession(
            timeout=ClientTimeout(total=self._request_timeout),
            raise_for_status=False,
        )

    async def _request(
        self, method: str, url: str, **kwargs: Any
    ) -> dict[str, Any]:
        """Make an HTTP request against the Vaillant cloud API."""
        kwargs.setdefault("params", {})
        headers = dict(kwargs.get("headers") or {})
        headers["appkey"] = self._application_key
        headers["User-Agent"] = self._user_agent
        if "Authorization" not in headers and self._access_token != "":
            headers["Authorization"] = f"Bearer {self._access_token}"
        kwargs["headers"] = headers
        kwargs.setdefault("timeout", ClientTimeout(total=self._request_timeout))

        use_running_session = bool(self._session and not self._session.closed)
        session = self._session if use_running_session else self._new_session()
        assert session is not None

        self._logger.debug("Request %s %s (params=%s)", method.upper(), url, kwargs.get("params"))

        try:
            async with session.request(method, f"{API_HOST}/{url}", **kwargs) as resp:
                if resp.status in (401, 424):
                    body = await resp.text()
                    self._logger.warning(
                        "Auth rejected for %s. Status: %s. Content: %s",
                        url,
                        resp.status,
                        body,
                    )
                    raise InvalidAuthError(f"HTTP {resp.status}")

                if resp.status == 429 or resp.status >= 500:
                    body = await resp.text()
                    self._logger.warning(
                        "Transient cloud error for %s. Status: %s. Content: %s",
                        url,
                        resp.status,
                        body,
                    )
                    raise TransientRequestError(f"HTTP {resp.status} from {url}")

                if 400 <= resp.status < 500:
                    body = await resp.text()
                    self._logger.error(
                        "Client request error for %s. Status: %s. Content: %s",
                        url,
                        resp.status,
                        body,
                    )
                    raise RequestError(f"HTTP {resp.status} from {url}")

                if resp.status != 200:
                    body = await resp.text()
                    self._logger.error(
                        "Unexpected status for %s. Status: %s. Content: %s",
                        url,
                        resp.status,
                        body,
                    )
                    raise RequestError(f"Unexpected HTTP {resp.status} from {url}")

                try:
                    data = await resp.json(content_type=None)
                except ValueError as err:
                    raise TransientRequestError(
                        f"Invalid JSON response from {url}: {err}"
                    ) from err

                if isinstance(data, dict) and data.get("code") == 9006:
                    self._logger.warning("Token expired for %s: %s", url, data.get("msg"))
                    raise InvalidAuthError(str(data.get("msg") or "Token expired"))
        except asyncio.TimeoutError as err:
            raise TransientRequestError(f"Timeout requesting {url}") from err
        except ClientError as err:
            raise TransientRequestError(f"Error requesting data from {url}: {err}") from err
        finally:
            if not use_running_session:
                await session.close()

        self._logger.debug("Received data for %s", url)
        return cast(dict[str, Any], data if isinstance(data, dict) else {})

    def update_token(self, token: Token) -> None:
        """Update access token."""
        self._access_token = token.access_token

    async def login(self, username: str, password: str) -> Token:
        """Login to get uid and access token."""
        data = {
            "appkey": self._application_key,
            "scope": "server",
            "username": username,
            "password": password,
        }
        headers = {
            "Authorization": f"Basic {self._application_auth}",
        }
        resp = await self._request(
            "post",
            "auth/oauth/token?grant_type=password",
            data=FormData(data),
            headers=headers,
        )
        if not isinstance(resp, dict) or resp.get("code") != 200 or not resp.get("access_token"):
            raise InvalidCredentialsError

        token = Token(
            app_id=self._application_key,
            username=username,
            password=password,
            access_token=str(resp["access_token"]),
            uid=str(resp.get("user_id", "")),
        )
        self.update_token(token)
        return token

    async def get_device_list(self) -> list[Device]:
        """Get device list across all homes and shared devices."""
        resp = await self._request(
            "get",
            f"app/device/getBindList?appKey={self._application_key}&version=1.0",
        )
        if resp.get("code") != 200:
            raise RequestError(f"getBindList failed with code={resp.get('code')}")

        data = resp.get("data") or []
        if len(data) == 0:
            return []

        devices: list[Device] = []
        seen: set[str] = set()
        for home in data:
            if not isinstance(home, dict):
                continue
            for key in ("allBindList", "shareBindList"):
                for entry in home.get(key) or []:
                    if not isinstance(entry, dict):
                        continue
                    device_id = entry.get("did")
                    if device_id is None or device_id in seen:
                        continue
                    seen.add(device_id)
                    devices.append(self._parse_device(entry))

        return devices

    def _parse_device(self, d: dict[str, Any]) -> Device:
        """Build a Device from one entry of the bind list."""
        model_info = d.get("modelInfo") or {}
        if not model_info:
            self._logger.debug("Device %s has no model information: %s", d.get("did"), d)

        return Device(
            id=d.get("did"),
            mac=d.get("mac"),
            product_key=d.get("productKey"),
            product_id=d.get("productId"),
            product_name=d.get("productName"),
            product_verbose_name=d.get("verboseName"),
            is_online=d.get("isOnline") == 1,
            is_manager=d.get("isManger") == 1,
            group_id=d.get("groupId"),
            sno=d.get("sno"),
            create_time=d.get("ctime"),
            last_offline_time=d.get("lastOfflineTime") or "",
            model_alias=model_info.get("aliasName") or "",
            model=model_info.get("model") or "",
            dev_alias=d.get("devAlias") or "",
            serial_number=d.get("serialNumber") or "",
            services_count=d.get("servicesCount") or 0,
            platform=d.get("platform"),
            device_sn=d.get("deviceSn") or "",
            sub_product_key=d.get("subProductKey") or "",
        )

    async def control_device(self, device_id: str, attrs: dict[str, Any]) -> None:
        """Send control attributes to a bound device."""
        resp = await self._request(
            "post",
            f"app/device/control/{device_id}",
            json={
                "appKey": self._application_key,
                "data": {"attrs": attrs},
                "version": "1.0",
            },
        )
        code = resp.get("code")
        if code == 9006:
            raise InvalidAuthError(str(resp.get("msg") or "Token expired"))
        if code != 200:
            raise RequestError(f"Control failed (code={code}): {resp.get('msg') or resp}")
