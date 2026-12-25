"""Unit tests for the Mediacom one-click web auth helper, callback views, and external flow."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from homeassistant.core import HomeAssistant

from custom_components.mediacom.api import AuthInfo, TokenData
from custom_components.mediacom.auth_views import (
    AUTH_CALLBACK_PATH,
    AUTH_HELPER_PATH,
    MediacomAuthCallbackView,
    MediacomAuthHelperView,
    async_register_web_auth,
)
from custom_components.mediacom.config_flow import MediacomConfigFlow
from custom_components.mediacom.const import (
    CONF_ACCESS_TOKEN,
    CONF_ACCOUNT_NUMBER,
    CONF_REFRESH_TOKEN,
)


@pytest.mark.asyncio
async def test_web_auth_views_happy_path_and_reused_bookmarklet_confirmation() -> None:
    """Test helper page rendering, exact state callback, replay protection, and reused bookmarklet confirmation."""
    hass = HomeAssistant()
    hass.config_entries.flow.async_configure = AsyncMock()

    state = async_register_web_auth(hass, flow_id="flow_abc")
    assert hass.http.register_view.call_count == 2

    # Second registration should NOT re-register HTTP views
    state2 = async_register_web_auth(hass, flow_id="flow_xyz")
    assert hass.http.register_view.call_count == 2

    app = web.Application()
    helper_view = MediacomAuthHelperView(hass)
    cb_view = MediacomAuthCallbackView(hass)
    app.router.add_get(AUTH_HELPER_PATH, helper_view.get)
    app.router.add_get(AUTH_CALLBACK_PATH, cb_view.get)
    app.router.add_post(AUTH_CALLBACK_PATH, cb_view.post)

    async with TestClient(TestServer(app)) as client:
        # 1. Helper page renders with state & bookmarklet
        resp = await client.get(f"/api/mediacom/auth/{state}")
        assert resp.status == 200
        body = await resp.text()
        assert state in body
        assert "Send Mediacom to HA" in body
        assert "https://support.mediacomcable.com/Log/In" in body

        # Unknown state returns 410 Gone
        resp_gone = await client.get("/api/mediacom/auth/invalid-state")
        assert resp_gone.status == 410

        # 2. Callback GET serves fragment-scrubbing HTML
        resp_cb_get = await client.get(AUTH_CALLBACK_PATH)
        assert resp_cb_get.status == 200
        cb_html = await resp_cb_get.text()
        assert "history.replaceState" in cb_html

        # 3. Exact state POST resumes flow_abc immediately
        resp_post = await client.post(
            AUTH_CALLBACK_PATH,
            json={
                "state": state,
                "refresh_token": "tok_refresh_1",
                "access_token": "tok_access_1",
            },
        )
        assert resp_post.status == 200
        assert (await resp_post.json())["status"] == "ok"
        await asyncio.sleep(0)
        hass.config_entries.flow.async_configure.assert_awaited_once_with(
            flow_id="flow_abc",
            user_input={
                "refresh_token": "tok_refresh_1",
                "access_token": "tok_access_1",
            },
        )

        # 4. Reused bookmarklet (old/replayed state) while flow_xyz is pending -> 409 confirm_required
        resp_reuse = await client.post(
            AUTH_CALLBACK_PATH,
            json={
                "state": state,
                "refresh_token": "tok_refresh_2",
                "access_token": "",
                "confirm_latest": False,
            },
        )
        assert resp_reuse.status == 409
        assert (await resp_reuse.json())["status"] == "confirm_required"

        # 5. Same-origin user confirmation completes flow_xyz
        resp_confirm = await client.post(
            AUTH_CALLBACK_PATH,
            json={
                "state": state,
                "refresh_token": "tok_refresh_2",
                "access_token": "tok_access_2",
                "confirm_latest": True,
            },
        )
        assert resp_confirm.status == 200
        await asyncio.sleep(0)
        assert hass.config_entries.flow.async_configure.await_count == 2
        _, kwargs = hass.config_entries.flow.async_configure.call_args
        assert kwargs["flow_id"] == "flow_xyz"
        assert kwargs["user_input"]["refresh_token"] == "tok_refresh_2"

        # 6. No active flows left -> 410 expired
        resp_none = await client.post(
            AUTH_CALLBACK_PATH,
            json={"state": state2, "refresh_token": "tok_refresh_3"},
        )
        assert resp_none.status == 410


@pytest.mark.asyncio
async def test_config_flow_external_web_login_end_to_end() -> None:
    """Test async_step_web_login -> async_external_step_done -> async_step_web_login_finish."""
    hass = HomeAssistant()
    flow = MediacomConfigFlow()
    flow.hass = hass
    flow.flow_id = "flow_ext_1"
    flow._configured_unique_ids = set()  # type: ignore[attr-defined]

    # Step 1: Start external step
    ext = await flow.async_step_web_login()
    assert ext["type"] == "external"
    assert ext["step_id"] == "web_login"
    assert ext["url"].startswith("http://homeassistant.local:8123/api/mediacom/auth/")

    # Step 2: Callback resumes async_step_web_login with captured tokens
    done = await flow.async_step_web_login(
        {
            CONF_REFRESH_TOKEN: "captured_refresh",
            CONF_ACCESS_TOKEN: "captured_access",
        }
    )
    assert done["type"] == "external_done"
    assert done["next_step_id"] == "web_login_finish"

    # Step 3: web_login_finish rotates tokens and creates config entry
    rotated = TokenData(access_token="ha_access", refresh_token="ha_refresh")
    auth_ok = AuthInfo(
        account_numbers=("8383000012340335",),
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

        created = await flow.async_step_web_login_finish()
        assert created["type"] == "create_entry"
        assert created["title"] == "Mediacom (0335)"
        assert created["data"][CONF_ACCOUNT_NUMBER] == "8383000012340335"
        assert created["data"][CONF_REFRESH_TOKEN] == "ha_refresh"
        assert created["data"][CONF_ACCESS_TOKEN] == "ha_access"
        client.async_validate_manual_tokens.assert_awaited_once_with(
            refresh_token="captured_refresh",
            access_token="captured_access",
        )
