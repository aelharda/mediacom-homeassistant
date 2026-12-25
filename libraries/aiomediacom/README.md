# aiomediacom

Async Python client library for the Mediacom Cable account portal (`support.mediacomcable.com`).

## Features

- Async `aiohttp`-based client ready for Home Assistant Core integrations.
- OAuth 2.0 password grant + interactive SMS/Voice 2FA verification flow.
- Thread/task-safe rotating refresh token management (`asyncio.Lock`) with token update callbacks.
- Typed dataclasses for Account, Internet Usage, Outages/Alerts, System Status, and Billing/Payments.
- Graceful degradation when Mediacom reports `Settings/UnavailableFeatures` or `HTTP 503 FeatureUnavailable`.

## Installation (Local Editable)

```bash
pip install -e libraries/aiomediacom
```
