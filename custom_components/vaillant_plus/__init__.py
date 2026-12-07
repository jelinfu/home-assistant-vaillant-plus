"""The Vaillant Plus integration."""
from __future__ import annotations

import asyncio
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.typing import ConfigType

from .api import Token
from .client import VaillantClient
from .const import (
    API_CLIENT,
    CONF_DID,
    CONF_TOKEN,
    DISPATCHERS,
    DOMAIN,
    EVT_TOKEN_UPDATED,
)

PLATFORMS: list[Platform] = [
    Platform.CLIMATE,
    Platform.BINARY_SENSOR,
    Platform.SENSOR,
    Platform.WATER_HEATER,
    Platform.NUMBER,
    Platform.SWITCH,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_LOGGER = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the Vaillant Plus component."""
    hass.data.setdefault(
        DOMAIN,
        {API_CLIENT: {}, DISPATCHERS: {}},
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Vaillant Plus from a config entry."""
    hass.data.setdefault(DOMAIN, {API_CLIENT: {}, DISPATCHERS: {}})

    token = Token.deserialize(entry.data.get(CONF_TOKEN))
    device_id = entry.data.get(CONF_DID)
    client = VaillantClient(hass, token, device_id)

    async def close_client(_: object) -> None:
        await client.close()

    hass.data[DOMAIN][API_CLIENT][entry.entry_id] = client

    @callback
    def on_token_update(token_new: Token) -> None:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_TOKEN: token_new.serialize()}
        )

    unsub = async_dispatcher_connect(
        hass,
        EVT_TOKEN_UPDATED.format(token.username),
        on_token_update,
    )

    hass.data[DOMAIN][DISPATCHERS].setdefault(device_id, [])
    hass.data[DOMAIN][DISPATCHERS][device_id].append(unsub)

    unsub_stop = hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, close_client)
    hass.data[DOMAIN][DISPATCHERS][device_id].append(unsub_stop)

    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        await client.close()
        raise

    if hasattr(entry, "async_create_background_task"):
        task = entry.async_create_background_task(
            hass, client.start(), name=f"vaillant_plus_{device_id}"
        )
    else:
        task = hass.loop.create_task(client.start())
    hass.data[DOMAIN][DISPATCHERS][device_id].append(task)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        api_clients = hass.data.get(DOMAIN, {}).get(API_CLIENT, {})
        client = api_clients.pop(entry.entry_id, None)
        if client is not None:
            try:
                await client.close()
            except Exception:  # pylint: disable=broad-except
                pass

    device_id = entry.data.get(CONF_DID)
    dispatchers = hass.data.get(DOMAIN, {}).get(DISPATCHERS, {}).pop(device_id, [])
    for unsub_or_task in dispatchers:
        if isinstance(unsub_or_task, asyncio.Task):
            unsub_or_task.cancel()
        else:
            unsub_or_task()

    return unload_ok
