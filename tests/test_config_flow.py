"""Unit tests for the Mediacom Home Assistant config flow and reauth flow."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from homeassistant.config_entries import SOURCE_REAUTH, AbortFlow, ConfigEntry
from homeassistant.const import CONF_PASSWORD
from homeassistant.core import HomeAssistant

from custom_components.mediacom.api import (
    AuthInfo,
    MediacomAuthError,
    MediacomSessionExpiredError,
    TokenData,
)
from custom_components.mediacom.config_flow import MediacomConfigFlow
from custom_components.mediacom.const import (
    CONF_ACCESS_TOKEN,
    CONF_ACCOUNT_NUMBER,
    CONF_REFRESH_TOKEN,
)


def _make_flow(hass: HomeAssistant) -> MediacomConfigFlow:
    flow = MediacomConfigFlow()
    flow.hass = hass
    flow.flow_id = "flow_test_1"
    flow._configured_unique_ids = set()  # type: ignore[attr-defined]
    return flow


@pytest.mark.asyncio
async def test_config_flow_starts_directly_in_web_login_and_creates_entry() -> None:
    """Test async_step_user launches web_login directly and stores tokens only (no password)."""
    hass = HomeAssistant()
    flow = _make_flow(hass)

    ext = await flow.async_step_user()
    assert ext["type"] == "external"
    assert ext["step_id"] == "web_login"
    assert ext["url"].startswith("http://homeassistant.local:8123/api/mediacom/auth/")

    done = await flow.async_step_web_login(
        {
            CONF_REFRESH_TOKEN: "browser_refresh",
            CONF_ACCESS_TOKEN: "browser_access",
        }
    )
    assert done["type"] == "external_done"
    assert done["next_step_id"] == "web_login_finish"

    rotated = TokenData(access_token="ha_acc", refresh_token="ha_ref")
    auth_ok = AuthInfo(
        account_numbers=("8383000012345678",),
        is_customer_authentication=True,
        is_cpni_enabled=True,
        login_type="mediacomId",
        is_login_account_association_valid=True,
    )

    with patch("custom_components.mediacom.config_flow.MediacomClient") as mock_cls:
        client = mock_cls.return_value
        client.client_id = "support-site"
        client.tokens = rotated
        client.async_validate_manual_tokens = AsyncMock(return_value=auth_ok)

        res = await flow.async_step_web_login_finish()
        assert res["type"] == "create_entry"
        assert res["title"] == "Mediacom (5678)"
        assert res["data"][CONF_ACCOUNT_NUMBER] == "8383000012345678"
        assert res["data"][CONF_ACCESS_TOKEN] == "ha_acc"
        assert res["data"][CONF_REFRESH_TOKEN] == "ha_ref"
        assert CONF_PASSWORD not in res["data"]


@pytest.mark.asyncio
async def test_config_flow_web_login_error_aborts() -> None:
    """Test expired token and unverified 2FA abort with specific reasons."""
    hass = HomeAssistant()

    flow1 = _make_flow(hass)
    await flow1.async_step_web_login({CONF_REFRESH_TOKEN: "expired"})
    with patch("custom_components.mediacom.config_flow.MediacomClient") as mock_cls:
        mock_cls.return_value.async_validate_manual_tokens = AsyncMock(
            side_effect=MediacomSessionExpiredError("expired")
        )
        res = await flow1.async_step_web_login_finish()
        assert res["type"] == "abort"
        assert res["reason"] == "web_auth_invalid_token"

    flow2 = _make_flow(hass)
    await flow2.async_step_web_login({CONF_REFRESH_TOKEN: "no_2fa"})
    with patch("custom_components.mediacom.config_flow.MediacomClient") as mock_cls:
        mock_cls.return_value.async_validate_manual_tokens = AsyncMock(
            side_effect=MediacomAuthError("not 2fa")
        )
        res = await flow2.async_step_web_login_finish()
        assert res["type"] == "abort"
        assert res["reason"] == "web_auth_not_2fa"


@pytest.mark.asyncio
async def test_reauth_updates_existing_entry_and_rejects_wrong_account() -> None:
    """Test reauth confirmation -> web_login updates tokens and aborts on mismatched account."""
    hass = HomeAssistant()
    existing = ConfigEntry(
        entry_id="entry_1",
        unique_id="8383000012345678",
        data={
            CONF_ACCOUNT_NUMBER: "8383000012345678",
            CONF_ACCESS_TOKEN: "old_acc",
            CONF_REFRESH_TOKEN: "old_ref",
        },
    )

    flow = _make_flow(hass)
    flow.source = SOURCE_REAUTH
    flow._reauth_entry = existing  # type: ignore[attr-defined]

    confirm = await flow.async_step_reauth(existing.data)
    assert confirm["type"] == "form"
    assert confirm["step_id"] == "reauth_confirm"

    ext = await flow.async_step_reauth_confirm({})
    assert ext["type"] == "external"
    assert ext["step_id"] == "web_login"

    await flow.async_step_web_login({CONF_REFRESH_TOKEN: "new_browser_ref"})

    new_tokens = TokenData(access_token="fresh_acc", refresh_token="fresh_ref")
    with patch("custom_components.mediacom.config_flow.MediacomClient") as mock_cls:
        client = mock_cls.return_value
        client.client_id = "support-site"
        client.tokens = new_tokens
        client.async_validate_manual_tokens = AsyncMock(
            return_value=AuthInfo(
                account_numbers=("8383000012345678",),
                is_customer_authentication=True,
                is_cpni_enabled=True,
                login_type="mediacomId",
                is_login_account_association_valid=True,
            )
        )

        res = await flow.async_step_web_login_finish()
        assert res["type"] == "abort"
        assert res["reason"] == "reauth_successful"
        assert existing.data[CONF_REFRESH_TOKEN] == "fresh_ref"

    # Verify wrong account aborts
    flow2 = _make_flow(hass)
    flow2.source = SOURCE_REAUTH
    flow2._reauth_entry = existing  # type: ignore[attr-defined]
    await flow2.async_step_web_login({CONF_REFRESH_TOKEN: "other_ref"})
    with patch("custom_components.mediacom.config_flow.MediacomClient") as mock_cls:
        client = mock_cls.return_value
        client.client_id = "support-site"
        client.tokens = new_tokens
        client.async_validate_manual_tokens = AsyncMock(
            return_value=AuthInfo(
                account_numbers=("8383999999999999",),
                is_customer_authentication=True,
                is_cpni_enabled=True,
                login_type="mediacomId",
                is_login_account_association_valid=True,
            )
        )
        with pytest.raises(AbortFlow) as exc_info:
            await flow2.async_step_web_login_finish()
        assert exc_info.value.reason == "wrong_account"
