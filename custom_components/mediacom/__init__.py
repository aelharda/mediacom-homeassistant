"""The Mediacom integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import MediacomDataUpdateCoordinator

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.SENSOR,
]

type MediacomConfigEntry = ConfigEntry[MediacomDataUpdateCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: MediacomConfigEntry) -> bool:
    """Set up Mediacom from a config entry."""
    coordinator = MediacomDataUpdateCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MediacomConfigEntry) -> bool:
    """Unload a Mediacom config entry."""
    return await hass.config_entries.async_unload_entry_platforms(entry, PLATFORMS)
