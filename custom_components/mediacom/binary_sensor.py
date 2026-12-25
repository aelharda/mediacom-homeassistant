"""Binary sensor platform for the Mediacom integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MediacomConfigEntry
from .api import MediacomSnapshot
from .coordinator import MediacomDataUpdateCoordinator
from .entity import MediacomEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class MediacomBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describes a Mediacom binary sensor entity."""

    value_fn: Callable[[MediacomSnapshot], bool | None]
    available_fn: Callable[[MediacomSnapshot], bool] = lambda _: True
    attrs_fn: Callable[[MediacomSnapshot], dict[str, Any] | None] | None = None


BINARY_SENSORS: tuple[MediacomBinarySensorEntityDescription, ...] = (
    # --- Outages, Alerts & Account Status ---
    MediacomBinarySensorEntityDescription(
        key="service_outage",
        translation_key="service_outage",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=lambda d: d.outages.has_service_outage,
        attrs_fn=lambda d: {
            "possible_outages": d.outages.possible_outages,
            "is_internet_affected": d.outages.is_internet_affected,
            "is_video_affected": d.outages.is_video_affected,
            "is_phone_affected": d.outages.is_phone_affected,
            "outage_affected_customers": d.outages.outage_affected_customers,
            "etr": d.outages.etr,
        },
    ),
    MediacomBinarySensorEntityDescription(
        key="internet_affected",
        translation_key="internet_affected",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=lambda d: d.outages.is_internet_affected,
    ),
    MediacomBinarySensorEntityDescription(
        key="storm_damage",
        translation_key="storm_damage",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=lambda d: d.outages.is_storm_damage,
        attrs_fn=lambda d: {
            "storm_name": d.outages.storm_name,
            "storm_etr": d.outages.storm_etr,
            "storm_affected_customers": d.outages.storm_affected_customers,
        },
    ),
    MediacomBinarySensorEntityDescription(
        key="account_connected",
        translation_key="account_connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        value_fn=lambda d: d.account.is_connected,
        attrs_fn=lambda d: {
            "classification": d.account.classification,
            "has_pending_disconnect": d.account.has_pending_disconnect,
            "has_internet": d.account.has_internet,
            "has_video": d.account.has_video,
            "has_phone": d.account.has_phone,
            "is_eero_subscriber": d.account.is_eero_subscriber,
        },
    ),
    MediacomBinarySensorEntityDescription(
        key="past_due",
        translation_key="past_due",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=lambda d: d.account.is_past_due,
        attrs_fn=lambda d: {
            "non_pay": d.account.non_pay,
            "delinquency_amount": d.account.delinquency_amount,
            "delinquency_days": d.account.delinquency_days,
            "delinquency_status": d.account.delinquency_status,
        },
    ),
    MediacomBinarySensorEntityDescription(
        key="system_announcement",
        translation_key="system_announcement",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.system_status.has_active_notice,
        attrs_fn=lambda d: {
            "unavailable_features": list(d.system_status.unavailable_features),
            "announcements": [
                {
                    "type": a.announcement_type,
                    "text": a.text,
                    "link": a.link,
                }
                for a in d.system_status.announcements
            ],
        },
    ),
    MediacomBinarySensorEntityDescription(
        key="node_10g_upgrade",
        translation_key="node_10g_upgrade",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:fiber-new",
        value_fn=lambda d: bool(d.account.node_10g_status),
        attrs_fn=lambda d: {
            "status": d.account.node_10g_status,
            "planned_date": d.account.node_10g_planned_date,
        },
    ),
    # --- Billing & Payments (gracefully unavailable on 503 FeatureUnavailable) ---
    MediacomBinarySensorEntityDescription(
        key="autopay_enabled",
        translation_key="autopay_enabled",
        icon="mdi:credit-card-sync",
        available_fn=lambda d: d.billing.autopay_enabled is not None,
        value_fn=lambda d: d.billing.autopay_enabled,
        attrs_fn=lambda d: {
            "autopay_suspended": d.billing.autopay_suspended,
            "autopay_date": (
                d.billing.autopay_date.isoformat() if d.billing.autopay_date else None
            ),
        },
    ),
    MediacomBinarySensorEntityDescription(
        key="paperless_billing",
        translation_key="paperless_billing",
        icon="mdi:email-newsletter",
        available_fn=lambda d: d.billing.paperless_enabled is not None,
        value_fn=lambda d: d.billing.paperless_enabled,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MediacomConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Mediacom binary sensor entities from a config entry."""
    coordinator = entry.runtime_data
    async_add_entities(
        MediacomBinarySensorEntity(coordinator, description)
        for description in BINARY_SENSORS
    )


class MediacomBinarySensorEntity(MediacomEntity, BinarySensorEntity):
    """Representation of a Mediacom binary sensor."""

    entity_description: MediacomBinarySensorEntityDescription

    def __init__(
        self,
        coordinator: MediacomDataUpdateCoordinator,
        description: MediacomBinarySensorEntityDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """Return True if coordinator has data and this sensor's feature is available."""
        return (
            super().available
            and self.coordinator.data is not None
            and self.entity_description.available_fn(self.coordinator.data)
        )

    @property
    def is_on(self) -> bool | None:
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if (
            self.coordinator.data is None
            or self.entity_description.attrs_fn is None
        ):
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)
