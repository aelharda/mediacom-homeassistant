"""HTTP views for Mediacom's one-click browser sign-in handoff.

Flow overview:
1. ConfigFlow's ``async_step_web_login`` registers a short-lived CSRF ``state``
   and opens ``/api/mediacom/auth/{state}`` via ``async_external_step``.
2. The helper page lets the user drag a reusable bookmarklet ("Send to HA") to
   their bookmarks bar and open ``https://support.mediacomcable.com/Log/In``.
3. After signing in (completing Mediacom's real reCAPTCHA + SMS 2FA), the user
   clicks the bookmarklet. It reads ``sessionStorage.RefreshToken`` & ``Token``
   and navigates the Mediacom tab to ``<HA>/api/mediacom/callback#s=...&r=...&a=...``.
   - Using the URL ``#fragment`` keeps tokens out of HTTP request logs & proxies.
   - Navigating away from Mediacom immediately stops Mediacom's 2-minute
     keep-alive rotation so Home Assistant takes over the token chain cleanly.
4. ``/api/mediacom/callback`` strips the fragment from browser history, POSTs
   the tokens same-origin to HA's backend, and resumes the waiting ConfigFlow.
"""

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
    store = hass.data.setdefault(
        AUTH_DATA_KEY,
        {
            "views_registered": False,
            "pending": {},
        },
    )
    return store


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

    # Replace any older pending entry for the same flow_id
    for existing_state in [
        k for k, v in pending.items() if v.flow_id == flow_id
    ]:
        pending.pop(existing_state, None)

    state = secrets.token_urlsafe(32)
    pending[state] = PendingWebAuth(
        state=state,
        flow_id=flow_id,
        created_at=time.monotonic(),
    )
    return state


def _render_helper_html(state: str) -> str:
    safe_state = html.escape(state, quote=True)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Connect Mediacom to Home Assistant</title>
  <style>
    :root {{
      color-scheme: light dark;
      --bg: #f4f6f9;
      --card: #ffffff;
      --text: #1b2430;
      --muted: #5a6778;
      --accent: #0b63ce;
      --accent-hover: #084da3;
      --border: #d9e2ec;
      --pill-bg: #eef5ff;
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        --bg: #11161d;
        --card: #1b222c;
        --text: #eef2f6;
        --muted: #9aa7b8;
        --accent: #3b8ef3;
        --accent-hover: #5aa1f7;
        --border: #2c3645;
        --pill-bg: #16283f;
      }}
    }}
    body {{
      margin: 0;
      padding: 24px 16px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    .card {{
      max-width: 620px;
      margin: 0 auto;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 28px;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.08);
    }}
    h1 {{
      margin: 0 0 8px;
      font-size: 1.45rem;
    }}
    .subtitle {{
      margin: 0 0 22px;
      color: var(--muted);
      font-size: 0.95rem;
    }}
    .step {{
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 16px 18px;
      margin-bottom: 14px;
    }}
    .step-title {{
      font-weight: 600;
      margin: 0 0 8px;
      display: flex;
      align-items: center;
      gap: 8px;
    }}
    .badge {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 24px;
      height: 24px;
      border-radius: 999px;
      background: var(--accent);
      color: #fff;
      font-size: 0.85rem;
      font-weight: 700;
      flex-shrink: 0;
    }}
    .step p {{
      margin: 0 0 12px;
      color: var(--muted);
      font-size: 0.92rem;
    }}
    .actions {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      align-items: center;
    }}
    a.btn, button.btn {{
      display: inline-block;
      background: var(--accent);
      color: #fff;
      text-decoration: none;
      border: none;
      border-radius: 8px;
      padding: 10px 16px;
      font-size: 0.95rem;
      font-weight: 600;
      cursor: pointer;
    }}
    a.btn:hover, button.btn:hover {{
      background: var(--accent-hover);
    }}
    a.bookmarklet {{
      background: var(--pill-bg);
      color: var(--accent);
      border: 2px dashed var(--accent);
      cursor: grab;
    }}
    a.bookmarklet:hover {{
      background: var(--accent);
      color: #fff;
    }}
    button.secondary {{
      background: transparent;
      color: var(--text);
      border: 1px solid var(--border);
    }}
    button.secondary:hover {{
      background: var(--pill-bg);
    }}
    .note {{
      margin-top: 16px;
      font-size: 0.85rem;
      color: var(--muted);
    }}
  </style>
