"""HTTP views for Mediacom's one-click browser sign-in handoff."""

from __future__ import annotations

from dataclasses import dataclass
import html
import logging
import secrets
import time
from typing import Any

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

AUTH_DATA_KEY = f"{DOMAIN}_web_auth"
AUTH_HELPER_PATH = "/api/mediacom/auth/{state}"
AUTH_CALLBACK_PATH = "/api/mediacom/callback"
PENDING_AUTH_TTL_SECONDS = 600


@dataclass(slots=True)
class PendingWebAuth:
    """Tracks a pending ConfigFlow awaiting browser token handoff."""

    state: str
    flow_id: str
    created_at: float


def _get_store(hass: HomeAssistant) -> dict[str, Any]:
    return hass.data.setdefault(
        AUTH_DATA_KEY,
        {
            "views_registered": False,
            "pending": {},
        },
    )


def _prune_expired(pending: dict[str, PendingWebAuth], now: float | None = None) -> None:
    current = time.monotonic() if now is None else now
    expired = [
        key
        for key, item in pending.items()
        if (current - item.created_at) > PENDING_AUTH_TTL_SECONDS
    ]
    for key in expired:
        pending.pop(key, None)


def async_register_web_auth(hass: HomeAssistant, flow_id: str) -> str:
    """Register HTTP auth views once and create a one-time state for a flow."""
    store = _get_store(hass)
    if not store["views_registered"]:
        hass.http.register_view(MediacomAuthHelperView(hass))
        hass.http.register_view(MediacomAuthCallbackView(hass))
        store["views_registered"] = True

    pending: dict[str, PendingWebAuth] = store["pending"]
    _prune_expired(pending)

    for existing_state in [k for k, v in pending.items() if v.flow_id == flow_id]:
        pending.pop(existing_state, None)

    state = secrets.token_urlsafe(32)
    pending[state] = PendingWebAuth(
        state=state,
        flow_id=flow_id,
        created_at=time.monotonic(),
    )
    return state


_HELPER_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Sign in to Mediacom</title>
  <style>
    :root {
      color-scheme: light dark;
      --bg: #f4f6f9;
      --card: #ffffff;
      --text: #1b2430;
      --muted: #526071;
      --accent: #0b63ce;
      --accent-hover: #084da3;
      --border: #d9e2ec;
      --pill-bg: #eef5ff;
      --tip-bg: #fff8e6;
      --tip-border: #f0c36d;
      --tip-text: #7a5200;
    }
    @media (prefers-color-scheme: dark) {
      :root {
        --bg: #11161d;
        --card: #1b222c;
        --text: #eef2f6;
        --muted: #9aa7b8;
        --accent: #3b8ef3;
        --accent-hover: #5aa1f7;
        --border: #2c3645;
        --pill-bg: #16283f;
        --tip-bg: #2e2510;
        --tip-border: #7a5a18;
        --tip-text: #f5d27a;
      }
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      padding: 28px 16px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    .card {
      max-width: 560px;
      margin: 0 auto;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 28px;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.08);
    }
    h1 {
      margin: 0 0 6px;
      font-size: 1.45rem;
    }
    .subtitle {
      margin: 0 0 22px;
      color: var(--muted);
      font-size: 0.95rem;
    }
    .step {
      display: flex;
      gap: 14px;
      padding: 16px 0;
      border-top: 1px solid var(--border);
    }
    .step:first-of-type { border-top: none; padding-top: 0; }
    .num {
      width: 28px;
      height: 28px;
      border-radius: 999px;
      background: var(--accent);
      color: #fff;
      font-weight: 700;
      font-size: 0.9rem;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      flex-shrink: 0;
      margin-top: 2px;
    }
    .step-body { flex: 1; }
    .step-title {
      font-weight: 600;
      font-size: 1rem;
      margin: 0 0 4px;
    }
    .step-desc {
      margin: 0 0 12px;
      color: var(--muted);
      font-size: 0.92rem;
    }
    .step-desc:last-child { margin-bottom: 0; }
    kbd {
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 0.82rem;
      padding: 2px 6px;
      border: 1px solid var(--border);
      border-radius: 5px;
      background: var(--bg);
    }
    .drag-row {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 12px;
    }
    a.drag-pill {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      background: var(--pill-bg);
      color: var(--accent);
      border: 2px dashed var(--accent);
      border-radius: 10px;
      padding: 10px 16px;
      font-weight: 700;
      font-size: 0.95rem;
      text-decoration: none;
      cursor: grab;
      user-select: none;
    }
    a.drag-pill:hover {
      background: var(--accent);
      color: #fff;
    }
    a.primary-btn {
      display: inline-block;
      background: var(--accent);
      color: #fff;
      text-decoration: none;
      border-radius: 10px;
      padding: 11px 18px;
      font-weight: 600;
      font-size: 0.95rem;
    }
    a.primary-btn:hover { background: var(--accent-hover); }
    button.link-btn {
      background: none;
      border: none;
      padding: 0;
      color: var(--muted);
      font-size: 0.85rem;
      text-decoration: underline;
      cursor: pointer;
    }
    button.link-btn:hover { color: var(--text); }
    .drag-tip {
      display: none;
      margin-top: 10px;
      padding: 10px 12px;
      border-radius: 8px;
      background: var(--tip-bg);
      border: 1px solid var(--tip-border);
      color: var(--tip-text);
      font-size: 0.88rem;
    }
    .drag-tip.show { display: block; }
    .footer {
      margin-top: 18px;
      padding-top: 14px;
      border-top: 1px solid var(--border);
      font-size: 0.83rem;
      color: var(--muted);
    }
  </style>
