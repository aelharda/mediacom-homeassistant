"""Unit tests for the standalone aiomediacom async client library using a real aiohttp test server."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import date
import time
from typing import Any

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
import pytest

from aiomediacom import (
    MediacomCaptchaRequiredError,
    MediacomClient,
    MediacomInvalidAuthError,
    MediacomInvalidTwoFactorCodeError,
    MediacomSessionExpiredError,
    TokenData,
)

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


@asynccontextmanager
async def mock_mediacom_server(routes: list[tuple[str, str, Handler]]):
    """Spin up a real loopback aiohttp.web server implementing Mediacom routes."""
    app = web.Application()
    for method, path, handler in routes:
        app.router.add_route(method, f"/api/api{path}", handler)

    server = TestServer(app)
    await server.start_server()
    try:
        base_url = str(server.make_url("/api/api"))
        async with aiohttp.ClientSession() as session:
            yield session, base_url
    finally:
        await server.close()


@pytest.mark.asyncio
async def test_login_and_sms_2fa_flow() -> None:
    """Test password login -> SMS 2FA (426) -> bad OTP (406) -> valid OTP -> token upgrade."""
    updated_tokens: list[TokenData] = []
    seen_auth_forms: list[dict[str, str]] = []
    seen_2fa_payloads: list[dict[str, Any]] = []
    revoked_tokens: list[str] = []
    is_2fa_verified = False

    async def handle_token(request: web.Request) -> web.Response:
        form = dict(await request.post())
        seen_auth_forms.append(form)
        assert "X-Request-Id" in request.headers
        if form.get("grant_type") == "password":
            return web.json_response(
                {
                    "access_token": "initial_access",
                    "refresh_token": "initial_refresh",
                    "expires_in": 1799,
                    "token_type": "bearer",
                }
            )
        if form.get("grant_type") == "refresh_token":
            assert form.get("refresh_context") == "checkIf2FAVerified"
            return web.json_response(
                {
                    "access_token": "upgraded_access",
                    "refresh_token": "upgraded_refresh",
                    "expires_in": 1799,
                    "token_type": "bearer",
                }
            )
        return web.json_response({"error": "invalid_grant"}, status=400)

    async def handle_auth_info(request: web.Request) -> web.Response:
        return web.json_response(
            {
                "AccountNumbers": ["8383000012345678"],
                "IsCustomerAuthentication": is_2fa_verified,
                "IsCpniEnabled": True,
                "LoginType": "mediacomId",
                "IsLoginAccountAssociationValid": True,
            }
        )

    async def handle_contacts(request: web.Request) -> web.Response:
        return web.json_response(
            {
                "Payload": {
                    "IsTwoFaLoginConfirmationObligatory": True,
                    "ContactPreferences": [
                        {
                            "Id": 42,
                            "PreferenceValue": "(xxx) xxx - 1234",
                            "CanContactBySms": True,
                            "CanContactByPhoneVoice": True,
                            "isStopSMS": False,
                            "isStopVoice": False,
                        }
                    ],
                }
            }
        )

    async def handle_customer_auth(request: web.Request) -> web.Response:
        nonlocal is_2fa_verified
        body = await request.json()
        seen_2fa_payloads.append(body)
        if body["TwoFaCode"] == "":
            return web.json_response({"Message": "2FA Code required"}, status=426)
        if body["TwoFaCode"] == "123456":
            is_2fa_verified = True
            return web.json_response(
                {"Header": {"CustomerMessages": [{"Title": "Success"}]}}
            )
        return web.json_response({"Message": "Invalid code"}, status=406)

    async def handle_remove_token(request: web.Request) -> web.Response:
        revoked_tokens.append(await request.text())
        return web.Response(status=200)

    routes = [
        ("POST", "/auth/token", handle_token),
        ("POST", "/CustomerAuth/GetAuthInfo", handle_auth_info),
        ("POST", "/MediacomIdManagement/GetAccountContactPreferences", handle_contacts),
        ("POST", "/MediacomIdManagement/CustomerAuthentication", handle_customer_auth),
        ("POST", "/CustomerAuth/RemoveToken", handle_remove_token),
    ]

    async with mock_mediacom_server(routes) as (session, base_url):
        client = MediacomClient(
            session,
            base_url=base_url,
            on_token_update=lambda t: updated_tokens.append(t),
        )

        login_result = await client.async_login("user@example.com", "secret")
        assert login_result.two_fa_required is True
        assert len(login_result.contact_preferences) == 1
        assert login_result.contact_preferences[0].preference_id == 42
        assert login_result.contact_preferences[0].sms_available is True

        await client.async_request_two_fa_code(42, channel="SMS")

        with pytest.raises(MediacomInvalidTwoFactorCodeError):
            await client.async_verify_two_fa_code(42, "000000", channel="SMS")

        auth_info = await client.async_verify_two_fa_code(42, "123456", channel="SMS")
        assert auth_info.is_customer_authentication is True
        assert auth_info.primary_account_number == "8383000012345678"
        assert client.tokens is not None
        assert client.tokens.access_token == "upgraded_access"
        assert client.tokens.refresh_token == "upgraded_refresh"
        assert len(updated_tokens) == 2
        assert revoked_tokens == ["initial_access"]
        assert seen_2fa_payloads[0]["TwoFaChannel"] == "SMS"
        assert seen_auth_forms[1]["refresh_context"] == "checkIf2FAVerified"


@pytest.mark.asyncio
async def test_login_captcha_required_and_invalid_credentials() -> None:
    """Test CAPTCHA_REQUIRED and invalid_grant error mapping."""
    responses = iter(
        [
            (403, {"error": "CAPTCHA_REQUIRED"}),
            (400, {"error": "invalid_grant"}),
        ]
    )

    async def handle_token(request: web.Request) -> web.Response:
        status, payload = next(responses)
        return web.json_response(payload, status=status)

    async with mock_mediacom_server([("POST", "/auth/token", handle_token)]) as (
        session,
        base_url,
    ):
        client = MediacomClient(session, base_url=base_url)

        with pytest.raises(MediacomCaptchaRequiredError):
            await client.async_login("user@example.com", "secret")

        with pytest.raises(MediacomInvalidAuthError):
            await client.async_login("user@example.com", "wrong")


@pytest.mark.asyncio
async def test_manual_token_validation_rotates_immediately() -> None:
    """Test manual browser token fallback rotates token and verifies 2FA state."""

    async def handle_token(request: web.Request) -> web.Response:
        form = dict(await request.post())
        assert form["grant_type"] == "refresh_token"
        assert form["refresh_token"] == "browser_refresh_cookie"
        assert request.cookies.get("refresh_token_cookie") == "browser_refresh_cookie"
        return web.json_response(
            {
                "access_token": "rotated_access",
                "refresh_token": "rotated_refresh",
                "expires_in": 1799,
            }
        )

    async def handle_auth_info(request: web.Request) -> web.Response:
        assert request.headers["Authorization"] == "Bearer rotated_access"
        return web.json_response(
            {
                "AccountNumbers": ["8383000099990000"],
                "IsCustomerAuthentication": True,
                "IsCpniEnabled": True,
                "LoginType": "mediacomId",
                "IsLoginAccountAssociationValid": True,
            }
        )

    routes = [
        ("POST", "/auth/token", handle_token),
        ("POST", "/CustomerAuth/GetAuthInfo", handle_auth_info),
    ]
    async with mock_mediacom_server(routes) as (session, base_url):
        client = MediacomClient(session, base_url=base_url)
        auth_info = await client.async_validate_manual_tokens("browser_refresh_cookie")
        assert auth_info.primary_account_number == "8383000099990000"
        assert client.tokens is not None
        assert client.tokens.refresh_token == "rotated_refresh"


@pytest.mark.asyncio
async def test_snapshot_full_and_billing_503_graceful_degradation(
    sample_account_payload: dict[str, Any],
    sample_usage_payload: dict[str, Any],
    sample_outages_payload: dict[str, Any],
) -> None:
    """Test full snapshot and graceful 503 FeatureUnavailable degradation."""
    outage_mode = True

    async def handle_account(request: web.Request) -> web.Response:
        return web.json_response(sample_account_payload)

    async def handle_unavailable(request: web.Request) -> web.Response:
        features = ["payments", "billing", "paperless"] if outage_mode else []
        return web.json_response({"UnavailableFeatures": features})

    async def handle_announcements(request: web.Request) -> web.Response:
        items = (
            [
                {
                    "Type": "Temporary System Interruption",
                    "Text": "Third-party billing outage",
                    "Link": "https://support.mediacomcable.com/Log/In",
                }
            ]
            if outage_mode
            else []
        )
        return web.json_response({"Announcements": items})

    async def handle_outages(request: web.Request) -> web.Response:
        return web.json_response(sample_outages_payload)

    async def handle_usage(request: web.Request) -> web.Response:
        return web.json_response(sample_usage_payload)

    async def handle_billing(request: web.Request) -> web.Response:
        return web.json_response(
            {"ProjectedAmount": 89.99, "ProjectedDelinquencyAmount": 0.0}
        )

    async def handle_statement(request: web.Request) -> web.Response:
        return web.json_response(
            {
                "DueAmount": 89.99,
                "DueDate": "2027-01-05T00:00:00",
                "DueDaysLeft": 11,
                "StartDate": "2026-12-17T00:00:00",
                "EndDate": "2027-01-16T00:00:00",
                "AutoPayDate": "2027-01-05T00:00:00",
                "Items": [{"Description": "2 Gig Internet", "Amount": 89.99}],
            }
        )

    async def handle_history(request: web.Request) -> web.Response:
        return web.json_response(
            {
                "HistoryItems": [
                    {
                        "Date": "2026-12-05T00:00:00",
                        "Amount": 89.99,
                        "PaymentType": "CreditCard",
                    }
                ]
            }
        )

    async def handle_profiles(request: web.Request) -> web.Response:
        return web.json_response(
            {"PaymentProfiles": [{"IsAutoPay": True, "IsAutopaySuspended": False}]}
        )

    async def handle_paperless(request: web.Request) -> web.Response:
        return web.json_response(
            {
                "Message": "Feature unavailable",
                "Reason": "FeatureUnavailable",
                "Feature": "paperless",
            },
            status=503,
        )

    routes = [
        ("GET", "/Customer/GetAccount", handle_account),
        ("GET", "/Settings/UnavailableFeatures", handle_unavailable),
        ("GET", "/Customer/Announcements", handle_announcements),
        ("POST", "/Customer/GetOutageAndAlerts", handle_outages),
        ("GET", "/InternetUsage/50309", handle_usage),
        ("GET", "/Billing/Billing", handle_billing),
        ("GET", "/Billing/LatestStatementData", handle_statement),
        ("GET", "/Billing/PaymentHistory", handle_history),
        ("GET", "/Payment/GetProfiles", handle_profiles),
        ("GET", "/PaperlessBilling/Check", handle_paperless),
    ]

    fresh_tokens = TokenData(
        access_token="valid_access",
        refresh_token="valid_refresh",
        expires_in=1799,
        expires_at=time.time() + 1700,
    )

    async with mock_mediacom_server(routes) as (session, base_url):
        client = MediacomClient(session, tokens=fresh_tokens, base_url=base_url)

        # Case 1: Billing provider outage via UnavailableFeatures
        snap = await client.async_get_snapshot(refresh_leeway_seconds=300)
        assert snap.account.zip_code == "50309"
        assert snap.account.is_connected is True
        assert snap.internet_usage is not None
        assert snap.internet_usage.current is not None
        assert snap.internet_usage.current.download_gb == 822.43
        assert snap.internet_usage.current.upload_gb == 24.27
        assert snap.internet_usage.current.total_gb == 846.69
        assert snap.internet_usage.current.is_unlimited is True
        assert snap.internet_usage.current.upload_quota_percentage == 2.4
        assert snap.outages.affected_customers_threshold == 10000
        assert snap.system_status.has_active_notice is True
        assert snap.billing.billing_available is False
        assert snap.billing.projected_amount is None

        # Case 2: Billing online, paperless still 503 FeatureUnavailable
        outage_mode = False
        snap = await client.async_get_snapshot(refresh_leeway_seconds=300)
        assert snap.billing.billing_available is True
        assert snap.billing.projected_amount == 89.99
        assert snap.billing.due_date == date(2027, 1, 5)
        assert snap.billing.autopay_enabled is True
        assert snap.billing.last_payment_amount == 89.99
        assert snap.billing.paperless_enabled is None


@pytest.mark.asyncio
async def test_401_retry_and_expired_refresh_raises_session_expired() -> None:
    """Test HTTP 401 triggers refresh retry, and failed refresh raises SessionExpired."""
    refresh_calls = 0

    async def handle_announcements(request: web.Request) -> web.Response:
        if request.headers.get("Authorization") == "Bearer stale_access":
            return web.Response(status=401)
        return web.json_response({"Announcements": []})

    async def handle_token(request: web.Request) -> web.Response:
        nonlocal refresh_calls
        refresh_calls += 1
        if refresh_calls == 1:
            return web.json_response(
                {
                    "access_token": "new_access",
                    "refresh_token": "new_refresh",
                    "expires_in": 1799,
                }
            )
        return web.json_response({"error": "invalid_grant"}, status=400)

    async def handle_remove(request: web.Request) -> web.Response:
        return web.Response(status=200)

    routes = [
        ("GET", "/Customer/Announcements", handle_announcements),
        ("POST", "/auth/token", handle_token),
        ("POST", "/CustomerAuth/RemoveToken", handle_remove),
    ]
    tokens = TokenData(
        access_token="stale_access",
        refresh_token="good_refresh",
        expires_in=1799,
        expires_at=time.time() + 1700,
    )

    async with mock_mediacom_server(routes) as (session, base_url):
        client = MediacomClient(session, tokens=tokens, base_url=base_url)

        announcements = await client.async_get_announcements()
        assert announcements == ()
        assert client.tokens is not None
        assert client.tokens.access_token == "new_access"

        with pytest.raises(MediacomSessionExpiredError):
            await client.async_refresh_token()


@pytest.mark.asyncio
async def test_refresh_lock_serializes_concurrent_refreshes() -> None:
    """Ensure concurrent refresh calls are serialized by asyncio.Lock."""
    counter = 0

    async def handle_token(request: web.Request) -> web.Response:
        nonlocal counter
        counter += 1
        await asyncio.sleep(0.02)
        return web.json_response(
            {
                "access_token": f"tok_{counter}",
                "refresh_token": f"ref_{counter}",
                "expires_in": 1799,
            }
        )

    async def handle_remove(request: web.Request) -> web.Response:
        return web.Response(status=200)

    routes = [
        ("POST", "/auth/token", handle_token),
        ("POST", "/CustomerAuth/RemoveToken", handle_remove),
    ]
    tokens = TokenData(
        access_token="tok_0",
        refresh_token="ref_0",
        expires_in=1799,
        expires_at=time.time() + 1700,
    )

    async with mock_mediacom_server(routes) as (session, base_url):
        client = MediacomClient(session, tokens=tokens, base_url=base_url)
        res1, res2 = await asyncio.gather(
            client.async_refresh_token(),
            client.async_refresh_token(),
        )
        assert {res1.access_token, res2.access_token} == {"tok_1", "tok_2"}