</head>
<body>
  <div class="card">
    <h1>Connect Mediacom to Home Assistant</h1>
    <p class="subtitle">
      Sign in on Mediacom's official website (with reCAPTCHA &amp; SMS 2FA), then click one bookmark to hand off your session automatically. Your password is never shared with Home Assistant.
    </p>

    <div class="step">
      <div class="step-title"><span class="badge">1</span> Add the one-click bookmark (one-time setup)</div>
      <p>Drag the button below onto your browser's bookmarks bar (press <strong>Ctrl+Shift+B</strong> / <strong>Cmd+Shift+B</strong> if hidden). Already added it before? Skip to Step 2!</p>
      <div class="actions">
        <a id="bookmarklet" class="btn bookmarklet" href="#">Send Mediacom to HA</a>
        <button id="copy-btn" class="btn secondary" type="button">Copy bookmarklet</button>
      </div>
    </div>

    <div class="step">
      <div class="step-title"><span class="badge">2</span> Sign in on Mediacom</div>
      <p>Open Mediacom in a new tab and finish signing in (including SMS/Voice 2FA) until you reach your Mediacom Dashboard.</p>
      <div class="actions">
        <a class="btn" href="https://support.mediacomcable.com/Log/In" target="_blank" rel="noopener noreferrer">Open Mediacom Sign-In &#8599;</a>
      </div>
    </div>

    <div class="step">
      <div class="step-title"><span class="badge">3</span> Click the bookmark on your Mediacom Dashboard</div>
      <p>While viewing your signed-in Mediacom tab, click <strong>Send Mediacom to HA</strong> in your bookmarks bar. It will immediately transfer your session, stop Mediacom's 2-minute tab keep-alive, and finish Home Assistant setup automatically.</p>
    </div>

    <p class="note">
      Security note: Tokens are passed via the browser URL fragment (<code>#</code>), never sent to external servers, and immediately rotated into an independent Home Assistant session.
    </p>
  </div>

  <script>
    (function () {{
      var state = "{safe_state}";
      var callbackBase = window.location.origin + "{AUTH_CALLBACK_PATH}";
      var code =
        "javascript:(()=>{{ " +
        "if(!location.hostname.endsWith('mediacomcable.com')){{ " +
          "alert('Please click this bookmark while signed in on support.mediacomcable.com');" +
          "return;" +
        "}}" +
        "var r=sessionStorage.getItem('RefreshToken');" +
        "var a=sessionStorage.getItem('Token')||'';" +
        "var ok=sessionStorage.getItem('IsCustomer2FAAuthenticated');" +
        "if(!r){{ " +
          "alert('No active Mediacom session found yet. Please sign in first.');" +
          "return;" +
        "}}" +
        "if(ok==='false'){{ " +
          "alert('Please complete Mediacom 2FA verification first, then click this bookmark again.');" +
          "return;" +
        "}}" +
        "location.href=" + JSON.stringify(callbackBase) +
        "+'#s='+encodeURIComponent(" + JSON.stringify(state) + ")" +
        "+'&r='+encodeURIComponent(r)" +
        "+'&a='+encodeURIComponent(a);" +
        "}})();";

      var link = document.getElementById("bookmarklet");
      link.setAttribute("href", code);
      link.addEventListener("click", function (ev) {{
        ev.preventDefault();
        alert("Drag this button to your browser's bookmarks bar, then click it while on support.mediacomcable.com.");
      }});

      var copyBtn = document.getElementById("copy-btn");
      copyBtn.addEventListener("click", function () {{
        if (navigator.clipboard && navigator.clipboard.writeText) {{
          navigator.clipboard.writeText(code).then(function () {{
            copyBtn.textContent = "Copied!";
            setTimeout(function () {{ copyBtn.textContent = "Copy bookmarklet"; }}, 2500);
          }});
        }}
      }});
    }})();
  </script>
</body>
</html>
"""


def _render_callback_html() -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Mediacom Sign-In Callback</title>
  <style>
    :root {{
      color-scheme: light dark;
      --bg: #f4f6f9;
      --card: #ffffff;
      --text: #1b2430;
      --muted: #5a6778;
      --accent: #0b63ce;
      --ok: #1b7f46;
      --err: #c0392b;
      --border: #d9e2ec;
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        --bg: #11161d;
        --card: #1b222c;
        --text: #eef2f6;
        --muted: #9aa7b8;
        --accent: #3b8ef3;
        --ok: #3ad17c;
        --err: #ff6b6b;
        --border: #2c3645;
      }}
    }}
    body {{
      margin: 0;
      padding: 40px 16px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      text-align: center;
    }}
    .card {{
      max-width: 480px;
      margin: 0 auto;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 28px;
    }}
    h1 {{ margin: 0 0 10px; font-size: 1.3rem; }}
    p {{ margin: 0 0 16px; color: var(--muted); }}
    .ok {{ color: var(--ok); }}
    .err {{ color: var(--err); }}
    button {{
      background: var(--accent);
      color: #fff;
      border: none;
      border-radius: 8px;
      padding: 10px 18px;
      font-size: 0.95rem;
      font-weight: 600;
      cursor: pointer;
    }}
    .hidden {{ display: none; }}
  </style>
</head>
<body>
  <div class="card">
    <h1 id="title">Connecting to Home Assistant...</h1>
    <p id="msg">Transferring your Mediacom session and stopping the browser keep-alive.</p>
    <button id="confirm-btn" class="hidden" type="button">Confirm Connection to Home Assistant</button>
  </div>
  <script>
    (function () {{
      var titleEl = document.getElementById("title");
      var msgEl = document.getElementById("msg");
      var confirmBtn = document.getElementById("confirm-btn");

      var rawHash = window.location.hash ? window.location.hash.slice(1) : "";
      if (window.history && window.history.replaceState) {{
        window.history.replaceState(null, "", window.location.pathname);
      }}

      var params = new URLSearchParams(rawHash);
      var state = params.get("s") || "";
      var refreshToken = params.get("r") || "";
      var accessToken = params.get("a") || "";

      if (!refreshToken) {{
        titleEl.textContent = "No Mediacom Token Found";
        titleEl.className = "err";
        msgEl.textContent = "Please click the bookmarklet while signed in on support.mediacomcable.com.";
        return;
      }}

      function submit(confirmLatest) {{
        confirmBtn.classList.add("hidden");
        titleEl.textContent = "Connecting to Home Assistant...";
        titleEl.className = "";
        msgEl.textContent = "Validating and rotating your Mediacom session...";

        fetch("{AUTH_CALLBACK_PATH}", {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{
            state: state,
            refresh_token: refreshToken,
            access_token: accessToken,
            confirm_latest: Boolean(confirmLatest)
          }})
        }})
          .then(function (resp) {{
            return resp.json().catch(function () {{ return {{}}; }}).then(function (data) {{
              return {{ status: resp.status, data: data }};
            }});
          }})
          .then(function (res) {{
            if (res.status === 200 && res.data.status === "ok") {{
              titleEl.textContent = "Connected to Home Assistant!";
              titleEl.className = "ok";
              msgEl.textContent = "Home Assistant has received your Mediacom session and is finishing setup. You can close this tab now.";
              return;
            }}
            if (res.status === 409 && res.data.status === "confirm_required") {{
              titleEl.textContent = "Confirm Home Assistant Connection";
              msgEl.textContent = "You used a previously saved bookmarklet. Click below to send this Mediacom session to your active Home Assistant setup.";
              confirmBtn.classList.remove("hidden");
              return;
            }}
            titleEl.textContent = "Session Handoff Failed";
            titleEl.className = "err";
            msgEl.textContent = (res.data && res.data.message) || "No active Mediacom setup flow was found. Start Add Integration or Reauthenticate in Home Assistant first.";
          }})
          .catch(function () {{
            titleEl.textContent = "Connection Error";
            titleEl.className = "err";
            msgEl.textContent = "Could not reach Home Assistant. Check that your browser can reach this Home Assistant address.";
          }});
      }}

      confirmBtn.addEventListener("click", function () {{ submit(true); }});
      submit(false);
    }})();
  </script>
</body>
</html>
"""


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
                        "message": "No active Mediacom setup flow found. Start Add Integration or Reauthenticate in Home Assistant first.",
                    },
                    status=410,
                )
            if not confirm_latest:
                return web.json_response(
                    {"status": "confirm_required"},
                    status=409,
                )
            # Reused bookmarklet confirmed by user on HA's own origin: pick latest flow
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
