"""Constants for the Mediacom integration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "mediacom"

CONF_ACCOUNT_NUMBER = "account_number"
CONF_ACCESS_TOKEN = "access_token"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_TOKEN_EXPIRES_AT = "token_expires_at"
CONF_CLIENT_ID = "client_id"
CONF_TWO_FA_CODE = "two_fa_code"
CONF_TWO_FA_CONTACT = "two_fa_contact"
CONF_TWO_FA_CHANNEL = "two_fa_channel"

# Mediacom access and refresh tokens expire in 1799s (~30 minutes).
# Polling every 15 minutes with a 1000s refresh leeway rotates tokens
# on every cycle well before expiration.
DEFAULT_SCAN_INTERVAL = timedelta(minutes=15)
TOKEN_REFRESH_LEEWAY_SECONDS = 1000

MANUFACTURER = "Mediacom Communications"
PORTAL_URL = "https://support.mediacomcable.com/Dashboard"
