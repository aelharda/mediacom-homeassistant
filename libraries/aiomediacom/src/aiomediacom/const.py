"""Constants for the aiomediacom client library."""

from __future__ import annotations

API_BASE_URL = "https://support.mediacomcable.com/api/api"
DEFAULT_CLIENT_ID = "support-site"
DEFAULT_TIMEOUT = 30.0

# Binary GiB used by Mediacom's portal when displaying "GB" values
BYTES_PER_GIB = 1024**3
UNLIMITED_QUOTA_GIB_THRESHOLD = 90_000.0

# Auth endpoints
ENDPOINT_AUTH_TOKEN = "/auth/token"
ENDPOINT_GET_AUTH_INFO = "/CustomerAuth/GetAuthInfo"
ENDPOINT_REMOVE_TOKEN = "/CustomerAuth/RemoveToken"
ENDPOINT_GET_CONTACT_PREFERENCES = (
    "/MediacomIdManagement/GetAccountContactPreferences"
)
ENDPOINT_CUSTOMER_AUTH = "/MediacomIdManagement/CustomerAuthentication"

# Read-only data endpoints
ENDPOINT_GET_ACCOUNT = "/Customer/GetAccount"
ENDPOINT_INTERNET_USAGE = "/InternetUsage/{zip5}"
ENDPOINT_OUTAGE_AND_ALERTS = "/Customer/GetOutageAndAlerts"
ENDPOINT_ANNOUNCEMENTS = "/Customer/Announcements"
ENDPOINT_UNAVAILABLE_FEATURES = "/Settings/UnavailableFeatures"

# Billing & Payment endpoints
ENDPOINT_BILLING = "/Billing/Billing"
ENDPOINT_LATEST_STATEMENT = "/Billing/LatestStatementData"
ENDPOINT_PAYMENT_HISTORY = "/Billing/PaymentHistory"
ENDPOINT_PAYMENT_PROFILES = "/Payment/GetProfiles"
ENDPOINT_PAPERLESS_CHECK = "/PaperlessBilling/Check"

# Refresh context required to promote a token after completing 2FA
REFRESH_CONTEXT_2FA = "checkIf2FAVerified"

# Two-factor channels supported by Mediacom
TWO_FA_CHANNEL_SMS = "SMS"
TWO_FA_CHANNEL_VOICE = "Voice"
