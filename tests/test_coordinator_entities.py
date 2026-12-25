"""Unit tests for coordinator token rotation, entities, diagnostics, and repo hygiene."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.mediacom.api import (
    BillingData,
    MediacomConnectionError,
    MediacomSessionExpiredError,
    MediacomSnapshot,
    TokenData,
)
from custom_components.mediacom.binary_sensor import (
    BINARY_SENSORS,
    MediacomBinarySensorEntity,
)
from custom_components.mediacom.const import (
    CONF_ACCESS_TOKEN,
    CONF_ACCOUNT_NUMBER,
    CONF_REFRESH_TOKEN,
    CONF_TOKEN_EXPIRES_AT,
    DEFAULT_SCAN_INTERVAL,
)
from custom_components.mediacom.coordinator import MediacomDataUpdateCoordinator
from custom_components.mediacom.diagnostics import async_get_config_entry_diagnostics
from custom_components.mediacom.sensor import SENSORS, MediacomSensorEntity


def _make_entry() -> ConfigEntry:
    return ConfigEntry(
        entry_id="entry_123",
        unique_id="8383000012345678",
        data={
            "username": "user@example.com",
            CONF_ACCOUNT_NUMBER: "8383000012345678",
            CONF_ACCESS_TOKEN: "secret_access_tok",
            CONF_REFRESH_TOKEN: "secret_refresh_tok",
            CONF_TOKEN_EXPIRES_AT: 1000.0,
        },
    )


@pytest.mark.asyncio
async def test_coordinator_persists_rotated_tokens_and_maps_errors(
    sample_snapshot: MediacomSnapshot,
) -> None:
    """Verify coordinator persists rotated tokens and maps auth/connection failures."""
    hass = HomeAssistant()
    entry = _make_entry()
    coordinator = MediacomDataUpdateCoordinator(hass, entry)

    assert coordinator.update_interval == DEFAULT_SCAN_INTERVAL

    rotated = TokenData(
        access_token="rotated_access",
        refresh_token="rotated_refresh",
        expires_at=9999999999.0,
    )
    await coordinator._async_persist_tokens(rotated)
    hass.config_entries.async_update_entry.assert_called_once()
    _, kwargs = hass.config_entries.async_update_entry.call_args
    assert kwargs["data"][CONF_ACCESS_TOKEN] == "rotated_access"
    assert kwargs["data"][CONF_REFRESH_TOKEN] == "rotated_refresh"

    # Success snapshot
    coordinator.client.async_get_snapshot = AsyncMock(return_value=sample_snapshot)
    data = await coordinator._async_update_data()
    assert data is sample_snapshot

    # Expired session -> ConfigEntryAuthFailed (triggers HA Reauth)
    coordinator.client.async_get_snapshot = AsyncMock(
        side_effect=MediacomSessionExpiredError("expired")
    )
    with pytest.raises(ConfigEntryAuthFailed):
        await coordinator._async_update_data()

    # Transient network failure -> UpdateFailed
    coordinator.client.async_get_snapshot = AsyncMock(
        side_effect=MediacomConnectionError("timeout")
    )
    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()


def test_sensors_and_binary_sensors_normal_and_billing_outage(
    sample_snapshot: MediacomSnapshot,
) -> None:
    """Verify all sensors and binary sensors with full data and during billing 503 outage."""
    hass = HomeAssistant()
    entry = _make_entry()
    coordinator = MediacomDataUpdateCoordinator(hass, entry)
    coordinator.data = sample_snapshot

    sensors = {
        desc.key: MediacomSensorEntity(coordinator, desc) for desc in SENSORS
    }
    binary_sensors = {
        desc.key: MediacomBinarySensorEntity(coordinator, desc)
        for desc in BINARY_SENSORS
    }

    # Internet usage & plan
    assert sensors["internet_download_usage"].available is True
    assert sensors["internet_download_usage"].native_value == 822.43
    assert sensors["internet_upload_usage"].native_value == 24.27
    assert sensors["internet_total_usage"].native_value == 846.69
    assert sensors["internet_usage_percentage"].native_value == 1.0
    assert sensors["internet_upload_quota_percentage"].native_value == 2.4
    assert sensors["internet_plan"].native_value == "2 Gig Internet / 50Mbps - Unlimited"

    # Billing online
    assert sensors["current_balance"].available is True
    assert sensors["current_balance"].native_value == 89.99
    assert sensors["statement_balance_due"].native_value == 89.99
    assert sensors["bill_due_date"].native_value == date(2027, 1, 5)
    assert sensors["last_payment_amount"].native_value == 89.99

    # Binary sensors
    assert binary_sensors["service_outage"].is_on is False
    assert binary_sensors["internet_affected"].is_on is False
    assert binary_sensors["storm_damage"].is_on is False
    assert binary_sensors["account_connected"].is_on is True
    assert binary_sensors["past_due"].is_on is False
    assert binary_sensors["autopay_enabled"].available is True
    assert binary_sensors["autopay_enabled"].is_on is True
    assert binary_sensors["paperless_billing"].available is True
    assert binary_sensors["paperless_billing"].is_on is True
    assert binary_sensors["system_announcement"].is_on is True
    assert binary_sensors["node_10g_upgrade"].is_on is True

    # Simulate Mediacom billing provider outage (503 FeatureUnavailable)
    coordinator.data = replace(sample_snapshot, billing=BillingData())
    assert sensors["current_balance"].available is False
    assert sensors["statement_balance_due"].available is False
    assert sensors["bill_due_date"].available is False
    assert sensors["last_payment_amount"].available is False
    assert binary_sensors["autopay_enabled"].available is False
    assert binary_sensors["paperless_billing"].available is False
    # Non-billing sensors remain healthy!
    assert sensors["internet_download_usage"].available is True
    assert binary_sensors["service_outage"].available is True
    assert binary_sensors["account_connected"].available is True


@pytest.mark.asyncio
async def test_diagnostics_redacts_pii_and_tokens(
    sample_snapshot: MediacomSnapshot,
) -> None:
    """Verify diagnostics output never exposes tokens, account number, or address fields."""
    hass = HomeAssistant()
    entry = _make_entry()
    coordinator = MediacomDataUpdateCoordinator(hass, entry)
    coordinator.data = sample_snapshot
    entry.runtime_data = coordinator

    diag = await async_get_config_entry_diagnostics(hass, entry)
    dumped = json.dumps(diag, default=str)

    for sensitive in (
        "secret_access_tok",
        "secret_refresh_tok",
        "8383000012345678",
        "user@example.com",
        "50309",
        "Des Moines",
        "NODE-01",
    ):
        assert sensitive not in dumped

    assert diag["entry"][CONF_ACCESS_TOKEN] == "**REDACTED**"
    assert diag["entry"][CONF_REFRESH_TOKEN] == "**REDACTED**"
    assert diag["snapshot"]["account"]["account_number"] == "**REDACTED**"


def test_translations_and_vendored_library_in_sync() -> None:
    """Ensure strings.json matches en.json, all entities have translations, and vendor copy matches library."""
    repo_root = Path(__file__).resolve().parent.parent
    comp_dir = repo_root / "custom_components" / "mediacom"

    strings = json.loads((comp_dir / "strings.json").read_text(encoding="utf-8"))
    en = json.loads((comp_dir / "translations" / "en.json").read_text(encoding="utf-8"))
    assert strings == en

    for desc in SENSORS:
        assert desc.translation_key in strings["entity"]["sensor"]
    for desc in BINARY_SENSORS:
        assert desc.translation_key in strings["entity"]["binary_sensor"]

    lib_dir = repo_root / "libraries" / "aiomediacom" / "src" / "aiomediacom"
    vendor_dir = comp_dir / "_vendor" / "aiomediacom"
    lib_files = sorted(p.name for p in lib_dir.iterdir() if p.is_file())
    vendor_files = sorted(p.name for p in vendor_dir.iterdir() if p.is_file())
    assert lib_files == vendor_files
    for name in lib_files:
        assert (lib_dir / name).read_bytes() == (vendor_dir / name).read_bytes()
