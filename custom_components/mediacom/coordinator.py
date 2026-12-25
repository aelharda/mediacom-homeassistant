"""DataUpdateCoordinator for the Mediacom integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    DEFAULT_CLIENT_ID,
    MediacomApiError,
    MediacomAuthError,
    MediacomClient,
    MediacomConnectionError,
    MediacomError,
    MediacomSessionExpiredError,
    MediacomSnapshot,
    TokenData,
)
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_CLIENT_ID,
    CONF_REFRESH_TOKEN,
    CONF_TOKEN_EXPIRES_AT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    TOKEN_REFRESH_LEEWAY_SECONDS,
)

_LOGGER = logging.getLogger(__name__)


class MediacomDataUpdateCoordinator(DataUpdateCoordinator[MediacomSnapshot]):
    """Coordinator managing periodic Mediacom polling and token rotation."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=DEFAULT_SCAN_INTERVAL,
        )
        tokens = TokenData(
            access_token=str(config_entry.data.get(CONF_ACCESS_TOKEN, "")),
            refresh_token=str(config_entry.data.get(CONF_REFRESH_TOKEN, "")),
            expires_at=float(config_entry.data.get(CONF_TOKEN_EXPIRES_AT, 0.0)),
        )
        client_id = str(config_entry.data.get(CONF_CLIENT_ID, DEFAULT_CLIENT_ID))

        self.client = MediacomClient(
            session=async_get_clientsession(hass),
            tokens=tokens,
            client_id=client_id,
            on_token_update=self._async_persist_tokens,
        )

    async def _async_persist_tokens(self, tokens: TokenData) -> None:
        """Persist newly rotated access and refresh tokens to the config entry."""
        new_data = {
            **self.config_entry.data,
            CONF_ACCESS_TOKEN: tokens.access_token,
            CONF_REFRESH_TOKEN: tokens.refresh_token,
            CONF_TOKEN_EXPIRES_AT: tokens.expires_at,
        }
        self.hass.config_entries.async_update_entry(
            self.config_entry,
            data=new_data,
        )
        _LOGGER.debug("Persisted rotated Mediacom OAuth tokens")

    async def _async_update_data(self) -> MediacomSnapshot:
        """Fetch latest account, usage, outage, and billing data from Mediacom."""
        try:
            return await self.client.async_get_snapshot(
                refresh_leeway_seconds=TOKEN_REFRESH_LEEWAY_SECONDS
            )
        except (MediacomSessionExpiredError, MediacomAuthError) as err:
            raise ConfigEntryAuthFailed(
                "Mediacom session expired; please sign in again"
            ) from err
        except (MediacomConnectionError, MediacomApiError, MediacomError) as err:
            raise UpdateFailed(f"Error communicating with Mediacom API: {err}") from err
