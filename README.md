# Mediacom Internet for Home Assistant

A Home Assistant integration (HACS / Marketplace custom component + standalone HA Core–ready `aiomediacom` async Python library) for monitoring your Mediacom Cable internet account.

## Features

- **User-Friendly Browser Sign-In & SMS/Voice 2FA**:
  - **One-click Website Sign-In (Recommended)** — Home Assistant opens a guided sign-in helper with a reusable **"Send Mediacom to HA"** bookmarklet. Sign in on Mediacom's real website (completing reCAPTCHA & SMS 2FA normally), click the bookmark once, and Home Assistant automatically captures the session via a `#fragment` callback, stops Mediacom's 2-minute tab keep-alive, and finishes setup with zero DevTools or copy-paste.
  - **Zero password storage** — only OAuth access & rotating refresh tokens are stored in Home Assistant's config entry.
  - **15-minute rotating token refresh** — Mediacom tokens expire in 30 minutes (`expires_in: 1799`); the coordinator proactively refreshes every 15 minutes (with double-submit auth cookies) and persists the rotated `refresh_token` automatically.
  - **Automatic Reauth Flow** — if Home Assistant is offline longer than 30 minutes, Home Assistant prompts you to sign in again; your existing bookmarklet works in 1 click without losing entities or history.
  - **Direct Mediacom ID + 2FA & Manual Token Fallback** — also supports direct credential login and manual token paste.
- **Internet Usage & Plan Sensors**:
  - Download, Upload, and Total Usage (GB), Data Remaining, Data Quota (handles Unlimited `99000 GB` plans), Usage %, Upload Speed Policy Quota %, Billing Cycle Days Remaining, and Internet Plan / Speeds.
- **Outages, Alerts & Account Status**:
  - Service Outage, Internet Affected, Storm Damage, Outage Affected Customers (with ETR attributes), Account Connected, Past Due, System Announcements / Feature Outages, and 10G / Multi-GIG Node Upgrade status.
- **Billing & Payments (Graceful Degradation)**:
  - Current Balance, Statement Balance Due, Bill Due Date, Last Payment Amount, AutoPay Enabled, and Paperless Billing.
  - Respects Mediacom's `Settings/UnavailableFeatures` and `HTTP 503 FeatureUnavailable` responses so third-party billing outages never break your internet usage or outage sensors.
- **Diagnostics**:
  - Built-in Home Assistant diagnostics download with automatic PII & token redaction.

## Project Structure

- [`libraries/aiomediacom/`](libraries/aiomediacom/) — Standalone PyPI-ready async Python library (`aiohttp`) following Home Assistant Core's separation-of-concerns guidelines.
- [`custom_components/mediacom/`](custom_components/mediacom/) — Home Assistant integration (HACS/Marketplace installable out of the box; bundles a verified copy of `aiomediacom` under `_vendor/` as a fallback when `aiomediacom` is not yet installed from PyPI).
- [`tests/`](tests/) — Automated unit tests covering `aiomediacom`, config flow (including 2FA, reCAPTCHA fallback, and reauth), coordinator token rotation, graceful 503 degradation, entities, and diagnostics redaction.

## Installation (HACS / Marketplace)

1. Push this repository to GitHub (or copy `custom_components/mediacom` directly into your Home Assistant `/config/custom_components/mediacom` folder).
2. Add the repository as a Custom Repository (Integration) in HACS / Marketplace, install **Mediacom Internet**, and restart Home Assistant.
3. Go to **Settings → Devices & Services → Add Integration → Mediacom**.

## Promoting to Home Assistant Core

This project follows [Home Assistant Core's Create an Integration guidelines](https://contributors.home-assistant.io/core/integrations/create/):

1. Publish `libraries/aiomediacom` to PyPI (`python -m build && twine upload dist/*`).
2. Update `custom_components/mediacom/manifest.json` to add `"requirements": ["aiomediacom==0.1.0"]` and add your GitHub handle to `"codeowners"`.
3. Remove `custom_components/mediacom/_vendor/` and copy `custom_components/mediacom` into `homeassistant/components/mediacom` in your Home Assistant Core fork.

## Running Tests Locally

```bash
python -m venv .venv
.venv/Scripts/activate
pip install -e libraries/aiomediacom[dev]
pytest
```
