"""Config flow for the Mediacom integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components.http import current_request
from homeassistant.config_entries import SOURCE_REAUTH, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    DEFAULT_CLIENT_ID,
    TWO_FA_CHANNEL_SMS,
    TWO_FA_CHANNEL_VOICE,
    AuthInfo,
    ContactPreference,
    MediacomAuthError,
    MediacomCaptchaRequiredError,
    MediacomClient,
    MediacomConnectionError,
    MediacomError,
    MediacomInvalidAuthError,
    MediacomInvalidTwoFactorCodeError,
    MediacomSessionExpiredError,
    MediacomTwoFactorError,
    TokenData,
)
from .auth_views import AUTH_HELPER_PATH, async_register_web_auth
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_ACCOUNT_NUMBER,
    CONF_CLIENT_ID,
    CONF_REFRESH_TOKEN,
    CONF_TOKEN_EXPIRES_AT,
    CONF_TWO_FA_CHANNEL,
    CONF_TWO_FA_CODE,
    CONF_TWO_FA_CONTACT,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


class MediacomConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Mediacom with SMS/Voice 2FA and token fallback."""

    VERSION = 1

    def __init__(self) -> None:
        self._client: MediacomClient | None = None
        self._username: str = ""
        self._contact_preferences: tuple[ContactPreference, ...] = ()
        self._selected_contact_id: int | None = None
        self._selected_contact_label: str = ""
        self._selected_channel: str = TWO_FA_CHANNEL_SMS
        self._captcha_triggered: bool = False
        self._web_tokens: dict[str, str] | None = None

    def _get_client(self) -> MediacomClient:
        if self._client is None:
            self._client = MediacomClient(
                session=async_get_clientsession(self.hass),
                client_id=DEFAULT_CLIENT_ID,
            )
        return self._client

    def _resolve_ha_base_url(self) -> str | None:
        """Resolve the Home Assistant URL reachable by the user's current browser."""
        req = current_request.get()
        if req is not None:
            origin = req.headers.get("Origin")
            if origin and origin.startswith(("http://", "https://")):
                return origin.rstrip("/")
            if req.scheme and req.host:
                return f"{req.scheme}://{req.host}".rstrip("/")

        try:
            return get_url(self.hass, allow_internal=True).rstrip("/")
        except NoURLAvailableError:
            return None

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Let the user choose guided web sign-in, direct login, or manual token."""
        return self.async_show_menu(
            step_id="user",
            menu_options=["web_login", "login", "manual_token"],
        )

    async def async_step_reauth(
        self,
        entry_data: Mapping[str, Any],
    ) -> ConfigFlowResult:
        """Handle reauthentication when the 30-minute refresh token expires."""
        self._username = str(entry_data.get(CONF_USERNAME, ""))
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Ask the user how they would like to reauthenticate."""
        return self.async_show_menu(
            step_id="reauth_confirm",
            menu_options=["web_login", "login", "manual_token"],
        )

    async def async_step_web_login(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Open the guided Mediacom web sign-in helper and await browser handoff."""
        if user_input is not None:
            self._web_tokens = {
                CONF_REFRESH_TOKEN: str(user_input.get(CONF_REFRESH_TOKEN, "")).strip(),
                CONF_ACCESS_TOKEN: str(user_input.get(CONF_ACCESS_TOKEN, "")).strip(),
            }
            return self.async_external_step_done(next_step_id="web_login_finish")

        base_url = self._resolve_ha_base_url()
        if not base_url:
            return self.async_abort(reason="no_url_available")

        state = async_register_web_auth(self.hass, self.flow_id)
        helper_url = f"{base_url}{AUTH_HELPER_PATH.format(state=state)}"
        return self.async_external_step(
            step_id="web_login",
            url=helper_url,
        )

    async def async_step_web_login_finish(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Rotate and validate the session tokens handed off from the browser."""
        tokens_input = self._web_tokens or {}
        refresh_token = tokens_input.get(CONF_REFRESH_TOKEN, "")
        access_token = tokens_input.get(CONF_ACCESS_TOKEN, "")

        self._client = MediacomClient(
            session=async_get_clientsession(self.hass),
            client_id=DEFAULT_CLIENT_ID,
        )

        try:
            auth_info = await self._client.async_validate_manual_tokens(
                refresh_token=refresh_token,
                access_token=access_token,
            )
        except (MediacomInvalidAuthError, MediacomSessionExpiredError):
            return self.async_abort(reason="web_auth_invalid_token")
        except MediacomAuthError:
            return self.async_abort(reason="web_auth_not_2fa")
        except MediacomConnectionError:
            return self.async_abort(reason="cannot_connect")
        except MediacomError:
            _LOGGER.exception("Unexpected error finishing Mediacom web sign-in")
            return self.async_abort(reason="unknown")

        if self._client.tokens is None:
            return self.async_abort(reason="unknown")

        return await self._async_finish_auth(auth_info, self._client.tokens)

    async def async_step_login(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Authenticate with Mediacom ID username and password (never stored)."""
        errors: dict[str, str] = {}

        if user_input is not None:
            username = str(user_input[CONF_USERNAME]).strip()
            password = str(user_input[CONF_PASSWORD]).strip()
            self._username = username
            self._client = MediacomClient(
                session=async_get_clientsession(self.hass),
                client_id=DEFAULT_CLIENT_ID,
            )

            try:
                result = await self._client.async_login(username, password)
            except MediacomCaptchaRequiredError as err:
                _LOGGER.warning(
                    "Mediacom login required reCAPTCHA (%s); switching to manual token step",
                    err,
                )
                self._captcha_triggered = True
                return await self.async_step_manual_token()
            except MediacomInvalidAuthError as err:
                _LOGGER.warning("Mediacom login rejected credentials: %s", err)
                errors["base"] = "invalid_auth"
            except MediacomConnectionError as err:
                _LOGGER.warning("Mediacom login connection error: %s", err)
                errors["base"] = "cannot_connect"
            except MediacomAuthError as err:
                _LOGGER.warning("Mediacom login auth error: %s", err)
                errors["base"] = "invalid_auth"
            except MediacomError:
                _LOGGER.exception("Unexpected error during Mediacom login")
                errors["base"] = "unknown"
            else:
                if not result.two_fa_required:
                    return await self._async_finish_auth(
                        result.auth_info, result.tokens
                    )

                usable_contacts = tuple(
                    pref
                    for pref in result.contact_preferences
                    if pref.sms_available or pref.voice_available
                )
                if not usable_contacts:
                    errors["base"] = "no_2fa_contact"
                else:
                    self._contact_preferences = usable_contacts
                    return await self.async_step_two_fa_channel()

        schema = vol.Schema(
            {
                vol.Required(CONF_USERNAME, default=self._username): TextSelector(
                    TextSelectorConfig(
                        type=TextSelectorType.TEXT,
                        autocomplete="username",
                    )
                ),
                vol.Required(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(
                        type=TextSelectorType.PASSWORD,
                        autocomplete="current-password",
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="login",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_two_fa_channel(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Let the user choose masked phone number and SMS/Voice delivery channel."""
        errors: dict[str, str] = {}
        client = self._get_client()

        contact_by_id = {
            str(pref.preference_id): pref for pref in self._contact_preferences
        }
        contact_options = [
            SelectOptionDict(
                value=str(pref.preference_id),
                label=pref.masked_value or f"Contact {pref.preference_id}",
            )
            for pref in self._contact_preferences
        ]
        channel_options = [
            SelectOptionDict(value=TWO_FA_CHANNEL_SMS, label="SMS text message"),
            SelectOptionDict(value=TWO_FA_CHANNEL_VOICE, label="Voice phone call"),
        ]

        if user_input is not None:
            contact_key = str(user_input[CONF_TWO_FA_CONTACT])
            channel = str(user_input[CONF_TWO_FA_CHANNEL])
            pref = contact_by_id.get(contact_key)

            if pref is None:
                errors["base"] = "no_2fa_contact"
            elif channel == TWO_FA_CHANNEL_SMS and not pref.sms_available:
                errors["base"] = "channel_not_supported"
            elif channel == TWO_FA_CHANNEL_VOICE and not pref.voice_available:
                errors["base"] = "channel_not_supported"
            else:
                try:
                    await client.async_request_two_fa_code(
                        pref.preference_id,
                        channel=channel,
                    )
                except MediacomConnectionError:
                    errors["base"] = "cannot_connect"
                except (MediacomTwoFactorError, MediacomError):
                    _LOGGER.exception("Failed requesting Mediacom 2FA code")
                    errors["base"] = "two_fa_send_failed"
                else:
                    self._selected_contact_id = pref.preference_id
                    self._selected_contact_label = pref.masked_value
                    self._selected_channel = channel
                    return await self.async_step_two_fa_code()

        default_contact = contact_options[0]["value"] if contact_options else ""
        default_channel = (
            TWO_FA_CHANNEL_SMS
            if (
                self._contact_preferences
                and self._contact_preferences[0].sms_available
            )
            else TWO_FA_CHANNEL_VOICE
        )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_TWO_FA_CONTACT,
                    default=default_contact,
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=contact_options,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_TWO_FA_CHANNEL,
                    default=default_channel,
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=channel_options,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="two_fa_channel",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_two_fa_code(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Verify the 6-digit SMS/Voice OTP code and upgrade the session token."""
        errors: dict[str, str] = {}
        client = self._get_client()

        if user_input is not None:
            code = str(user_input[CONF_TWO_FA_CODE]).strip()
            if self._selected_contact_id is None:
                return await self.async_step_two_fa_channel()

            try:
                auth_info = await client.async_verify_two_fa_code(
                    self._selected_contact_id,
                    code=code,
                    channel=self._selected_channel,
                )
            except MediacomInvalidTwoFactorCodeError:
                errors["base"] = "invalid_2fa_code"
            except MediacomSessionExpiredError:
                errors["base"] = "session_expired"
            except MediacomConnectionError:
                errors["base"] = "cannot_connect"
            except (MediacomTwoFactorError, MediacomError):
                _LOGGER.exception("Failed verifying Mediacom 2FA code")
                errors["base"] = "unknown"
            else:
                if client.tokens is None:
                    errors["base"] = "unknown"
                else:
                    return await self._async_finish_auth(auth_info, client.tokens)

        schema = vol.Schema(
            {
                vol.Required(CONF_TWO_FA_CODE): TextSelector(
                    TextSelectorConfig(
                        type=TextSelectorType.TEXT,
                        autocomplete="one-time-code",
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="two_fa_code",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "contact": self._selected_contact_label,
                "channel": self._selected_channel,
            },
        )

    async def async_step_manual_token(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Fallback step accepting a browser refresh token when reCAPTCHA blocks login."""
        errors: dict[str, str] = {}
        if self._captcha_triggered and user_input is None:
            errors["base"] = "captcha_required"
            self._captcha_triggered = False

        if user_input is not None:
            refresh_token = str(user_input[CONF_REFRESH_TOKEN]).strip()
            access_token = str(user_input.get(CONF_ACCESS_TOKEN, "")).strip()
            self._client = MediacomClient(
                session=async_get_clientsession(self.hass),
                client_id=DEFAULT_CLIENT_ID,
            )

            try:
                auth_info = await self._client.async_validate_manual_tokens(
                    refresh_token=refresh_token,
                    access_token=access_token,
                )
            except (MediacomInvalidAuthError, MediacomSessionExpiredError):
                errors["base"] = "invalid_token"
            except MediacomAuthError:
                errors["base"] = "token_not_2fa_verified"
            except MediacomConnectionError:
                errors["base"] = "cannot_connect"
            except MediacomError:
                _LOGGER.exception("Unexpected error validating manual Mediacom token")
                errors["base"] = "unknown"
            else:
                if self._client.tokens is None:
                    errors["base"] = "unknown"
                else:
                    return await self._async_finish_auth(
                        auth_info, self._client.tokens
                    )

        schema = vol.Schema(
            {
                vol.Required(CONF_REFRESH_TOKEN): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                vol.Optional(CONF_ACCESS_TOKEN, default=""): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(
            step_id="manual_token",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "portal_url": "https://support.mediacomcable.com",
            },
        )

    async def _async_finish_auth(
        self,
        auth_info: AuthInfo,
        tokens: TokenData,
    ) -> ConfigFlowResult:
        """Create or update the config entry storing ONLY OAuth tokens (no password)."""
        client = self._get_client()
        account_number = auth_info.primary_account_number
        if not account_number:
            account = await client.async_get_account()
            account_number = account.account_number

        if not account_number:
            return self.async_abort(reason="no_account")

        await self.async_set_unique_id(account_number)

        entry_data: dict[str, Any] = {
            CONF_ACCOUNT_NUMBER: account_number,
            CONF_ACCESS_TOKEN: tokens.access_token,
            CONF_REFRESH_TOKEN: tokens.refresh_token,
            CONF_TOKEN_EXPIRES_AT: tokens.expires_at,
            CONF_CLIENT_ID: client.client_id,
        }
        if self._username:
            entry_data[CONF_USERNAME] = self._username

        if self.source == SOURCE_REAUTH:
            self._abort_if_unique_id_mismatch(reason="wrong_account")
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(),
                data_updates=entry_data,
            )

        self._abort_if_unique_id_configured()
        masked_suffix = account_number[-4:] if len(account_number) >= 4 else account_number
        return self.async_create_entry(
            title=f"Mediacom ({masked_suffix})",
            data=entry_data,
        )
