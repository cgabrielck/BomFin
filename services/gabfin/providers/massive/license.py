"""Massive `/my-license`: the documented source of plan and product entitlement.

The probe is read-only, uses the same per-node HTTPS origin as REST, and turns
only an authoritative answer into a capability snapshot. Transport, rate-limit
and server failures are UNKNOWN, never DENIED. Keys are never echoed.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from math import isfinite
from uuid import UUID, uuid5, NAMESPACE_URL

from gabfin.contracts.market import EntitlementStatus, MarketSession, QuoteEntitlements
from gabfin.providers.massive.rest import MassiveRestClient, MassiveRestError


class MassiveLicenseError(RuntimeError):
    """Sanitized: the probe could not establish an authoritative answer."""

    def __init__(self, reason: str = 'license_unreadable'):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class LicenseObservation:
    checked_at: datetime
    snapshot_id: UUID | None
    rejection: str | None
    products: tuple[str, ...]
    status: str
    expires_at: datetime | None
    traffic_remaining_gib: float | None
    subscription_param_limit: int | None
    max_connections: int | None = None
    rest_requests_per_minute: int | None = None

    def effective_limits(self, *, local_subscriptions: int, local_qpm: int):
        if local_subscriptions < 1 or local_qpm < 1:
            raise ValueError('Positive local limits required')
        return (None if self.subscription_param_limit is None else min(local_subscriptions, self.subscription_param_limit),
                None if self.rest_requests_per_minute is None else min(local_qpm, self.rest_requests_per_minute))

    def product_realtime(self, product: str, now: datetime) -> bool:
        if product not in ('stocks', 'options'):
            raise ValueError('Unsupported Massive product')
        if self.rejection is not None or self.snapshot_id is None or self.checked_at > now:
            return False
        if product not in self.products or self.status != 'active':
            return False
        if self.expires_at is None or not self.expires_at > now:
            return False
        return self.traffic_remaining_gib is None or self.traffic_remaining_gib > 0

    def stocks_realtime(self, now: datetime) -> bool:
        return self.product_realtime('stocks', now)

    def options_realtime(self, now: datetime) -> bool:
        return self.product_realtime('options', now)

    def entitlements(self, now: datetime, *, product: str = 'stocks') -> QuoteEntitlements:
        if not self.product_realtime(product, now):
            return QuoteEntitlements(status=EntitlementStatus.DENIED, checked_at=self.checked_at)
        return QuoteEntitlements(status=EntitlementStatus.REALTIME, checked_at=self.checked_at,
                                 capability_snapshot_id=self.snapshot_id)


def _instant(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def probe_license(client: MassiveRestClient, *, now: datetime) -> LicenseObservation:
    """One read-only `/my-license` observation; raises when unreadable."""
    try:
        payload = client.probe('/my-license')
    except MassiveRestError as error:
        if error.status == 401:
            # Authoritative rejection of this key: a known denial.
            return LicenseObservation(checked_at=now, snapshot_id=None,
                rejection='license_rejected', products=(), status='rejected',
                expires_at=None, traffic_remaining_gib=None, subscription_param_limit=None)
        raise MassiveLicenseError() from None
    except Exception:
        raise MassiveLicenseError() from None

    products = payload.get('products')
    status = payload.get('status')
    if (not isinstance(products, list) or not all(isinstance(p, str) for p in products)
            or not isinstance(status, str)):
        raise MassiveLicenseError('license_shape_invalid')
    remaining = payload.get('traffic_remaining_gib')
    if remaining is not None and (not isinstance(remaining, (int, float))
                                  or isinstance(remaining, bool)
                                  or not isfinite(remaining) or remaining < 0):
        raise MassiveLicenseError('license_shape_invalid')
    limit = payload.get('subscription_param_limit')
    if limit is not None and (not isinstance(limit, int) or isinstance(limit, bool) or limit < 0):
        raise MassiveLicenseError('license_shape_invalid')
    resource_limits = {}
    for name in ('max_connections', 'rest_requests_per_minute'):
        value = payload.get(name)
        if value is not None and (type(value) is not int or value < 0):
            raise MassiveLicenseError('license_shape_invalid')
        resource_limits[name] = value
    # Identity covers only the entitlement facts, not clocks or the key.
    identity = sha256(repr((tuple(sorted(products)), status, payload.get('expires_at'),
                            remaining, limit, payload.get('plan'), tuple(resource_limits.items()))).encode()).hexdigest()
    return LicenseObservation(
        checked_at=now, snapshot_id=uuid5(NAMESPACE_URL, 'massive-license:' + identity),
        rejection=None, products=tuple(products), status=status,
        expires_at=_instant(payload.get('expires_at')),
        traffic_remaining_gib=None if remaining is None else float(remaining),
        subscription_param_limit=limit, **resource_limits)


class LicenseCache:
    """Bounded TTL cache; a failed probe is UNKNOWN and never reuses old success."""

    def __init__(self, client: MassiveRestClient, *, now, ttl: timedelta = timedelta(minutes=5)):
        self._client, self._now, self._ttl = client, now, ttl
        self._value: LicenseObservation | None = None
        self._fetched_at: datetime | None = None
        self._unknown_at: datetime | None = None

    def _observe(self) -> LicenseObservation | None:
        at = self._now()
        if self._value is not None and self._fetched_at is not None and timedelta(0) <= at - self._fetched_at < self._ttl:
            return self._value
        try:
            self._value = probe_license(self._client, now=at)
            self._fetched_at = at
            return self._value
        except MassiveLicenseError:
            self._value = None
            self._fetched_at = None
            return None

    def entitlements(self, *, product: str = 'stocks') -> QuoteEntitlements:
        if product not in ('stocks', 'options'):
            raise ValueError('Unsupported Massive product')
        at = self._now()
        observed = self._observe()
        if observed is None:
            return QuoteEntitlements(status=EntitlementStatus.UNKNOWN, checked_at=None)
        return observed.entitlements(at, product=product)

    def verify(self, quote, now: datetime) -> bool:
        """Capability check for ORB: realtime and the same snapshot still in force."""
        entitlement = quote.entitlements
        observed = self._observe()
        return (observed is not None and entitlement.status == EntitlementStatus.REALTIME
                and entitlement.capability_snapshot_id == observed.snapshot_id
                and observed.stocks_realtime(now))


#: The market sessions Massive publishes quotes in. Massive's feed is a
#: live market data feed: it publishes quotes from the first pre-market
#: print to the last post-market print. The list is the sessions the
#: source *serves*; whether the plan is entitled to them is a separate
#: question, answered by the license.
MASSIVE_SESSIONS = (MarketSession.PRE_MARKET, MarketSession.REGULAR,
                    MarketSession.POST_MARKET)


def to_feed_capabilities(observation: LicenseObservation, *, at: datetime):
    from gabfin.contracts.subscriptions import FeedCapabilities
    classes = tuple(asset for product, asset in (('stocks', 'equity'), ('options', 'option'))
                    if observation.product_realtime(product, at))
    entitled = bool(classes)
    reasons = () if entitled else (
        ('license_rejected',) if observation.rejection else ('product_entitlement_missing',))
    return FeedCapabilities(
        schema_version='1.0', source='massive', asset_classes=classes,
        sessions=MASSIVE_SESSIONS if entitled else (),
        latency_label='realtime' if entitled else 'unknown',
        max_subscriptions=observation.subscription_param_limit, history_limits=(),
        checked_at=observation.checked_at, permission_errors=reasons,
        realtime=entitled, tradable_for_entry=entitled, fee_class='subscription')
