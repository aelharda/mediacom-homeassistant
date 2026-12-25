"""Pytest fixtures and lightweight Home Assistant test stubs."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum
import sys
import types
from typing import Any, Generic, TypeVar
from unittest.mock import MagicMock

import pytest

from aiomediacom import (
    AccountData,
    Announcement,
    BillingData,
    InternetUsageData,
    MediacomSnapshot,
    OutageAndAlertsData,
    SystemStatusData,
)


def _install_ha_stubs() -> None:
    """Install minimal Home Assistant module stubs when HA Core is not installed."""
    if "homeassistant" in sys.modules:
        return

    def _mod(name: str) -> types.ModuleType:
        m = types.ModuleType(name)
        sys.modules[name] = m
        return m

    ha = _mod("homeassistant")
    ha.__path__ = []  # type: ignore[attr-defined]

    # homeassistant.const
    const = _mod("homeassistant.const")
    const.CONF_USERNAME = "username"
    const.CONF_PASSWORD = "password"
    const.PERCENTAGE = "%"

    class Platform(StrEnum):
        SENSOR = "sensor"
        BINARY_SENSOR = "binary_sensor"

    class EntityCategory(StrEnum):
        CONFIG = "config"
        DIAGNOSTIC = "diagnostic"

    class UnitOfInformation(StrEnum):
        GIGABYTES = "GB"
        GIBIBYTES = "GiB"

    class UnitOfTime(StrEnum):
        DAYS = "d"

    const.Platform = Platform
    const.EntityCategory = EntityCategory
    const.UnitOfInformation = UnitOfInformation
    const.UnitOfTime = UnitOfTime

    # homeassistant.exceptions
    exc = _mod("homeassistant.exceptions")

    class HomeAssistantError(Exception):
        pass

    class ConfigEntryAuthFailed(HomeAssistantError):
        pass

    exc.HomeAssistantError = HomeAssistantError
    exc.ConfigEntryAuthFailed = ConfigEntryAuthFailed

    # homeassistant.core
    core = _mod("homeassistant.core")

    class HomeAssistant:
        def __init__(self) -> None:
            self.data: dict[str, Any] = {}
            self.http = MagicMock()
            self.http.register_view = MagicMock()
            self.config_entries = MagicMock()
            self.config_entries.async_update_entry = MagicMock()
            self.config_entries.async_forward_entry_setups = MagicMock()
            self.config_entries.async_unload_entry_platforms = MagicMock()
            self.config_entries.flow = MagicMock()
            self.config_entries.flow.async_configure = MagicMock()

        def async_create_task(self, coro: Any) -> Any:
            import asyncio

            return asyncio.create_task(coro)

    core.HomeAssistant = HomeAssistant

    # homeassistant.config_entries
    ce = _mod("homeassistant.config_entries")
    ce.SOURCE_USER = "user"
    ce.SOURCE_REAUTH = "reauth"
    ce.ConfigFlowResult = dict[str, Any]

    T = TypeVar("T")

    class ConfigEntry(Generic[T]):
        def __init__(
            self,
            *,
            entry_id: str = "test_entry_id",
            domain: str = "mediacom",
            title: str = "Mediacom (0000)",
            data: dict[str, Any] | None = None,
            unique_id: str | None = None,
        ) -> None:
            self.entry_id = entry_id
            self.domain = domain
            self.title = title
            self.data = dict(data or {})
            self.unique_id = unique_id
            self.runtime_data: Any = None

    class AbortFlow(Exception):
        def __init__(self, reason: str) -> None:
            super().__init__(reason)
            self.reason = reason

    class ConfigFlow:
        def __init_subclass__(cls, domain: str | None = None, **kwargs: Any) -> None:
            super().__init_subclass__(**kwargs)
            cls.domain = domain

        hass: Any = None
        source: str = "user"
        flow_id: str = "test_flow_id"
        _unique_id: str | None = None
        _configured_unique_ids: set[str] = set()
        _reauth_entry: ConfigEntry[Any] | None = None

        async def async_set_unique_id(self, unique_id: str) -> None:
            self._unique_id = unique_id

        def _abort_if_unique_id_configured(self) -> None:
            if self._unique_id in getattr(self, "_configured_unique_ids", set()):
                raise AbortFlow("already_configured")

        def _abort_if_unique_id_mismatch(self, reason: str = "wrong_account") -> None:
            if (
                self._reauth_entry is not None
                and self._reauth_entry.unique_id != self._unique_id
            ):
                raise AbortFlow(reason)

        def _get_reauth_entry(self) -> ConfigEntry[Any]:
            assert self._reauth_entry is not None
            return self._reauth_entry

        def async_show_menu(
            self, *, step_id: str, menu_options: list[str]
        ) -> dict[str, Any]:
            return {
                "type": "menu",
                "step_id": step_id,
                "menu_options": menu_options,
            }

        def async_show_form(
            self,
            *,
            step_id: str,
            data_schema: Any = None,
            errors: dict[str, str] | None = None,
            description_placeholders: dict[str, str] | None = None,
        ) -> dict[str, Any]:
            return {
                "type": "form",
                "step_id": step_id,
                "data_schema": data_schema,
                "errors": errors or {},
                "description_placeholders": description_placeholders or {},
            }

        def async_create_entry(
            self, *, title: str, data: dict[str, Any]
        ) -> dict[str, Any]:
            return {"type": "create_entry", "title": title, "data": data}

        def async_abort(self, *, reason: str) -> dict[str, Any]:
            return {"type": "abort", "reason": reason}

        def async_external_step(
            self, *, step_id: str, url: str
        ) -> dict[str, Any]:
            return {"type": "external", "step_id": step_id, "url": url}

        def async_external_step_done(
            self, *, next_step_id: str
        ) -> dict[str, Any]:
            return {"type": "external_done", "next_step_id": next_step_id}

        def async_update_reload_and_abort(
            self,
            entry: ConfigEntry[Any],
            *,
            data_updates: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            if data_updates:
                entry.data = {**entry.data, **data_updates}
            return {
                "type": "abort",
                "reason": "reauth_successful",
                "data_updates": data_updates,
            }

    ce.ConfigEntry = ConfigEntry
    ce.ConfigFlow = ConfigFlow
    ce.AbortFlow = AbortFlow

    # homeassistant.helpers.*
    helpers = _mod("homeassistant.helpers")
    helpers.__path__ = []  # type: ignore[attr-defined]

    aiohttp_helper = _mod("homeassistant.helpers.aiohttp_client")
    aiohttp_helper.async_get_clientsession = MagicMock()

    net_helper = _mod("homeassistant.helpers.network")

    class NoURLAvailableError(Exception):
        pass

    def get_url(hass: Any, *, allow_internal: bool = True, **kwargs: Any) -> str:
        return "http://homeassistant.local:8123"

    net_helper.NoURLAvailableError = NoURLAvailableError
    net_helper.get_url = get_url

    selector = _mod("homeassistant.helpers.selector")

    class TextSelectorType(StrEnum):
        TEXT = "text"
        EMAIL = "email"
        PASSWORD = "password"

    class SelectSelectorMode(StrEnum):
        DROPDOWN = "dropdown"

    @dataclass
    class TextSelectorConfig:
        type: TextSelectorType = TextSelectorType.TEXT
        autocomplete: str | None = None

    class TextSelector:
        def __init__(self, config: TextSelectorConfig | None = None) -> None:
            self.config = config

        def __call__(self, value: Any) -> Any:
            return value

    class SelectOptionDict(dict):
        pass

    @dataclass
    class SelectSelectorConfig:
        options: list[Any]
        mode: SelectSelectorMode = SelectSelectorMode.DROPDOWN

    class SelectSelector:
        def __init__(self, config: SelectSelectorConfig) -> None:
            self.config = config

        def __call__(self, value: Any) -> Any:
            return value

    selector.TextSelectorType = TextSelectorType
    selector.SelectSelectorMode = SelectSelectorMode
    selector.TextSelectorConfig = TextSelectorConfig
    selector.TextSelector = TextSelector
    selector.SelectOptionDict = SelectOptionDict
    selector.SelectSelectorConfig = SelectSelectorConfig
    selector.SelectSelector = SelectSelector

    dev_reg = _mod("homeassistant.helpers.device_registry")

    class DeviceEntryType(StrEnum):
        SERVICE = "service"

    @dataclass
    class DeviceInfo:
        identifiers: set[tuple[str, str]]
        name: str | None = None
        manufacturer: str | None = None
        model: str | None = None
        entry_type: DeviceEntryType | None = None
        configuration_url: str | None = None

    dev_reg.DeviceEntryType = DeviceEntryType
    dev_reg.DeviceInfo = DeviceInfo

    ep = _mod("homeassistant.helpers.entity_platform")
    ep.AddEntitiesCallback = Any

    uc = _mod("homeassistant.helpers.update_coordinator")

    class UpdateFailed(HomeAssistantError):
        pass

    class DataUpdateCoordinator(Generic[T]):
        def __init__(
            self,
            hass: Any,
            logger: Any,
            *,
            config_entry: Any = None,
            name: str = "",
            update_interval: timedelta | None = None,
        ) -> None:
            self.hass = hass
            self.logger = logger
            self.config_entry = config_entry
            self.name = name
            self.update_interval = update_interval
            self.data: T | None = None
            self.last_update_success: bool = True

        async def _async_update_data(self) -> T:
            raise NotImplementedError

        async def async_config_entry_first_refresh(self) -> None:
            self.data = await self._async_update_data()

    class CoordinatorEntity(Generic[T]):
        def __init__(self, coordinator: T) -> None:
            self.coordinator = coordinator

        @property
        def available(self) -> bool:
            return bool(getattr(self.coordinator, "last_update_success", True))

    uc.UpdateFailed = UpdateFailed
    uc.DataUpdateCoordinator = DataUpdateCoordinator
    uc.CoordinatorEntity = CoordinatorEntity

    # homeassistant.components.*
    comps = _mod("homeassistant.components")
    comps.__path__ = []  # type: ignore[attr-defined]

    http_mod = _mod("homeassistant.components.http")
    from contextvars import ContextVar

    class HomeAssistantView:
        url: str = ""
        name: str = ""
        requires_auth: bool = True

    http_mod.HomeAssistantView = HomeAssistantView
    http_mod.current_request = ContextVar("current_request", default=None)

    sensor_mod = _mod("homeassistant.components.sensor")

    class SensorDeviceClass(StrEnum):
        DATA_SIZE = "data_size"
        MONETARY = "monetary"
        DATE = "date"

    class SensorStateClass(StrEnum):
        MEASUREMENT = "measurement"
        TOTAL = "total"
        TOTAL_INCREASING = "total_increasing"

    @dataclass(frozen=True, kw_only=True)
    class SensorEntityDescription:
        key: str
        translation_key: str | None = None
        device_class: SensorDeviceClass | None = None
        native_unit_of_measurement: str | None = None
        state_class: SensorStateClass | None = None
        entity_category: EntityCategory | None = None
        suggested_display_precision: int | None = None
        icon: str | None = None

    class SensorEntity:
        pass

    sensor_mod.SensorDeviceClass = SensorDeviceClass
    sensor_mod.SensorStateClass = SensorStateClass
    sensor_mod.SensorEntityDescription = SensorEntityDescription
    sensor_mod.SensorEntity = SensorEntity

    bs_mod = _mod("homeassistant.components.binary_sensor")

    class BinarySensorDeviceClass(StrEnum):
        PROBLEM = "problem"
        CONNECTIVITY = "connectivity"

    @dataclass(frozen=True, kw_only=True)
    class BinarySensorEntityDescription:
        key: str
        translation_key: str | None = None
        device_class: BinarySensorDeviceClass | None = None
        entity_category: EntityCategory | None = None
        icon: str | None = None

    class BinarySensorEntity:
        pass

    bs_mod.BinarySensorDeviceClass = BinarySensorDeviceClass
    bs_mod.BinarySensorEntityDescription = BinarySensorEntityDescription
    bs_mod.BinarySensorEntity = BinarySensorEntity

    diag_mod = _mod("homeassistant.components.diagnostics")

    def async_redact_data(data: Any, to_redact: set[str]) -> Any:
        if isinstance(data, dict):
            return {
                k: "**REDACTED**"
                if k in to_redact
                else async_redact_data(v, to_redact)
                for k, v in data.items()
            }
        if isinstance(data, list):
            return [async_redact_data(item, to_redact) for item in data]
        return data

    diag_mod.async_redact_data = async_redact_data


_install_ha_stubs()


@pytest.fixture
def sample_account_payload() -> dict[str, Any]:
    return {
        "Account": {
            "Address": {
                "Address1": "123 Example St",
                "City": "Des Moines",
                "State": "IA",
                "Zip": "50309-1234",
            },
            "Classification": "Normal",
            "EeroData": {"CustomerIsEeroSubscriber": True},
            "HasPendingDisconnect": False,
            "IsConnected": True,
            "DelinquencyAmount": 0.0,
            "DelinquencyDays": 0,
            "DelinquencyStatus": None,
            "LastConnectDate": "2026-11-17T00:00:00",
            "NonPay": False,
            "Number": "8383000012345678",
            "OriginalConnectDate": "2026-10-01T00:00:00",
        },
        "CustomerServices": {
            "Internet": True,
            "Video": False,
            "Phone": False,
            "Mobile": False,
        },
        "Location": {
            "City": "Des Moines",
            "State": "IA",
            "Zip": "50309-1234",
            "HeadendCode": "51",
            "Node10GServiceDetails": {
                "NodeName": "NODE-01",
                "PlannedDate": "2026-12-31T00:00:00",
                "Status": "PLANNED",
            },
        },
        "SpaServiceability": {
            "Headend": "51",
            "MasterHeadend": "DSM",
        },
    }


@pytest.fixture
def sample_usage_payload() -> dict[str, Any]:
    return {
        "PeriodUsages": [
            {
                "AsOfDate": "12/25/2026 10:02",
                "BillingPeriod": "Nov 17, 2026 - Dec 16, 2026",
                "DownloadSpeed": "2000Mbps Download",
                "PackageName": "2 Gig Internet / 50Mbps - Unlimited",
                "PercentageUsed": "3%",
                "Period": "November 2026",
                "Policy": {"Enabled": False, "PolicyName": None, "AlertMessage": None},
                "Quota": 106300440576000,
                "Remaining": 102049088768489,
                "TotalDnOctets": 4012833415520,
                "TotalOctets": 4251351807511,
                "TotalUpOctets": 238518391991,
                "UploadSpeed": "50Mbps Upload",
                "UploadSpeedQuota": 1073741824000,
            },
            {
                "AsOfDate": "12/25/2026 10:02",
                "BillingPeriod": "Dec 17, 2026 - Jan 16, 2027",
                "DownloadSpeed": "2000Mbps Download",
                "PackageName": "2 Gig Internet / 50Mbps - Unlimited",
                "PercentageUsed": "1%",
                "Period": "December 2026",
                "Policy": {"Enabled": False, "PolicyName": None, "AlertMessage": None},
                "Quota": 106300440576000,
                "Remaining": 105391310042063,
                "TotalDnOctets": 883074273762,
                "TotalOctets": 909130533937,
                "TotalUpOctets": 26056260175,
                "UploadSpeed": "50Mbps Upload",
                "UploadSpeedQuota": 1073741824000,
            },
        ]
    }


@pytest.fixture
def sample_outages_payload() -> dict[str, Any]:
    return {
        "Alerts": [],
        "Outages": [],
        "StormDamages": [],
        "IsStormDamage": False,
        "StormName": None,
        "StormAffectedCustomers": 0,
        "OutageAffectedCustomers": 0,
        "AffectedCustomersTreshold": 10000,
        "PossibleOutages": False,
        "IsInternetAffected": False,
        "IsVideoAffected": False,
        "IsPhoneAffected": False,
        "StormETR": None,
        "ETR": None,
    }


@pytest.fixture
def sample_snapshot(
    sample_account_payload: dict[str, Any],
    sample_usage_payload: dict[str, Any],
    sample_outages_payload: dict[str, Any],
) -> MediacomSnapshot:
    from datetime import date

    return MediacomSnapshot(
        account=AccountData.from_api(sample_account_payload),
        internet_usage=InternetUsageData.from_api(sample_usage_payload),
        outages=OutageAndAlertsData.from_api(sample_outages_payload),
        system_status=SystemStatusData(
            announcements=(
                Announcement(
                    announcement_type="Notice",
                    text="Maintenance complete",
                    link=None,
                ),
            ),
            unavailable_features=(),
        ),
        billing=BillingData(
            billing_available=True,
            payments_available=True,
            paperless_available=True,
            projected_amount=89.99,
            projected_delinquency_amount=0.0,
            due_amount=89.99,
            due_date=date(2027, 1, 5),
            due_days_left=11,
            statement_start_date=date(2026, 12, 17),
            statement_end_date=date(2027, 1, 16),
            autopay_date=date(2027, 1, 5),
            statement_items_count=2,
            autopay_enabled=True,
            autopay_suspended=False,
            paperless_enabled=True,
            last_payment_amount=89.99,
            last_payment_date=date(2026, 12, 5),
            last_payment_type="CreditCard",
        ),
    )