</head>
<body>
  <div class="card">
    <h1>Connect Mediacom</h1>
    <p class="subtitle">Follow these 3 quick steps to link your Mediacom account to Home Assistant.</p>

    <div class="step">
      <div class="num">1</div>
      <div class="step-body">
        <div class="step-title">Drag this button to your Bookmarks Bar</div>
        <p class="step-desc">
          You only need to do this once. If your bookmarks bar is hidden, press <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>B</kbd> (Mac: <kbd>Cmd</kbd>+<kbd>Shift</kbd>+<kbd>B</kbd>).
        </p>
        <div class="drag-row">
          <a id="bookmarklet" class="drag-pill" href="#">Connect Mediacom</a>
          <button id="copy-btn" class="link-btn" type="button">Copy bookmark link instead</button>
        </div>
        <div id="drag-tip" class="drag-tip">
          Don't click here — <strong>click and drag</strong> the button up to your browser's bookmarks bar at the top of the window.
        </div>
      </div>
    </div>

    <div class="step">
      <div class="num">2</div>
      <div class="step-body">
        <div class="step-title">Sign in on Mediacom's website</div>
        <p class="step-desc">Sign in with your Mediacom account and finish the SMS verification code until your Mediacom dashboard loads.</p>
        <a class="primary-btn" href="https://support.mediacomcable.com/Log/In" target="_blank" rel="noopener noreferrer">Open Mediacom Sign-In</a>
      </div>
    </div>

    <div class="step">
      <div class="num">3</div>
      <div class="step-body">
        <div class="step-title">Click &ldquo;Connect Mediacom&rdquo; in your Bookmarks Bar</div>
        <p class="step-desc">While on the Mediacom dashboard tab, click the <strong>Connect Mediacom</strong> bookmark you saved in Step 1. Home Assistant will connect automatically!</p>
      </div>
    </div>

    <div class="footer">
      Your Mediacom password is never sent to or stored in Home Assistant.
    </div>
  </div>

  <script>
    (function () {
      var state = "__STATE__";
      var callbackBase = window.location.origin + "__CALLBACK_PATH__";
      var code =
        "javascript:(()=>{" +
        "if(!location.hostname.endsWith('mediacomcable.com')){" +
          "alert('Open your signed-in Mediacom dashboard tab first, then click Connect Mediacom.');" +
          "return;" +
        "}" +
        "var r=sessionStorage.getItem('RefreshToken');" +
        "var a=sessionStorage.getItem('Token')||'';" +
        "var ok=sessionStorage.getItem('IsCustomer2FAAuthenticated');" +
        "if(!r){" +
          "alert('Please finish signing in to Mediacom first, then click Connect Mediacom again.');" +
          "return;" +
        "}" +
        "if(ok==='false'){" +
          "alert('Please finish the Mediacom 2FA code step first, then click Connect Mediacom again.');" +
          "return;" +
        "}" +
        "location.href=" + JSON.stringify(callbackBase) +
        "+'#s='+encodeURIComponent(" + JSON.stringify(state) + ")" +
        "+'&r='+encodeURIComponent(r)" +
        "+'&a='+encodeURIComponent(a);" +
        "})();";

      var link = document.getElementById("bookmarklet");
      var tip = document.getElementById("drag-tip");
      link.setAttribute("href", code);
      link.addEventListener("click", function (ev) {
        ev.preventDefault();
        tip.classList.add("show");
      });

      var copyBtn = document.getElementById("copy-btn");
      copyBtn.addEventListener("click", function () {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(code).then(function () {
            copyBtn.textContent = "Copied! Create a new bookmark and paste this as its URL";
            setTimeout(function () {
              copyBtn.textContent = "Copy bookmark link instead";
            }, 4000);
          });
        }
      });
    })();
  </script>
