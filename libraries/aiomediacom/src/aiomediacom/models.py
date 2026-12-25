"""Typed data models and JSON parsers for the Mediacom portal API."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
import re
import time
from typing import Any

from .const import BYTES_PER_GIB, UNLIMITED_QUOTA_GIB_THRESHOLD

_PERCENT_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _parse_iso_date(value: Any) -> date | None:
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    # Handle ISO datetime strings like "2026-12-17T00:00:00" or "2026-12-17T00:00:00Z"
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%b %d, %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _parse_billing_period(period_str: str | None) -> tuple[date | None, date | None]:
    """Parse Mediacom billing period strings like 'Dec 17, 2026 - Jan 16, 2027'."""
    if not period_str or " - " not in period_str:
        return None, None
    start_str, end_str = period_str.split(" - ", 1)
    return _parse_iso_date(start_str), _parse_iso_date(end_str)


def _bytes_to_gb(octets: int) -> float:
    return round(octets / BYTES_PER_GIB, 2)


@dataclass(frozen=True, slots=True)
class TokenData:
    """OAuth 2.0 opaque bearer + rotating refresh token pair."""

    access_token: str
    refresh_token: str
    expires_in: int = 1799
    expires_at: float = field(default_factory=lambda: time.time() + 1799)
    token_type: str = "bearer"

    def is_expiring_soon(
        self,
        leeway_seconds: int = 300,
        now: float | None = None,
    ) -> bool:
        """Return True if the access token expires within leeway_seconds."""
        current = time.time() if now is None else now
        return current >= (self.expires_at - leeway_seconds)

    @classmethod
    def from_api(cls, data: dict[str, Any], now: float | None = None) -> TokenData:
        """Build TokenData from POST /auth/token response."""
        current = time.time() if now is None else now
        expires_in = _safe_int(data.get("expires_in"), 1799)
        return cls(
            access_token=str(data["access_token"]),
            refresh_token=str(data.get("refresh_token", "")),
            expires_in=expires_in,
            expires_at=current + expires_in,
            token_type=str(data.get("token_type", "bearer")),
        )


@dataclass(frozen=True, slots=True)
class AuthInfo:
    """Result of POST /CustomerAuth/GetAuthInfo."""

    account_numbers: tuple[str, ...]
    is_customer_authentication: bool
    is_cpni_enabled: bool
    login_type: str | None
    is_login_account_association_valid: bool

    @property
    def primary_account_number(self) -> str | None:
        return self.account_numbers[0] if self.account_numbers else None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> AuthInfo:
        raw_accounts = data.get("AccountNumbers") or []
        return cls(
            account_numbers=tuple(str(acc) for acc in raw_accounts if acc),
            is_customer_authentication=bool(data.get("IsCustomerAuthentication", False)),
            is_cpni_enabled=bool(data.get("IsCpniEnabled", False)),
            login_type=data.get("LoginType"),
            is_login_account_association_valid=bool(
                data.get("IsLoginAccountAssociationValid", False)
            ),
        )


@dataclass(frozen=True, slots=True)
class ContactPreference:
    """A 2FA delivery target (masked phone number) from Mediacom."""

    preference_id: int
    masked_value: str
    can_contact_by_sms: bool
    can_contact_by_voice: bool
    is_stop_sms: bool
    is_stop_voice: bool

    @property
    def sms_available(self) -> bool:
        return self.can_contact_by_sms and not self.is_stop_sms

    @property
    def voice_available(self) -> bool:
        return self.can_contact_by_voice and not self.is_stop_voice

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> ContactPreference:
        return cls(
            preference_id=_safe_int(data.get("Id")),
            masked_value=str(data.get("PreferenceValue") or ""),
            can_contact_by_sms=bool(data.get("CanContactBySms", False)),
            can_contact_by_voice=bool(data.get("CanContactByPhoneVoice", False)),
            is_stop_sms=bool(data.get("isStopSMS", False)),
            is_stop_voice=bool(data.get("isStopVoice", False)),
        )


@dataclass(frozen=True, slots=True)
class TwoFactorInfo:
    """Result of POST /MediacomIdManagement/GetAccountContactPreferences."""

    is_obligatory: bool
    contact_preferences: tuple[ContactPreference, ...]

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> TwoFactorInfo:
        payload = data.get("Payload") or {}
        raw_prefs = payload.get("ContactPreferences") or []
        return cls(
            is_obligatory=bool(payload.get("IsTwoFaLoginConfirmationObligatory", False)),
            contact_preferences=tuple(
                ContactPreference.from_api(item) for item in raw_prefs
            ),
        )


@dataclass(frozen=True, slots=True)
class LoginResult:
    """Outcome of initial username/password authentication."""

    tokens: TokenData
    auth_info: AuthInfo
    two_fa_required: bool
    contact_preferences: tuple[ContactPreference, ...] = ()


@dataclass(frozen=True, slots=True)
class AccountData:
    """Parsed result of GET /Customer/GetAccount."""

    account_number: str
    is_connected: bool
    non_pay: bool
    has_pending_disconnect: bool
    classification: str | None
    delinquency_amount: float
    delinquency_days: int
    delinquency_status: str | None
    zip_code: str
    city: str | None
    state: str | None
    has_internet: bool
    has_video: bool
    has_phone: bool
    has_mobile: bool
    is_eero_subscriber: bool
    last_connect_date: str | None
    original_connect_date: str | None
    node_10g_name: str | None
    node_10g_status: str | None
    node_10g_planned_date: str | None
    headend: str | None
    master_headend: str | None

    @property
    def is_past_due(self) -> bool:
        """Return True if the account is flagged non-pay or delinquent."""
        return self.non_pay or (
            self.delinquency_days > 0 and self.delinquency_amount > 0
        )

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> AccountData:
        account = data.get("Account") or {}
        address = account.get("Address") or {}
        services = data.get("CustomerServices") or {}
        location = data.get("Location") or {}
        spa = data.get("SpaServiceability") or {}
        eero = account.get("EeroData") or {}
        node_10g = location.get("Node10GServiceDetails") or {}

        raw_zip = str(address.get("Zip") or location.get("Zip") or "")
        zip5 = raw_zip.split("-", 1)[0].strip()

        return cls(
            account_number=str(account.get("Number") or ""),
            is_connected=bool(account.get("IsConnected", False)),
            non_pay=bool(account.get("NonPay", False)),
            has_pending_disconnect=bool(account.get("HasPendingDisconnect", False)),
            classification=account.get("Classification"),
            delinquency_amount=_safe_float(account.get("DelinquencyAmount")) or 0.0,
            delinquency_days=_safe_int(account.get("DelinquencyDays"), 0),
            delinquency_status=account.get("DelinquencyStatus"),
            zip_code=zip5,
            city=address.get("City") or location.get("City"),
            state=address.get("State") or location.get("State"),
            has_internet=bool(services.get("Internet", False)),
            has_video=bool(services.get("Video", False)),
            has_phone=bool(services.get("Phone", False)),
            has_mobile=bool(services.get("Mobile", False)),
            is_eero_subscriber=bool(eero.get("CustomerIsEeroSubscriber", False)),
            last_connect_date=account.get("LastConnectDate"),
            original_connect_date=account.get("OriginalConnectDate"),
            node_10g_name=node_10g.get("NodeName"),
            node_10g_status=node_10g.get("Status"),
            node_10g_planned_date=node_10g.get("PlannedDate"),
            headend=spa.get("Headend") or location.get("HeadendCode"),
            master_headend=spa.get("MasterHeadend"),
        )


@dataclass(frozen=True, slots=True)
class PeriodUsage:
    """A single monthly billing cycle entry from GET /InternetUsage/{zip5}."""

    as_of_date: str | None
    billing_period: str | None
    cycle_start: date | None
    cycle_end: date | None
    period: str | None
    package_name: str | None
    download_speed: str | None
    upload_speed: str | None
    download_bytes: int
    upload_bytes: int
    total_bytes: int
    quota_bytes: int
    remaining_bytes: int
    upload_speed_quota_bytes: int | None
    percentage_used: float | None
    policy_enabled: bool
    policy_name: str | None
    policy_alert_message: str | None

    @property
    def download_gb(self) -> float:
        return _bytes_to_gb(self.download_bytes)

    @property
    def upload_gb(self) -> float:
        return _bytes_to_gb(self.upload_bytes)

    @property
    def total_gb(self) -> float:
        return _bytes_to_gb(self.total_bytes)

    @property
    def quota_gb(self) -> float:
        return _bytes_to_gb(self.quota_bytes)

    @property
    def remaining_gb(self) -> float:
        return _bytes_to_gb(self.remaining_bytes)

    @property
    def upload_speed_quota_gb(self) -> float | None:
        if self.upload_speed_quota_bytes is None:
            return None
        return _bytes_to_gb(self.upload_speed_quota_bytes)

    @property
    def is_unlimited(self) -> bool:
        if self.package_name and "unlimited" in self.package_name.lower():
            return True
        return self.quota_gb >= UNLIMITED_QUOTA_GIB_THRESHOLD

    @property
    def upload_quota_percentage(self) -> float | None:
        if not self.upload_speed_quota_bytes:
            return None
        return round((self.upload_bytes / self.upload_speed_quota_bytes) * 100.0, 1)

    def cycle_days_remaining(self, today: date | None = None) -> int | None:
        """Compute days remaining until the billing cycle end date."""
        if self.cycle_end is None:
            return None
        ref = date.today() if today is None else today
        return max((self.cycle_end - ref).days, 0)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> PeriodUsage:
        billing_period = data.get("BillingPeriod")
        cycle_start, cycle_end = _parse_billing_period(billing_period)
        policy = data.get("Policy") or {}

        download_bytes = _safe_int(data.get("TotalDnOctets"), 0)
        upload_bytes = _safe_int(data.get("TotalUpOctets"), 0)
        total_bytes = _safe_int(data.get("TotalOctets"), 0)
        quota_bytes = _safe_int(data.get("Quota"), 0)
        remaining_bytes = _safe_int(data.get("Remaining"), 0)

        raw_upload_quota = data.get("UploadSpeedQuota")
        upload_speed_quota_bytes = (
            _safe_int(raw_upload_quota) if raw_upload_quota is not None else None
        )

        pct: float | None = None
        raw_pct = data.get("PercentageUsed")
        if isinstance(raw_pct, (int, float)):
            pct = float(raw_pct)
        elif isinstance(raw_pct, str):
            match = _PERCENT_RE.search(raw_pct)
            if match:
                pct = float(match.group(0))
        if pct is None and quota_bytes > 0:
            pct = round((total_bytes / quota_bytes) * 100.0, 1)

        return cls(
            as_of_date=data.get("AsOfDate"),
            billing_period=billing_period,
            cycle_start=cycle_start,
            cycle_end=cycle_end,
            period=data.get("Period"),
            package_name=data.get("PackageName"),
            download_speed=data.get("DownloadSpeed"),
            upload_speed=data.get("UploadSpeed"),
            download_bytes=download_bytes,
            upload_bytes=upload_bytes,
            total_bytes=total_bytes,
            quota_bytes=quota_bytes,
            remaining_bytes=remaining_bytes,
            upload_speed_quota_bytes=upload_speed_quota_bytes,
            percentage_used=pct,
            policy_enabled=bool(policy.get("Enabled", False)),
            policy_name=policy.get("PolicyName"),
            policy_alert_message=policy.get("AlertMessage"),
        )


@dataclass(frozen=True, slots=True)
class InternetUsageData:
    """Parsed result of GET /InternetUsage/{zip5}."""

    periods: tuple[PeriodUsage, ...]

    @property
    def current(self) -> PeriodUsage | None:
        """Return the latest (current) billing cycle usage."""
        return self.periods[-1] if self.periods else None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> InternetUsageData:
        raw_periods = data.get("PeriodUsages") or []
        return cls(periods=tuple(PeriodUsage.from_api(item) for item in raw_periods))


@dataclass(frozen=True, slots=True)
class OutageAndAlertsData:
    """Parsed result of POST /Customer/GetOutageAndAlerts."""

    alerts: tuple[dict[str, Any], ...]
    outages: tuple[dict[str, Any], ...]
    storm_damages: tuple[dict[str, Any], ...]
    is_storm_damage: bool
    storm_name: str | None
    storm_affected_customers: int
    outage_affected_customers: int
    affected_customers_threshold: int
    possible_outages: bool
    is_internet_affected: bool
    is_video_affected: bool
    is_phone_affected: bool
    storm_etr: str | None
    etr: str | None

    @property
    def has_service_outage(self) -> bool:
        """Return True if any outage or affected service is reported."""
        return (
            bool(self.outages)
            or self.possible_outages
            or self.is_internet_affected
            or self.is_video_affected
            or self.is_phone_affected
        )

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> OutageAndAlertsData:
        threshold = data.get("AffectedCustomersThreshold")
        if threshold is None:
            # Mediacom's API spells this field without the second 'h'
            threshold = data.get("AffectedCustomersTreshold")

        return cls(
            alerts=tuple(data.get("Alerts") or ()),
            outages=tuple(data.get("Outages") or ()),
            storm_damages=tuple(data.get("StormDamages") or ()),
            is_storm_damage=bool(data.get("IsStormDamage", False)),
            storm_name=data.get("StormName"),
            storm_affected_customers=_safe_int(data.get("StormAffectedCustomers"), 0),
            outage_affected_customers=_safe_int(data.get("OutageAffectedCustomers"), 0),
            affected_customers_threshold=_safe_int(threshold, 0),
            possible_outages=bool(data.get("PossibleOutages", False)),
            is_internet_affected=bool(data.get("IsInternetAffected", False)),
            is_video_affected=bool(data.get("IsVideoAffected", False)),
            is_phone_affected=bool(data.get("IsPhoneAffected", False)),
            storm_etr=data.get("StormETR"),
            etr=data.get("ETR"),
        )


@dataclass(frozen=True, slots=True)
class Announcement:
    """A single portal announcement from GET /Customer/Announcements."""

    announcement_type: str | None
    text: str
    link: str | None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Announcement:
        return cls(
            announcement_type=data.get("Type"),
            text=str(data.get("Text") or ""),
            link=data.get("Link"),
        )


@dataclass(frozen=True, slots=True)
class SystemStatusData:
    """Combined announcements and unavailable features status."""

    announcements: tuple[Announcement, ...]
    unavailable_features: tuple[str, ...]

    def is_feature_unavailable(self, feature: str) -> bool:
        target = feature.lower()
        return any(item.lower() == target for item in self.unavailable_features)

    @property
    def has_active_notice(self) -> bool:
        return bool(self.announcements) or bool(self.unavailable_features)


@dataclass(frozen=True, slots=True)
class BillingData:
    """Aggregated billing, statement, payment, autopay, and paperless data.

    Individual fields may be None when Mediacom reports a feature outage
    (Settings/UnavailableFeatures or HTTP 503 FeatureUnavailable).
    """

    billing_available: bool = False
    payments_available: bool = False
    paperless_available: bool = False
    projected_amount: float | None = None
    projected_delinquency_amount: float | None = None
    due_amount: float | None = None
    due_date: date | None = None
    due_days_left: int | None = None
    statement_start_date: date | None = None
    statement_end_date: date | None = None
    autopay_date: date | None = None
    statement_items_count: int | None = None
    autopay_enabled: bool | None = None
    autopay_suspended: bool | None = None
    paperless_enabled: bool | None = None
    last_payment_amount: float | None = None
    last_payment_date: date | None = None
    last_payment_type: str | None = None


@dataclass(frozen=True, slots=True)
class MediacomSnapshot:
    """Complete data snapshot returned on each coordinator poll."""

    account: AccountData
    internet_usage: InternetUsageData | None
    outages: OutageAndAlertsData
    system_status: SystemStatusData
    billing: BillingData
