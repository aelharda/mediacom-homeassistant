"""Sensor platform for the Mediacom integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfInformation,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MediacomConfigEntry
from .api import MediacomSnapshot, PeriodUsage
from .coordinator import MediacomDataUpdateCoordinator
from .entity import MediacomEntity

PARALLEL_UPDATES = 0

CURRENCY_USD = "USD"


def _current_usage(data: MediacomSnapshot) -> PeriodUsage | None:
    if data.internet_usage is None:
        return None
    return data.internet_usage.current


def _usage_history_attrs(data: MediacomSnapshot) -> list[dict[str, Any]]:
    if data.internet_usage is None:
        return []
    return [
        {
            "period": p.period,
            "billing_period": p.billing_period,
            "download_gb": p.download_gb,
            "upload_gb": p.upload_gb,
            "total_gb": p.total_gb,
            "percentage_used": p.percentage_used,
        }
        for p in data.internet_usage.periods
    ]


@dataclass(frozen=True, kw_only=True)
class MediacomSensorEntityDescription(SensorEntityDescription):
    """Describes a Mediacom sensor entity."""

    value_fn: Callable[[MediacomSnapshot], float | int | str | date | None]
    available_fn: Callable[[MediacomSnapshot], bool] = lambda _: True
    attrs_fn: Callable[[MediacomSnapshot], dict[str, Any] | None] | None = None


SENSORS: tuple[MediacomSensorEntityDescription, ...] = (
    # --- Internet Data Usage & Plan ---
    MediacomSensorEntityDescription(
        key="internet_download_usage",
        translation_key="internet_download_usage",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        icon="mdi:download",
        available_fn=lambda d: _current_usage(d) is not None,
        value_fn=lambda d: u.download_gb if (u := _current_usage(d)) else None,
        attrs_fn=lambda d: (
            {
                "as_of_date": u.as_of_date,
                "billing_period": u.billing_period,
                "period": u.period,
            }
            if (u := _current_usage(d))
            else None
        ),
    ),
    MediacomSensorEntityDescription(
        key="internet_upload_usage",
        translation_key="internet_upload_usage",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        icon="mdi:upload",
        available_fn=lambda d: _current_usage(d) is not None,
        value_fn=lambda d: u.upload_gb if (u := _current_usage(d)) else None,
        attrs_fn=lambda d: (
            {
                "upload_speed_quota_gb": u.upload_speed_quota_gb,
                "upload_quota_percentage": u.upload_quota_percentage,
                "as_of_date": u.as_of_date,
            }
            if (u := _current_usage(d))
            else None
        ),
    ),
    MediacomSensorEntityDescription(
        key="internet_total_usage",
        translation_key="internet_total_usage",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        icon="mdi:chart-donut",
        available_fn=lambda d: _current_usage(d) is not None,
        value_fn=lambda d: u.total_gb if (u := _current_usage(d)) else None,
        attrs_fn=lambda d: (
            {
                "as_of_date": u.as_of_date,
                "billing_period": u.billing_period,
                "is_unlimited": u.is_unlimited,
                "percentage_used": u.percentage_used,
                "remaining_gb": u.remaining_gb,
                "quota_gb": u.quota_gb,
                "history": _usage_history_attrs(d),
            }
            if (u := _current_usage(d))
            else None
        ),
    ),
    MediacomSensorEntityDescription(
        key="internet_data_remaining",
        translation_key="internet_data_remaining",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        icon="mdi:database-check",
        available_fn=lambda d: _current_usage(d) is not None,
        value_fn=lambda d: u.remaining_gb if (u := _current_usage(d)) else None,
        attrs_fn=lambda d: (
            {"is_unlimited": u.is_unlimited} if (u := _current_usage(d)) else None
        ),
    ),
    MediacomSensorEntityDescription(
        key="internet_data_quota",
        translation_key="internet_data_quota",
        device_class=SensorDeviceClass.DATA_SIZE,
        native_unit_of_measurement=UnitOfInformation.GIGABYTES,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=0,
        icon="mdi:database",
        available_fn=lambda d: _current_usage(d) is not None,
        value_fn=lambda d: u.quota_gb if (u := _current_usage(d)) else None,
        attrs_fn=lambda d: (
            {"is_unlimited": u.is_unlimited} if (u := _current_usage(d)) else None
        ),
    ),
    MediacomSensorEntityDescription(
        key="internet_usage_percentage",
        translation_key="internet_usage_percentage",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        icon="mdi:percent",
        available_fn=lambda d: (
            (u := _current_usage(d)) is not None and u.percentage_used is not None
        ),
        value_fn=lambda d: u.percentage_used if (u := _current_usage(d)) else None,
    ),
    MediacomSensorEntityDescription(
        key="internet_upload_quota_percentage",
        translation_key="internet_upload_quota_percentage",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        icon="mdi:upload-network",
        available_fn=lambda d: (
            (u := _current_usage(d)) is not None
            and u.upload_quota_percentage is not None
        ),
        value_fn=lambda d: (
            u.upload_quota_percentage if (u := _current_usage(d)) else None
        ),
        attrs_fn=lambda d: (
            {"upload_speed_quota_gb": u.upload_speed_quota_gb}
            if (u := _current_usage(d))
            else None
        ),
    ),
    MediacomSensorEntityDescription(
        key="billing_cycle_days_remaining",
        translation_key="billing_cycle_days_remaining",
        native_unit_of_measurement=UnitOfTime.DAYS,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:calendar-clock",
        available_fn=lambda d: (
            (u := _current_usage(d)) is not None
            and u.cycle_days_remaining() is not None
        ),
        value_fn=lambda d: (
            u.cycle_days_remaining() if (u := _current_usage(d)) else None
        ),
        attrs_fn=lambda d: (
            {
                "billing_period": u.billing_period,
                "cycle_start": u.cycle_start.isoformat() if u.cycle_start else None,
                "cycle_end": u.cycle_end.isoformat() if u.cycle_end else None,
            }
            if (u := _current_usage(d))
            else None
        ),
    ),
    MediacomSensorEntityDescription(
        key="internet_plan",
        translation_key="internet_plan",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:speedometer",
        available_fn=lambda d: (
            (u := _current_usage(d)) is not None and bool(u.package_name)
        ),
        value_fn=lambda d: u.package_name if (u := _current_usage(d)) else None,
        attrs_fn=lambda d: (
            {
                "download_speed": u.download_speed,
                "upload_speed": u.upload_speed,
                "is_unlimited": u.is_unlimited,
                "policy_enabled": u.policy_enabled,
                "policy_name": u.policy_name,
            }
            if (u := _current_usage(d))
            else None
        ),
    ),
    # --- Outages & Account ---
    MediacomSensorEntityDescription(
        key="outage_affected_customers",
        translation_key="outage_affected_customers",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:account-alert",
        value_fn=lambda d: d.outages.outage_affected_customers,
        attrs_fn=lambda d: {
            "etr": d.outages.etr,
            "storm_etr": d.outages.storm_etr,
            "storm_name": d.outages.storm_name,
            "storm_affected_customers": d.outages.storm_affected_customers,
            "outages_count": len(d.outages.outages),
            "alerts_count": len(d.outages.alerts),
        },
    ),
    MediacomSensorEntityDescription(
        key="delinquency_amount",
        translation_key="delinquency_amount",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY_USD,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=2,
        icon="mdi:cash-clock",
        value_fn=lambda d: d.account.delinquency_amount,
        attrs_fn=lambda d: {
            "delinquency_days": d.account.delinquency_days,
            "delinquency_status": d.account.delinquency_status,
            "non_pay": d.account.non_pay,
        },
    ),
    # --- Billing & Payments (gracefully unavailable on 503 FeatureUnavailable) ---
    MediacomSensorEntityDescription(
        key="current_balance",
        translation_key="current_balance",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY_USD,
        suggested_display_precision=2,
        icon="mdi:currency-usd",
        available_fn=lambda d: (
            d.billing.billing_available and d.billing.projected_amount is not None
        ),
        value_fn=lambda d: d.billing.projected_amount,
        attrs_fn=lambda d: {
            "projected_delinquency_amount": d.billing.projected_delinquency_amount,
        },
    ),
    MediacomSensorEntityDescription(
        key="statement_balance_due",
        translation_key="statement_balance_due",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY_USD,
        suggested_display_precision=2,
        icon="mdi:receipt-text",
        available_fn=lambda d: (
            d.billing.billing_available and d.billing.due_amount is not None
        ),
        value_fn=lambda d: d.billing.due_amount,
        attrs_fn=lambda d: {
            "statement_start_date": (
                d.billing.statement_start_date.isoformat()
                if d.billing.statement_start_date
                else None
            ),
            "statement_end_date": (
                d.billing.statement_end_date.isoformat()
                if d.billing.statement_end_date
                else None
            ),
            "statement_items_count": d.billing.statement_items_count,
        },
    ),
    MediacomSensorEntityDescription(
        key="bill_due_date",
        translation_key="bill_due_date",
        device_class=SensorDeviceClass.DATE,
        icon="mdi:calendar-alert",
        available_fn=lambda d: (
            d.billing.billing_available and d.billing.due_date is not None
        ),
        value_fn=lambda d: d.billing.due_date,
        attrs_fn=lambda d: {
            "due_days_left": d.billing.due_days_left,
            "autopay_date": (
                d.billing.autopay_date.isoformat() if d.billing.autopay_date else None
            ),
        },
    ),
    MediacomSensorEntityDescription(
        key="last_payment_amount",
        translation_key="last_payment_amount",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY_USD,
        suggested_display_precision=2,
        icon="mdi:credit-card-check",
        available_fn=lambda d: (
            d.billing.payments_available and d.billing.last_payment_amount is not None
        ),
        value_fn=lambda d: d.billing.last_payment_amount,
        attrs_fn=lambda d: {
            "last_payment_date": (
                d.billing.last_payment_date.isoformat()
                if d.billing.last_payment_date
                else None
            ),
            "last_payment_type": d.billing.last_payment_type,
        },
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MediacomConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Mediacom sensor entities from a config entry."""
    coordinator = entry.runtime_data
    async_add_entities(
        MediacomSensorEntity(coordinator, description) for description in SENSORS
    )


class MediacomSensorEntity(MediacomEntity, SensorEntity):
    """Representation of a Mediacom sensor."""

    entity_description: MediacomSensorEntityDescription

    def __init__(
        self,
        coordinator: MediacomDataUpdateCoordinator,
        description: MediacomSensorEntityDescription,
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
    def native_value(self) -> float | int | str | date | None:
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
