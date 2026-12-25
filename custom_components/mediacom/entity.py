"""Base entity for the Mediacom integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_ACCOUNT_NUMBER, DOMAIN, MANUFACTURER, PORTAL_URL
from .coordinator import MediacomDataUpdateCoordinator


class MediacomEntity(CoordinatorEntity[MediacomDataUpdateCoordinator]):
    """Base class for all Mediacom entities."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MediacomDataUpdateCoordinator,
        entity_key: str,
    ) -> None:
        super().__init__(coordinator)
        account_number = str(
            coordinator.config_entry.data.get(CONF_ACCOUNT_NUMBER)
            or coordinator.config_entry.unique_id
            or coordinator.config_entry.entry_id
        )
        masked_suffix = (
            account_number[-4:] if len(account_number) >= 4 else account_number
        )
        self._attr_unique_id = f"{account_number}_{entity_key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, account_number)},
            name=f"Mediacom ({masked_suffix})",
            manufacturer=MANUFACTURER,
            model="Mediacom Account",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=PORTAL_URL,
        )
