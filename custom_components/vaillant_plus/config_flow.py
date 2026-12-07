"""Config flow for Vaillant Plus integration."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from aiohttp import ClientError
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResult
import voluptuous as vol

from .api import (
    Device,
    InvalidAuthError,
    InvalidCredentialsError,
    RequestError,
    Token,
    VaillantApiClient,
)
from .const import (
    CONF_DID,
    CONF_PASSWORD,
    CONF_TOKEN,
    CONF_USERNAME,
    DOMAIN,
)
from .utils import get_aiohttp_session

_LOGGER = logging.getLogger(__name__)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
    }
)


class VaillantPlusConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Vaillant Plus."""

    VERSION = 1

    def __init__(self) -> None:
        self._cloud_token: Token | None = None
        self._cloud_device_info: Device | None = None
        self._cloud_devices: dict[str, Device] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial login step."""
        if user_input is None:
            return self.async_show_form(
                step_id="user", data_schema=STEP_USER_DATA_SCHEMA
            )

        errors: dict[str, str] = {}
        client = VaillantApiClient(session=get_aiohttp_session(self.hass))

        try:
            user_info = await client.login(
                user_input[CONF_USERNAME], user_input[CONF_PASSWORD]
            )
        except (InvalidCredentialsError, InvalidAuthError):
            errors["base"] = "invalid_auth"
        except (RequestError, ClientError, asyncio.TimeoutError):
            _LOGGER.exception("Cannot reach the Vaillant cloud")
            errors["base"] = "cannot_connect"
        except Exception:  # pylint: disable=broad-except
            _LOGGER.exception("Unexpected exception")
            errors["base"] = "unknown"
        else:
            self._cloud_token = user_info

            try:
                device_list = await client.get_device_list()
            except (InvalidCredentialsError, InvalidAuthError):
                errors["base"] = "invalid_auth"
            except (RequestError, ClientError, asyncio.TimeoutError):
                _LOGGER.exception("Cannot reach the Vaillant cloud")
                errors["base"] = "cannot_connect"
            except (TypeError, KeyError, IndexError, AttributeError):
                _LOGGER.exception(
                    "Failed to read the device list; unsupported device may exist"
                )
                errors["base"] = "unsupported_device"
            except Exception:  # pylint: disable=broad-except
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"
            else:
                if len(device_list) == 0:
                    errors["base"] = "no_devices"
                else:
                    for device_info in device_list:
                        self._cloud_devices[device_info.id] = device_info
                    return await self.async_step_select()

        return self.async_show_form(
            step_id="user", data_schema=STEP_USER_DATA_SCHEMA, errors=errors
        )

    async def async_step_select(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle selecting one of the bound cloud devices."""
        errors: dict[str, str] = {}
        if user_input is not None:
            cloud_device = self._cloud_devices[user_input["select_device"]]
            self._cloud_device_info = cloud_device

            unique_id = cloud_device.id
            existing_entry = await self.async_set_unique_id(
                unique_id, raise_on_progress=False
            )

            assert self._cloud_token is not None
            if existing_entry:
                data = existing_entry.data.copy()
                data[CONF_DID] = unique_id
                data[CONF_TOKEN] = self._cloud_token.serialize()

                if self.hass.config_entries.async_update_entry(
                    existing_entry, data=data
                ):
                    await self.hass.config_entries.async_reload(existing_entry.entry_id)
                return self.async_abort(reason="reauth_successful")

            return self.async_create_entry(
                title=_device_title(cloud_device),
                data={
                    CONF_DID: unique_id,
                    CONF_TOKEN: self._cloud_token.serialize(),
                },
            )

        configured = self._async_current_ids()
        options = {
            device_id: _device_label(device, device_id in configured)
            for device_id, device in self._cloud_devices.items()
        }
        default = next(
            (device_id for device_id in options if device_id not in configured),
            next(iter(options)),
        )
        select_schema = vol.Schema(
            {vol.Required("select_device", default=default): vol.In(options)}
        )

        return self.async_show_form(
            step_id="select", data_schema=select_schema, errors=errors
        )


def _device_title(device: Device) -> str:
    alias = device.dev_alias
    product_name = device.product_name or ""
    if alias and alias != product_name:
        return f"{alias} ({product_name})" if product_name else alias
    return product_name or device.id


def _device_label(device: Device, configured: bool) -> str:
    label = f"{_device_title(device)} - {device.id}"
    if configured:
        label += " ✓"
    return label
