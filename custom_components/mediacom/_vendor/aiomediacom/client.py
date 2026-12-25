"""Async HTTP client for the Mediacom Cable account portal API."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import logging
from typing import Any
import uuid

import aiohttp

from .const import (
    API_BASE_URL,
    DEFAULT_CLIENT_ID,
    DEFAULT_TIMEOUT,
    ENDPOINT_ANNOUNCEMENTS,
    ENDPOINT_AUTH_TOKEN,
    ENDPOINT_BILLING,
    ENDPOINT_CUSTOMER_AUTH,
    ENDPOINT_GET_ACCOUNT,
    ENDPOINT_GET_AUTH_INFO,
    ENDPOINT_GET_CONTACT_PREFERENCES,
    ENDPOINT_INTERNET_USAGE,
    ENDPOINT_LATEST_STATEMENT,
    ENDPOINT_OUTAGE_AND_ALERTS,
    ENDPOINT_PAPERLESS_CHECK,
    ENDPOINT_PAYMENT_HISTORY,
    ENDPOINT_PAYMENT_PROFILES,
    ENDPOINT_REMOVE_TOKEN,
    ENDPOINT_UNAVAILABLE_FEATURES,
    REFRESH_CONTEXT_2FA,
    TWO_FA_CHANNEL_SMS,
)
from .exceptions import (
    MediacomApiError,
    MediacomAuthError,
    MediacomCaptchaRequiredError,
    MediacomConnectionError,
    MediacomFeatureUnavailableError,
    MediacomInvalidAuthError,
    MediacomInvalidTwoFactorCodeError,
    MediacomSessionExpiredError,
    MediacomTwoFactorError,
)
from .models import (
    AccountData,
    Announcement,
    AuthInfo,
    BillingData,
    InternetUsageData,
    LoginResult,
    MediacomSnapshot,
    OutageAndAlertsData,
    SystemStatusData,
    TokenData,
    TwoFactorInfo,
    _parse_iso_date,
    _safe_float,
    _safe_int,
)

_LOGGER = logging.getLogger(__name__)

TokenUpdateCallback = Callable[[TokenData], Awaitable[None] | None]


class MediacomClient:
    """Async API client for support.mediacomcable.com."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        tokens: TokenData | None = None,
        client_id: str = DEFAULT_CLIENT_ID,
        base_url: str = API_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
        on_token_update: TokenUpdateCallback | None = None,
    ) -> None:
        self._session = session
        self._tokens = tokens
        self._client_id = client_id
        self._base_url = base_url.rstrip("/")
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._on_token_update = on_token_update
        self._refresh_lock = asyncio.Lock()

    @property
    def tokens(self) -> TokenData | None:
        """Return the current OAuth token pair."""
        return self._tokens

    @property
    def client_id(self) -> str:
        """Return the OAuth client_id."""
        return self._client_id

    def set_tokens(self, tokens: TokenData) -> None:
        """Update stored tokens directly."""
        self._tokens = tokens

    async def _notify_token_update(self, tokens: TokenData) -> None:
        if self._on_token_update is None:
            return
        result = self._on_token_update(tokens)
        if isinstance(result, Awaitable):
            await result

    def _build_headers(
        self,
        *,
        authenticated: bool = True,
        content_type: str | None = "application/json",
        force_fresh: bool = False,
    ) -> dict[str, str]:
        headers: dict[str, str] = {
            "Accept": "application/json, text/plain, */*",
            "Origin": "https://support.mediacomcable.com",
            "Referer": "https://support.mediacomcable.com/Log/In",
            "X-Request-Id": str(uuid.uuid4()),
        }
        if content_type:
            headers["Content-Type"] = content_type
        if force_fresh:
            headers["X-Force-Fresh-Data"] = "true"
        if authenticated:
            if not self._tokens or not self._tokens.access_token:
                raise MediacomSessionExpiredError("No access token available")
            headers["Authorization"] = f"Bearer {self._tokens.access_token}"
        return headers

    async def _read_json_safe(self, response: aiohttp.ClientResponse) -> Any:
        try:
            return await response.json(content_type=None)
        except Exception:  # noqa: BLE001
            text = await response.text()
            return {"_raw_text": text}

    def _build_auth_cookies(
        self,
        *,
        refresh_token: str | None = None,
        access_token: str | None = None,
    ) -> dict[str, str]:
        """Build Mediacom double-submit auth cookies matching the portal backend."""
        cookies: dict[str, str] = {}
        eff_access = access_token or (
            self._tokens.access_token if self._tokens else ""
        )
        eff_refresh = refresh_token or (
            self._tokens.refresh_token if self._tokens else ""
        )
        if eff_access:
            cookies["access_token_cookie"] = eff_access
            cookies["self_care_auth_token"] = eff_access
        if eff_refresh:
            cookies["refresh_token_cookie"] = eff_refresh
        return cookies

    async def _post_token(self, form_data: dict[str, str]) -> dict[str, Any]:
        url = f"{self._base_url}{ENDPOINT_AUTH_TOKEN}"
        headers = self._build_headers(
            authenticated=False,
            content_type="application/x-www-form-urlencoded",
        )
        cookies: dict[str, str] | None = None
        if form_data.get("grant_type") == "refresh_token":
            cookies = self._build_auth_cookies(
                refresh_token=form_data.get("refresh_token"),
            )
        try:
            async with self._session.post(
                url,
                data=form_data,
                headers=headers,
                cookies=cookies,
                timeout=self._timeout,
            ) as response:
                payload = await self._read_json_safe(response)
                if response.status == 200 and isinstance(payload, dict):
                    if "access_token" not in payload:
                        raise MediacomAuthError("Token response missing access_token")
                    return payload

                err_code = ""
                err_desc = ""
                if isinstance(payload, dict):
                    err_code = str(
                        payload.get("error")
                        or payload.get("Message")
                        or payload.get("message")
                        or ""
                    )
                    err_desc = str(
                        payload.get("error_description")
                        or payload.get("_raw_text")
                        or ""
                    )
                combined = f"{err_code} {err_desc}".upper()
                _LOGGER.warning(
                    "Mediacom token request (%s) failed: status=%s error=%r description=%r",
                    form_data.get("grant_type"),
                    response.status,
                    err_code[:120],
                    err_desc[:200],
                )

                if response.status in (400, 403) and (
                    "CAPTCHA" in combined or "RECAPTCHA" in combined
                ):
                    raise MediacomCaptchaRequiredError(
                        f"Mediacom requires reCAPTCHA verification ({err_code or response.status})"
                    )
                if form_data.get("grant_type") == "refresh_token" and response.status in (
                    400,
                    401,
                    403,
                ):
                    raise MediacomSessionExpiredError(
                        f"Refresh token expired or invalid ({response.status})"
                    )
                if response.status in (400, 401) and (
                    "INVALID_GRANT" in combined or err_code.lower() == "invalid_grant"
                ):
                    raise MediacomInvalidAuthError(
                        err_desc or "Invalid Mediacom credentials"
                    )
                if response.status in (401, 403):
                    raise MediacomAuthError(
                        f"Authentication failed with status {response.status}: {err_code or err_desc}"
                    )
                raise MediacomApiError(
                    f"Token endpoint returned HTTP {response.status}",
                    status=response.status,
                )
        except aiohttp.ClientError as err:
            raise MediacomConnectionError(
                f"Error connecting to Mediacom auth endpoint: {err}"
            ) from err
        except TimeoutError as err:
            raise MediacomConnectionError("Timed out contacting Mediacom auth") from err

    async def _request(
        self,
        method: str,
        endpoint: str,
        *,
        json_body: Any | None = None,
        raw_body: str | None = None,
        content_type: str | None = "application/json",
        retry_on_401: bool = True,
        force_fresh: bool = False,
        expected_statuses: tuple[int, ...] = (200,),
    ) -> tuple[int, Any]:
        """Execute an authenticated API request with optional single 401 refresh retry."""
        url = f"{self._base_url}{endpoint}"
        headers = self._build_headers(
            authenticated=True,
            content_type=content_type,
            force_fresh=force_fresh,
        )
        kwargs: dict[str, Any] = {
            "headers": headers,
            "cookies": self._build_auth_cookies(),
            "timeout": self._timeout,
        }
        if json_body is not None:
            kwargs["json"] = json_body
        elif raw_body is not None:
            kwargs["data"] = raw_body

        try:
            async with self._session.request(method, url, **kwargs) as response:
                payload = await self._read_json_safe(response)

                if response.status == 401 and retry_on_401:
                    if self._tokens and self._tokens.refresh_token:
                        _LOGGER.debug(
                            "Received HTTP 401 on %s; attempting token refresh",
                            endpoint,
                        )
                        await self.async_refresh_token()
                        return await self._request(
                            method,
                            endpoint,
                            json_body=json_body,
                            raw_body=raw_body,
                            content_type=content_type,
                            retry_on_401=False,
                            force_fresh=force_fresh,
                            expected_statuses=expected_statuses,
                        )
                    raise MediacomSessionExpiredError("Access token rejected (HTTP 401)")

                if response.status in expected_statuses:
                    return response.status, payload

                if response.status == 503 and isinstance(payload, dict):
                    reason = str(payload.get("Reason") or "")
                    if reason.lower() == "featureunavailable" or payload.get("Feature"):
                        raise MediacomFeatureUnavailableError(
                            str(payload.get("Message") or "Feature unavailable"),
                            feature=payload.get("Feature"),
                            status=503,
                        )

                if response.status == 401:
                    raise MediacomSessionExpiredError("Session unauthorized (HTTP 401)")

                raise MediacomApiError(
                    f"Mediacom API {method} {endpoint} failed with HTTP {response.status}",
                    status=response.status,
                )
        except aiohttp.ClientError as err:
            raise MediacomConnectionError(
                f"Network error calling {endpoint}: {err}"
            ) from err
        except TimeoutError as err:
            raise MediacomConnectionError(f"Timeout calling {endpoint}") from err

    async def _revoke_old_token(self, old_access_token: str) -> None:
        """Best-effort revocation of a replaced access token."""
        if not old_access_token:
            return
        try:
            await self._request(
                "POST",
                ENDPOINT_REMOVE_TOKEN,
                raw_body=old_access_token,
                content_type="text/plain",
                retry_on_401=False,
                expected_statuses=(200, 204),
            )
        except MediacomError as err:
            _LOGGER.debug("Best-effort RemoveToken failed (ignoring): %s", err)

    async def async_refresh_token(
        self,
        *,
        refresh_context: str | None = None,
    ) -> TokenData:
        """Refresh and rotate the access + refresh token pair safely."""
        async with self._refresh_lock:
            if not self._tokens or not self._tokens.refresh_token:
                raise MediacomSessionExpiredError("No refresh token available")

            old_access_token = self._tokens.access_token
            form_data: dict[str, str] = {
                "grant_type": "refresh_token",
                "refresh_token": self._tokens.refresh_token,
                "client_id": self._client_id,
            }
            if refresh_context:
                form_data["refresh_context"] = refresh_context

            payload = await self._post_token(form_data)
            new_tokens = TokenData.from_api(payload)
            self._tokens = new_tokens

            await self._notify_token_update(new_tokens)

            if old_access_token and old_access_token != new_tokens.access_token:
                await self._revoke_old_token(old_access_token)

            return new_tokens

    async def async_ensure_valid_token(self, *, leeway_seconds: int = 1000) -> TokenData:
        """Ensure a fresh token is held, rotating proactively before expiry."""
        if not self._tokens:
            raise MediacomSessionExpiredError("Client has no tokens")
        if self._tokens.is_expiring_soon(leeway_seconds=leeway_seconds):
            return await self.async_refresh_token()
        return self._tokens

    async def async_get_auth_info(self) -> AuthInfo:
        """Fetch account association and 2FA authentication status."""
        _, payload = await self._request("POST", ENDPOINT_GET_AUTH_INFO)
        if not isinstance(payload, dict):
            raise MediacomApiError("Unexpected GetAuthInfo response shape")
        return AuthInfo.from_api(payload)

    async def async_get_contact_preferences(self) -> TwoFactorInfo:
        """Fetch 2FA requirement flag and available SMS/Voice contact methods."""
        _, payload = await self._request(
            "POST",
            ENDPOINT_GET_CONTACT_PREFERENCES,
            json_body={},
        )
        if not isinstance(payload, dict):
            raise MediacomApiError("Unexpected GetAccountContactPreferences response")
        return TwoFactorInfo.from_api(payload)

    async def async_login(
        self,
        username: str,
        password: str,
        *,
        recaptcha_scope: str = "",
    ) -> LoginResult:
        """Sign in with username/password and determine whether 2FA is required."""
        form_data: dict[str, str] = {
            "grant_type": "password",
            "username": username,
            "password": password,
            "client_id": self._client_id,
            "scope": recaptcha_scope,
        }
        payload = await self._post_token(form_data)
        tokens = TokenData.from_api(payload)
        self._tokens = tokens
        await self._notify_token_update(tokens)

        auth_info = await self.async_get_auth_info()
        if auth_info.is_customer_authentication:
            return LoginResult(
                tokens=tokens,
                auth_info=auth_info,
                two_fa_required=False,
            )

        two_fa_info = await self.async_get_contact_preferences()
        if not two_fa_info.is_obligatory:
            # Portal performs empty CustomerAuthentication + token upgrade when 2FA is optional
            await self._request(
                "POST",
                ENDPOINT_CUSTOMER_AUTH,
                json_body={
                    "TwoFaChannel": "",
                    "TwoFaCode": "",
                    "TwoFaContactPreferenceId": 0,
                },
                expected_statuses=(200,),
            )
            upgraded = await self.async_refresh_token(
                refresh_context=REFRESH_CONTEXT_2FA
            )
            auth_info = await self.async_get_auth_info()
            return LoginResult(
                tokens=upgraded,
                auth_info=auth_info,
                two_fa_required=False,
            )

        return LoginResult(
            tokens=tokens,
            auth_info=auth_info,
            two_fa_required=True,
            contact_preferences=two_fa_info.contact_preferences,
        )

    async def async_request_two_fa_code(
        self,
        contact_preference_id: int,
        channel: str = TWO_FA_CHANNEL_SMS,
    ) -> None:
        """Trigger Mediacom to send a 6-digit 2FA OTP via SMS or Voice.

        Mediacom responds with HTTP 426 Upgrade Required ('2FA Code required')
        when the OTP has been dispatched.
        """
        status, _ = await self._request(
            "POST",
            ENDPOINT_CUSTOMER_AUTH,
            json_body={
                "TwoFaChannel": channel,
                "TwoFaCode": "",
                "TwoFaContactPreferenceId": contact_preference_id,
            },
            expected_statuses=(200, 426),
        )
        if status not in (200, 426):
            raise MediacomTwoFactorError(f"Unexpected status requesting 2FA: {status}")

    async def async_verify_two_fa_code(
        self,
        contact_preference_id: int,
        code: str,
        channel: str = TWO_FA_CHANNEL_SMS,
    ) -> AuthInfo:
        """Submit the 6-digit OTP, upgrade the session token, and return AuthInfo."""
        cleaned_code = code.strip()
        status, _ = await self._request(
            "POST",
            ENDPOINT_CUSTOMER_AUTH,
            json_body={
                "TwoFaChannel": channel,
                "TwoFaCode": cleaned_code,
                "TwoFaContactPreferenceId": contact_preference_id,
            },
            expected_statuses=(200, 406),
        )
        if status == 406:
            raise MediacomInvalidTwoFactorCodeError("Invalid 2FA verification code")

        await self.async_refresh_token(refresh_context=REFRESH_CONTEXT_2FA)
        auth_info = await self.async_get_auth_info()
        if not auth_info.is_customer_authentication:
            raise MediacomTwoFactorError(
                "2FA verification succeeded but session was not promoted"
            )
        return auth_info

    async def async_validate_manual_tokens(
        self,
        refresh_token: str,
        access_token: str = "",
    ) -> AuthInfo:
        """Validate manually supplied browser tokens and rotate immediately."""
        cleaned_refresh = refresh_token.strip()
        cleaned_access = access_token.strip()
        if not cleaned_refresh:
            raise MediacomInvalidAuthError("Refresh token is required")

        self._tokens = TokenData(
            access_token=cleaned_access,
            refresh_token=cleaned_refresh,
            expires_in=0,
            expires_at=0.0,
        )
        # Immediately rotate so HA owns an independent rotating token chain
        await self.async_refresh_token()
        auth_info = await self.async_get_auth_info()
        if not auth_info.is_customer_authentication:
            raise MediacomAuthError(
                "Provided session tokens are not 2FA-authenticated"
            )
        return auth_info

    async def async_get_account(self) -> AccountData:
        """Fetch account overview, connection status, and node upgrade info."""
        _, payload = await self._request("GET", ENDPOINT_GET_ACCOUNT)
        if not isinstance(payload, dict):
            raise MediacomApiError("Unexpected GetAccount response")
        return AccountData.from_api(payload)

    async def async_get_internet_usage(self, zip5: str) -> InternetUsageData:
        """Fetch current and historical monthly internet usage for a 5-digit ZIP."""
        endpoint = ENDPOINT_INTERNET_USAGE.format(zip5=zip5)
        _, payload = await self._request("GET", endpoint)
        if not isinstance(payload, dict):
            raise MediacomApiError("Unexpected InternetUsage response")
        return InternetUsageData.from_api(payload)

    async def async_get_outages_and_alerts(self) -> OutageAndAlertsData:
        """Fetch active outages, storm alerts, and affected customer counts."""
        _, payload = await self._request(
            "POST",
            ENDPOINT_OUTAGE_AND_ALERTS,
            json_body={},
        )
        if not isinstance(payload, dict):
            raise MediacomApiError("Unexpected GetOutageAndAlerts response")
        return OutageAndAlertsData.from_api(payload)

    async def async_get_announcements(self) -> tuple[Announcement, ...]:
        """Fetch portal-wide system announcements."""
        _, payload = await self._request("GET", ENDPOINT_ANNOUNCEMENTS)
        if not isinstance(payload, dict):
            return ()
        raw = payload.get("Announcements") or []
        return tuple(Announcement.from_api(item) for item in raw if isinstance(item, dict))

    async def async_get_unavailable_features(self) -> tuple[str, ...]:
        """Fetch list of currently unavailable Mediacom portal features."""
        _, payload = await self._request("GET", ENDPOINT_UNAVAILABLE_FEATURES)
        if not isinstance(payload, dict):
            return ()
        raw = payload.get("UnavailableFeatures") or []
        return tuple(str(item) for item in raw if item)

    async def _optional_get(self, endpoint: str) -> dict[str, Any] | None:
        """GET a billing/payment endpoint, returning None on 503 FeatureUnavailable."""
        try:
            _, payload = await self._request("GET", endpoint)
        except MediacomFeatureUnavailableError as err:
            _LOGGER.debug(
                "Endpoint %s temporarily unavailable (feature=%s): %s",
                endpoint,
                err.feature,
                err,
            )
            return None
        except MediacomApiError as err:
            if err.status in (404, 503):
                _LOGGER.debug("Optional endpoint %s returned %s", endpoint, err.status)
                return None
            raise
        return payload if isinstance(payload, dict) else None

    async def async_get_billing(
        self,
        system_status: SystemStatusData | None = None,
    ) -> BillingData:
        """Fetch billing, statement, payment history, autopay, and paperless data.

        Gracefully degrades any section flagged in UnavailableFeatures or returning 503.
        """
        skip_billing = (
            system_status.is_feature_unavailable("billing")
            if system_status is not None
            else False
        )
        skip_payments = (
            system_status.is_feature_unavailable("payments")
            if system_status is not None
            else False
        )
        skip_paperless = (
            system_status.is_feature_unavailable("paperless")
            if system_status is not None
            else False
        )

        async def _none() -> None:
            return None

        (
            billing_res,
            statement_res,
            history_res,
            profiles_res,
            paperless_res,
        ) = await asyncio.gather(
            _none() if skip_billing else self._optional_get(ENDPOINT_BILLING),
            _none() if skip_billing else self._optional_get(ENDPOINT_LATEST_STATEMENT),
            (
                _none()
                if (skip_billing or skip_payments)
                else self._optional_get(ENDPOINT_PAYMENT_HISTORY)
            ),
            _none() if skip_payments else self._optional_get(ENDPOINT_PAYMENT_PROFILES),
            _none() if skip_paperless else self._optional_get(ENDPOINT_PAPERLESS_CHECK),
        )

        projected_amount = (
            _safe_float(billing_res.get("ProjectedAmount")) if billing_res else None
        )
        projected_delinquency = (
            _safe_float(billing_res.get("ProjectedDelinquencyAmount"))
            if billing_res
            else None
        )

        due_amount = (
            _safe_float(statement_res.get("DueAmount")) if statement_res else None
        )
        due_date = (
            _parse_iso_date(statement_res.get("DueDate")) if statement_res else None
        )
        due_days_left = (
            _safe_int(statement_res.get("DueDaysLeft"))
            if statement_res and statement_res.get("DueDaysLeft") is not None
            else None
        )
        stmt_start = (
            _parse_iso_date(statement_res.get("StartDate")) if statement_res else None
        )
        stmt_end = (
            _parse_iso_date(statement_res.get("EndDate")) if statement_res else None
        )
        autopay_date = (
            _parse_iso_date(statement_res.get("AutoPayDate")) if statement_res else None
        )
        items = statement_res.get("Items") if statement_res else None
        stmt_items_count = len(items) if isinstance(items, list) else None

        autopay_enabled: bool | None = None
        autopay_suspended: bool | None = None
        if profiles_res is not None:
            profiles = profiles_res.get("PaymentProfiles") or []
            autopay_enabled = any(
                bool(p.get("IsAutoPay")) and not bool(p.get("IsAutopaySuspended"))
                for p in profiles
                if isinstance(p, dict)
            )
            autopay_suspended = any(
                bool(p.get("IsAutopaySuspended"))
                for p in profiles
                if isinstance(p, dict)
            )

        paperless_enabled: bool | None = None
        if paperless_res is not None and "IsEnabled" in paperless_res:
            paperless_enabled = bool(paperless_res.get("IsEnabled"))

        last_payment_amount: float | None = None
        last_payment_date = None
        last_payment_type: str | None = None
        if history_res is not None:
            history_items = history_res.get("HistoryItems") or []
            if history_items and isinstance(history_items[0], dict):
                latest = history_items[0]
                last_payment_amount = _safe_float(latest.get("Amount"))
                last_payment_date = _parse_iso_date(latest.get("Date"))
                last_payment_type = latest.get("PaymentType")

        return BillingData(
            billing_available=billing_res is not None or statement_res is not None,
            payments_available=profiles_res is not None or history_res is not None,
            paperless_available=paperless_res is not None,
            projected_amount=projected_amount,
            projected_delinquency_amount=projected_delinquency,
            due_amount=due_amount,
            due_date=due_date,
            due_days_left=due_days_left,
            statement_start_date=stmt_start,
            statement_end_date=stmt_end,
            autopay_date=autopay_date,
            statement_items_count=stmt_items_count,
            autopay_enabled=autopay_enabled,
            autopay_suspended=autopay_suspended,
            paperless_enabled=paperless_enabled,
            last_payment_amount=last_payment_amount,
            last_payment_date=last_payment_date,
            last_payment_type=last_payment_type,
        )

    async def async_get_snapshot(
        self,
        *,
        refresh_leeway_seconds: int = 1000,
    ) -> MediacomSnapshot:
        """Fetch a complete, consistent account snapshot for a coordinator update."""
        await self.async_ensure_valid_token(leeway_seconds=refresh_leeway_seconds)

        account, unavailable_features, announcements, outages = await asyncio.gather(
            self.async_get_account(),
            self.async_get_unavailable_features(),
            self.async_get_announcements(),
            self.async_get_outages_and_alerts(),
        )

        system_status = SystemStatusData(
            announcements=announcements,
            unavailable_features=unavailable_features,
        )

        async def _fetch_usage() -> InternetUsageData | None:
            if not account.has_internet or not account.zip_code:
                return None
            return await self.async_get_internet_usage(account.zip_code)

        internet_usage, billing = await asyncio.gather(
            _fetch_usage(),
            self.async_get_billing(system_status),
        )

        return MediacomSnapshot(
            account=account,
            internet_usage=internet_usage,
            outages=outages,
            system_status=system_status,
            billing=billing,
        )