</body>
</html>
"""

_CALLBACK_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Connecting Mediacom...</title>
  <style>
    :root {
      color-scheme: light dark;
      --bg: #f4f6f9;
      --card: #ffffff;
      --text: #1b2430;
      --muted: #526071;
      --accent: #0b63ce;
      --ok: #1b7f46;
      --err: #c0392b;
      --border: #d9e2ec;
    }
    @media (prefers-color-scheme: dark) {
      :root {
        --bg: #11161d;
        --card: #1b222c;
        --text: #eef2f6;
        --muted: #9aa7b8;
        --accent: #3b8ef3;
        --ok: #3ad17c;
        --err: #ff6b6b;
        --border: #2c3645;
      }
    }
    body {
      margin: 0;
      padding: 48px 16px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      text-align: center;
    }
    .card {
      max-width: 460px;
      margin: 0 auto;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 32px 28px;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.08);
    }
    .status-badge {
      display: inline-block;
      margin-bottom: 14px;
      padding: 4px 12px;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 700;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      border: 1px solid var(--border);
      color: var(--muted);
    }
    .status-badge.ok {
      color: var(--ok);
      border-color: var(--ok);
    }
    .status-badge.err {
      color: var(--err);
      border-color: var(--err);
    }
    .status-badge.pending {
      color: var(--accent);
      border-color: var(--accent);
    }
    h1 { margin: 0 0 8px; font-size: 1.35rem; }
    p { margin: 0 0 18px; color: var(--muted); font-size: 0.95rem; }
    .ok { color: var(--ok); }
    .err { color: var(--err); }
    button {
      background: var(--accent);
      color: #fff;
      border: none;
      border-radius: 10px;
      padding: 11px 20px;
      font-size: 0.95rem;
      font-weight: 600;
      cursor: pointer;
    }
    .hidden { display: none; }
  </style>
</head>
<body>
  <div class="card">
    <div id="badge" class="status-badge pending">Connecting</div>
    <h1 id="title">Connecting to Home Assistant...</h1>
    <p id="msg">Finishing sign-in now.</p>
    <button id="confirm-btn" class="hidden" type="button">Finish Connecting to Home Assistant</button>
  </div>
  <script>
    (function () {
      var badgeEl = document.getElementById("badge");
      var titleEl = document.getElementById("title");
      var msgEl = document.getElementById("msg");
      var confirmBtn = document.getElementById("confirm-btn");

      var rawHash = window.location.hash ? window.location.hash.slice(1) : "";
      if (window.history && window.history.replaceState) {
        window.history.replaceState(null, "", window.location.pathname);
      }

      var params = new URLSearchParams(rawHash);
      var state = params.get("s") || "";
      var refreshToken = params.get("r") || "";
      var accessToken = params.get("a") || "";

      if (!refreshToken) {
        badgeEl.textContent = "Error";
        badgeEl.className = "status-badge err";
        titleEl.textContent = "No Mediacom Session Found";
        titleEl.className = "err";
        msgEl.textContent = "Click the Connect Mediacom bookmark while on your signed-in Mediacom dashboard.";
        return;
      }

      function submit(confirmLatest) {
        confirmBtn.classList.add("hidden");
        badgeEl.textContent = "Connecting";
        badgeEl.className = "status-badge pending";
        titleEl.textContent = "Connecting to Home Assistant...";
        titleEl.className = "";
        msgEl.textContent = "Finishing sign-in now.";

        fetch("__CALLBACK_PATH__", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            state: state,
            refresh_token: refreshToken,
            access_token: accessToken,
            confirm_latest: Boolean(confirmLatest)
          })
        })
          .then(function (resp) {
            return resp.json().catch(function () { return {}; }).then(function (data) {
              return { status: resp.status, data: data };
            });
          })
          .then(function (res) {
            if (res.status === 200 && res.data.status === "ok") {
              badgeEl.textContent = "Connected";
              badgeEl.className = "status-badge ok";
              titleEl.textContent = "Mediacom Connected";
              titleEl.className = "ok";
              msgEl.textContent = "You can close this tab and return to Home Assistant.";
              return;
            }
            if (res.status === 409 && res.data.status === "confirm_required") {
              badgeEl.textContent = "Action Required";
              badgeEl.className = "status-badge pending";
              titleEl.textContent = "Confirm Connection";
              msgEl.textContent = "Click below to connect this Mediacom session to Home Assistant.";
              confirmBtn.classList.remove("hidden");
              return;
            }
            badgeEl.textContent = "Error";
            badgeEl.className = "status-badge err";
            titleEl.textContent = "Could Not Connect";
            titleEl.className = "err";
            msgEl.textContent = (res.data && res.data.message) || "Start Add Integration or Reauthenticate in Home Assistant first, then click the bookmark again.";
          })
          .catch(function () {
            badgeEl.textContent = "Error";
            badgeEl.className = "status-badge err";
            titleEl.textContent = "Connection Error";
            titleEl.className = "err";
            msgEl.textContent = "Could not reach Home Assistant from this browser.";
          });
      }

      confirmBtn.addEventListener("click", function () { submit(true); });
      submit(false);
    })();
  </script>
</body>
</html>
"""


