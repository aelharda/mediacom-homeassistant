"""Diagnostics support for the Mediacom integration."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from . import MediacomConfigEntry
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_ACCOUNT_NUMBER,
    CONF_REFRESH_TOKEN,
)

TO_REDACT: set[str] = {
    CONF_ACCESS_TOKEN,
    CONF_ACCOUNT_NUMBER,
    CONF_PASSWORD,
    CONF_REFRESH_TOKEN,
    CONF_USERNAME,
    "account_number",
    "address",
    "city",
    "email",
    "headend",
    "master_headend",
    "node_10g_name",
    "phone",
    "state",
    "zip_code",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: MediacomConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics for a Mediacom config entry with PII redacted."""
    coordinator = entry.runtime_data
    snapshot_dict: dict[str, Any] | None = None
    if coordinator.data is not None:
        snapshot_dict = asdict(coordinator.data)

    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "last_update_success": coordinator.last_update_success,
        "snapshot": async_redact_data(snapshot_dict, TO_REDACT)
        if snapshot_dict is not None
        else None,
    }
