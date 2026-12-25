"""Unit tests for the Mediacom Home Assistant config flow and reauth flow."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from homeassistant.config_entries import SOURCE_REAUTH, AbortFlow, ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from custom_components.mediacom.api import (
    AuthInfo,
    ContactPreference,
    LoginResult,
    MediacomCaptchaRequiredError,
    MediacomInvalidTwoFactorCodeError,
    TokenData,
)
from custom_components.mediacom.config_flow import MediacomConfigFlow
from custom_components.mediacom.const import (
    CONF_ACCESS_TOKEN,
    CONF_ACCOUNT_NUMBER,
    CONF_REFRESH_TOKEN,
    CONF_TWO_FA_CHANNEL,
    CONF_TWO_FA_CODE,
    CONF_TWO_FA_CONTACT,
)


def _make_flow(hass: HomeAssistant) -> MediacomConfigFlow:
    flow = MediacomConfigFlow()
    flow.hass = hass
    flow._configured_unique_ids = set()  # type: ignore[attr-defined]
    return flow


@pytest.mark.asyncio
async def test_config_flow_full_sms_2fa_and_never_stores_password() -> None:
    """Test user menu -> login -> SMS 2FA channel -> bad OTP -> valid OTP -> entry created without password."""
    hass = HomeAssistant()
    flow = _make_flow(hass)

    menu = await flow.async_step_user()
    assert menu["type"] == "menu"
    assert menu["menu_options"] == ["web_login", "login", "manual_token"]

    initial_tokens = TokenData(access_token="pre_2fa_acc", refresh_token="pre_2fa_ref")
    final_tokens = TokenData(access_token="post_2fa_acc", refresh_token="post_2fa_ref")
    contact = ContactPreference(
        preference_id=101,
        masked_value="(xxx) xxx - 5678",
        can_contact_by_sms=True,
        can_contact_by_voice=False,
        is_stop_sms=False,
        is_stop_voice=True,
    )
    auth_pre = AuthInfo(
        account_numbers=("8383000012345678",),
        is_customer_authentication=False,
        is_cpni_enabled=True,
        login_type="mediacomId",
        is_login_account_association_valid=True,
    )
    auth_post = AuthInfo(
        account_numbers=("8383000012345678",),
        is_customer_authentication=True,
        is_cpni_enabled=True,
        login_type="mediacomId",
        is_login_account_association_valid=True,
    )

    with patch("custom_components.mediacom.config_flow.MediacomClient") as mock_cls:
        client = mock_cls.return_value
        client.client_id = "support-site"
        client.tokens = final_tokens
        client.async_login = AsyncMock(
            return_value=LoginResult(
                tokens=initial_tokens,
                auth_info=auth_pre,
                two_fa_required=True,
                contact_preferences=(contact,),
            )
        )
        client.async_request_two_fa_code = AsyncMock()
        client.async_verify_two_fa_code = AsyncMock(
            side_effect=[MediacomInvalidTwoFactorCodeError("bad"), auth_post]
        )

        # Step 1: Login with credentials
        res = await flow.async_step_login(
            {CONF_USERNAME: "user@example.com", CONF_PASSWORD: "super-secret-password"}
        )
        assert res["type"] == "form"
        assert res["step_id"] == "two_fa_channel"

        # Step 2a: Try unsupported Voice channel
        res = await flow.async_step_two_fa_channel(
            {CONF_TWO_FA_CONTACT: "101", CONF_TWO_FA_CHANNEL: "Voice"}
        )
        assert res["type"] == "form"
        assert res["errors"]["base"] == "channel_not_supported"

        # Step 2b: Choose SMS
        res = await flow.async_step_two_fa_channel(
            {CONF_TWO_FA_CONTACT: "101", CONF_TWO_FA_CHANNEL: "SMS"}
        )
        assert res["type"] == "form"
        assert res["step_id"] == "two_fa_code"
        assert res["description_placeholders"]["contact"] == "(xxx) xxx - 5678"
        client.async_request_two_fa_code.assert_awaited_once_with(101, channel="SMS")

        # Step 3a: Wrong 6-digit code
        res = await flow.async_step_two_fa_code({CONF_TWO_FA_CODE: "000000"})
        assert res["type"] == "form"
        assert res["step_id"] == "two_fa_code"
        assert res["errors"]["base"] == "invalid_2fa_code"

        # Step 3b: Valid 6-digit code -> create entry
        res = await flow.async_step_two_fa_code({CONF_TWO_FA_CODE: "654321"})
        assert res["type"] == "create_entry"
        assert res["title"] == "Mediacom (5678)"
        assert res["data"][CONF_ACCOUNT_NUMBER] == "8383000012345678"
        assert res["data"][CONF_ACCESS_TOKEN] == "post_2fa_acc"
        assert res["data"][CONF_REFRESH_TOKEN] == "post_2fa_ref"
        assert CONF_PASSWORD not in res["data"]


@pytest.mark.asyncio
async def test_config_flow_captcha_redirects_to_manual_token() -> None:
    """Test CAPTCHA_REQUIRED on login transitions seamlessly to manual token fallback."""
    hass = HomeAssistant()
    flow = _make_flow(hass)

    rotated_tokens = TokenData(access_token="rot_acc", refresh_token="rot_ref")
    auth_ok = AuthInfo(
        account_numbers=("8383000099994321",),
        is_customer_authentication=True,
        is_cpni_enabled=True,
        login_type="mediacomId",
        is_login_account_association_valid=True,
    )

    with patch("custom_components.mediacom.config_flow.MediacomClient") as mock_cls:
        client = mock_cls.return_value
        client.client_id = "support-site"
        client.tokens = rotated_tokens
        client.async_login = AsyncMock(
            side_effect=MediacomCaptchaRequiredError("CAPTCHA_REQUIRED")
        )
        client.async_validate_manual_tokens = AsyncMock(return_value=auth_ok)

        res = await flow.async_step_login(
            {CONF_USERNAME: "user@example.com", CONF_PASSWORD: "secret"}
        )
        assert res["type"] == "form"
        assert res["step_id"] == "manual_token"
        assert res["errors"]["base"] == "captcha_required"

        res = await flow.async_step_manual_token(
            {CONF_REFRESH_TOKEN: "browser_refresh_cookie"}
        )
        assert res["type"] == "create_entry"
        assert res["title"] == "Mediacom (4321)"
        assert res["data"][CONF_REFRESH_TOKEN] == "rot_ref"
        assert CONF_PASSWORD not in res["data"]


@pytest.mark.asyncio
async def test_reauth_updates_existing_entry_and_rejects_wrong_account() -> None:
    """Test reauth updates tokens on matching account and aborts on mismatched account."""
    hass = HomeAssistant()
    existing = ConfigEntry(
        entry_id="entry_1",
        unique_id="8383000012345678",
        data={
            CONF_USERNAME: "user@example.com",
            CONF_ACCOUNT_NUMBER: "8383000012345678",
            CONF_ACCESS_TOKEN: "old_acc",
            CONF_REFRESH_TOKEN: "old_ref",
        },
    )

    flow = _make_flow(hass)
    flow.source = SOURCE_REAUTH
    flow._reauth_entry = existing  # type: ignore[attr-defined]

    reauth_menu = await flow.async_step_reauth(existing.data)
    assert reauth_menu["type"] == "menu"
    assert reauth_menu["step_id"] == "reauth_confirm"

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

        res = await flow.async_step_manual_token({CONF_REFRESH_TOKEN: "new_browser_ref"})
        assert res["type"] == "abort"
        assert res["reason"] == "reauth_successful"
        assert existing.data[CONF_REFRESH_TOKEN] == "fresh_ref"

    # Now verify wrong account aborts
    flow2 = _make_flow(hass)
    flow2.source = SOURCE_REAUTH
    flow2._reauth_entry = existing  # type: ignore[attr-defined]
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
            await flow2.async_step_manual_token({CONF_REFRESH_TOKEN: "other_ref"})
        assert exc_info.value.reason == "wrong_account"
