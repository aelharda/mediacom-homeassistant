<p align="center">
  <img src="custom_components/mediacom/brand/icon.png" alt="Mediacom Internet" width="128" />
</p>

# Mediacom Internet for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/v/release/aelharda/mediacom-homeassistant)](https://github.com/aelharda/mediacom-homeassistant/releases)
[![Tests](https://github.com/aelharda/mediacom-homeassistant/actions/workflows/tests.yml/badge.svg)](https://github.com/aelharda/mediacom-homeassistant/actions/workflows/tests.yml)
[![Validate with hassfest](https://github.com/aelharda/mediacom-homeassistant/actions/workflows/hassfest.yml/badge.svg)](https://github.com/aelharda/mediacom-homeassistant/actions/workflows/hassfest.yml)
[![Validate HACS](https://github.com/aelharda/mediacom-homeassistant/actions/workflows/validate.yml/badge.svg)](https://github.com/aelharda/mediacom-homeassistant/actions/workflows/validate.yml)

A Home Assistant integration (HACS / Marketplace custom component + standalone `aiomediacom` async Python library) for monitoring your **Mediacom Cable** internet account—including data usage, plan speeds, billing cycle countdown, outages & storm alerts, account status, and billing/AutoPay details.

---

## Installation (HACS / Marketplace)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=aelharda&repository=mediacom-homeassistant&category=integration)

Or install manually in HACS / Marketplace:

1. Open **HACS** → **⋮** (top right) → **Custom repositories**.
2. Enter `https://github.com/aelharda/mediacom-homeassistant` and select **Integration**.
3. Search for **Mediacom Internet**, click **Download**, and **restart Home Assistant**.
4. Go to **Settings → Devices & Services → Add Integration → Mediacom**.

---

## How Sign-In Works (3 Quick Steps)

Mediacom's portal requires Google reCAPTCHA and SMS/Voice 2FA, so this integration uses a secure, password-free browser handoff:

1. **Drag the bookmark button once:** Clicking **Add Integration → Mediacom** opens a guided sign-in page. Drag **Connect Mediacom** onto your browser's bookmarks bar (`Ctrl+Shift+B` on Windows / `Cmd+Shift+B` on Mac to toggle it).
2. **Sign in on Mediacom:** Click **Open Mediacom Sign-In** and sign in normally on `support.mediacomcable.com` (including your SMS/Voice 2FA code) until your Mediacom dashboard loads.
3. **Click the bookmark:** While on your Mediacom dashboard tab, click **Connect Mediacom** in your bookmarks bar. Home Assistant automatically receives the session via URL fragment (`#`), stops Mediacom's browser tab keep-alive, rotates the token into its own independent session, and finishes setup.

### Setup Walkthrough

![Mediacom Home Assistant Setup Demo](docs/demo.gif)

### Security & Session Persistence
- **Zero password storage:** Your Mediacom password is never sent to or stored in Home Assistant.
- **Automatic 15-minute token rotation:** Mediacom sessions expire after 30 minutes (`expires_in: 1799`). The coordinator polls and rotates tokens every 15 minutes (sending Mediacom's required double-submit auth cookies) and persists the new token automatically across Home Assistant restarts.
- **1-Click Reauth:** If Home Assistant is offline for more than 30 minutes, Home Assistant prompts you to reconnect—just sign in on Mediacom and click the same **Connect Mediacom** bookmark you already saved.

---

## Entities Provided

### Sensors (15)

| Sensor | Description |
|---|---|
| **Internet download usage** | Current billing cycle download usage (`GB`) |
| **Internet upload usage** | Current billing cycle upload usage (`GB`) |
| **Internet total usage** | Total cycle usage (`GB`) with monthly history attribute |
| **Internet data remaining** | Remaining cycle allowance (`GB`) |
| **Internet data quota** | Monthly plan cap (`GB`, diagnostic; handles Unlimited `99000 GB` plans) |
| **Internet usage percentage** | Percent of monthly data quota used (`%`) |
| **Internet upload quota percentage** | Percent of Mediacom's upload speed policy quota used (`%`) |
| **Billing cycle days remaining** | Days left in the current usage cycle (`d`) |
| **Internet plan** | Active plan tier & download/upload speeds (diagnostic) |
| **Outage affected customers** | Count of customers affected by an active outage (with ETR attributes) |
| **Delinquency amount** | Past-due balance on account (`USD`, diagnostic) |
| **Current balance** | Projected account balance (`USD`)* |
| **Statement balance due** | Latest statement balance due (`USD`)* |
| **Bill due date** | Next payment due date (with `due_days_left` & `autopay_date`)* |
| **Last payment amount** | Most recent payment amount & date (`USD`)* |

### Binary Sensors (9)

| Binary Sensor | Description |
|---|---|
| **Service outage** | Active or possible outage affecting Internet, Video, or Phone |
| **Internet affected** | Active outage specifically affecting Internet service |
| **Storm damage** | Active storm damage event (with storm name & ETR attributes) |
| **Account connected** | Account service connectivity status |
| **Past due** | Account past-due / non-pay alert |
| **System announcement** | Active Mediacom portal announcements / unavailable features (diagnostic) |
| **10G upgrade planned** | Node 10G / Multi-GIG upgrade status & planned date (diagnostic) |
| **AutoPay enabled** | Whether AutoPay is active on the account* |
| **Paperless billing** | Whether Paperless Billing is enabled* |

*\*Billing & Payment entities degrade gracefully to `unavailable` whenever Mediacom reports a billing/payment maintenance window (`Settings/UnavailableFeatures` or `HTTP 503 FeatureUnavailable`) without affecting Internet Usage or Outage sensors.*

### Diagnostics
Download redacted diagnostics from **Settings → Devices & Services → Mediacom → ⋮ → Download diagnostics**. All tokens, account numbers, addresses, and location identifiers are automatically redacted.

---

## Project Structure

- [`libraries/aiomediacom/`](libraries/aiomediacom/) — Standalone PyPI-ready async Python client library (`aiohttp`) following Home Assistant Core architecture guidelines.
- [`custom_components/mediacom/`](custom_components/mediacom/) — Home Assistant integration (HACS/Marketplace installable out of the box, with a test-verified copy of `aiomediacom` under `_vendor/` until published to PyPI).
- [`tests/`](tests/) — Automated `pytest` suite covering `aiomediacom`, the website sign-in views & callback security, config/reauth flows, coordinator token rotation, graceful `503` degradation, entities, and diagnostics PII redaction.

## Running Tests Locally

```bash
python -m venv .venv
.venv/Scripts/activate   # or: source .venv/bin/activate
pip install -e "libraries/aiomediacom[dev]" voluptuous
pytest -v
```
