"""Config flow for the Mediacom integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components.http import current_request
from homeassistant.config_entries import SOURCE_REAUTH, ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .api import (
    DEFAULT_CLIENT_ID,
    AuthInfo,
    MediacomAuthError,
    MediacomClient,
    MediacomConnectionError,
    MediacomError,
    MediacomInvalidAuthError,
    MediacomSessionExpiredError,
    TokenData,
)
from .auth_views import AUTH_HELPER_PATH, async_register_web_auth
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_ACCOUNT_NUMBER,
    CONF_CLIENT_ID,
    CONF_REFRESH_TOKEN,
    CONF_TOKEN_EXPIRES_AT,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


class MediacomConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Mediacom using guided website sign-in."""

    VERSION = 1

    def __init__(self) -> None:
        self._client: MediacomClient | None = None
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
        """Start guided Mediacom website sign-in directly."""
        return await self.async_step_web_login()

    async def async_step_reauth(
        self,
        entry_data: Mapping[str, Any],
    ) -> ConfigFlowResult:
        """Handle reauthentication when the 30-minute refresh token expires."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Prompt the user before opening the Mediacom sign-in helper."""
        if user_input is not None:
            return await self.async_step_web_login()

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({}),
        )

    async def async_step_web_login(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Open the guided Mediacom sign-in page and wait for browser handoff."""
        if user_input is not None:
            self._web_tokens = {
                CONF_REFRESH_TOKEN: str(
                    user_input.get(CONF_REFRESH_TOKEN, "")
                ).strip(),
                CONF_ACCESS_TOKEN: str(
                    user_input.get(CONF_ACCESS_TOKEN, "")
                ).strip(),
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

    async def _async_finish_auth(
        self,
        auth_info: AuthInfo,
        tokens: TokenData,
    ) -> ConfigFlowResult:
        """Create or update the config entry storing ONLY OAuth tokens."""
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

        if self.source == SOURCE_REAUTH:
            self._abort_if_unique_id_mismatch(reason="wrong_account")
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(),
                data_updates=entry_data,
            )

        self._abort_if_unique_id_configured()
        masked_suffix = (
            account_number[-4:] if len(account_number) >= 4 else account_number
        )
        return self.async_create_entry(
            title=f"Mediacom ({masked_suffix})",
            data=entry_data,
        )