def _render_helper_html(state: str) -> str:
    safe_state = html.escape(state, quote=True)
    return _HELPER_TEMPLATE.replace("__STATE__", safe_state).replace(
        "__CALLBACK_PATH__", AUTH_CALLBACK_PATH
    )


def _render_callback_html() -> str:
    return _CALLBACK_TEMPLATE.replace("__CALLBACK_PATH__", AUTH_CALLBACK_PATH)


class MediacomAuthHelperView(HomeAssistantView):
    """Serves the guided Mediacom web sign-in & bookmarklet helper page."""

    url = AUTH_HELPER_PATH
    name = "api:mediacom:auth_helper"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    async def get(
        self, request: web.Request, state: str | None = None
    ) -> web.Response:
        """Render the helper page if state matches an active pending flow."""
        resolved_state = state or request.match_info.get("state", "")
        store = _get_store(self._hass)
        pending: dict[str, PendingWebAuth] = store["pending"]
        _prune_expired(pending)

        if resolved_state not in pending:
            return web.Response(
                status=410,
                text=(
                    "<html><body style='font-family:sans-serif;padding:24px'>"
                    "<h2>Sign-in link expired</h2>"
                    "<p>Please return to Home Assistant and start Mediacom setup again.</p>"
                    "</body></html>"
                ),
                content_type="text/html",
            )

        return web.Response(
            status=200,
            text=_render_helper_html(resolved_state),
            content_type="text/html",
            headers={"Cache-Control": "no-store"},
        )


class MediacomAuthCallbackView(HomeAssistantView):
    """Receives Mediacom session tokens from the bookmarklet and resumes ConfigFlow."""

    url = AUTH_CALLBACK_PATH
    name = "api:mediacom:auth_callback"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    async def get(self, request: web.Request) -> web.Response:
        """Serve the fragment-reading callback page."""
        return web.Response(
            status=200,
            text=_render_callback_html(),
            content_type="text/html",
            headers={"Cache-Control": "no-store"},
        )

    async def post(self, request: web.Request) -> web.Response:
        """Validate pending flow and forward tokens to the waiting ConfigFlow."""
        try:
            payload = await request.json()
        except Exception:  # noqa: BLE001
            return web.json_response(
                {"status": "error", "message": "Invalid JSON body"},
                status=400,
            )

        if not isinstance(payload, dict):
            return web.json_response(
                {"status": "error", "message": "Invalid payload"},
                status=400,
            )

        state = str(payload.get("state") or "").strip()
        refresh_token = str(payload.get("refresh_token") or "").strip()
        access_token = str(payload.get("access_token") or "").strip()
        confirm_latest = bool(payload.get("confirm_latest", False))

        if not refresh_token:
            return web.json_response(
                {"status": "error", "message": "Missing refresh token"},
                status=400,
            )

        store = _get_store(self._hass)
        pending: dict[str, PendingWebAuth] = store["pending"]
        _prune_expired(pending)

        matched: PendingWebAuth | None = pending.pop(state, None) if state else None
        if matched is None:
            if not pending:
                return web.json_response(
                    {
                        "status": "expired",
                        "message": "Start Add Integration or Reauthenticate in Home Assistant first, then click the bookmark again.",
                    },
                    status=410,
                )
            if not confirm_latest:
                return web.json_response(
                    {"status": "confirm_required"},
                    status=409,
                )
            latest_key = max(pending, key=lambda k: pending[k].created_at)
            matched = pending.pop(latest_key)

        _LOGGER.debug(
            "Received Mediacom browser session handoff for flow %s",
            matched.flow_id,
        )
        self._hass.async_create_task(
            self._hass.config_entries.flow.async_configure(
                flow_id=matched.flow_id,
                user_input={
                    "refresh_token": refresh_token,
                    "access_token": access_token,
                },
            )
        )
        return web.json_response({"status": "ok"})
