"""Bounded Massive REST requests and proxy-pinned pagination."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import json
import threading
import time
from urllib.parse import parse_qsl, urlencode, urlsplit
import urllib.error
import urllib.request

from gabfin.providers.massive.config import MassiveConfig
from gabfin.providers.massive.limits import ProductLimiter, classify_products
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from math import isfinite


@dataclass(frozen=True)
class Request:
    url: str = field(repr=False)
    headers: dict[str, str] = field(repr=False)


@dataclass(frozen=True)
class Response:
    status: int
    payload: dict = field(repr=False)
    headers: dict[str, str] = field(default_factory=dict, repr=False)


class MassiveRestError(RuntimeError):
    """Stable failure codes with no provider payload or endpoint."""

    def __init__(self, reason: str, *, status: int = 0):
        super().__init__(reason)
        self.reason = reason
        self.status = status


def decode_response(handle, encoding: str, *, max_bytes=8 * 1024 * 1024):
    """Limit both compressed input and expanded JSON before parsing."""
    import gzip
    import io
    try:
        raw = handle.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise ValueError('Response limit')
        if encoding.lower() == 'gzip':
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
                raw = stream.read(max_bytes + 1)
        elif encoding.lower() not in ('', 'identity'):
            raise ValueError('Unsupported encoding')
        if len(raw) > max_bytes:
            raise ValueError('Expansion limit')
        return json.loads(raw)
    except Exception:
        raise MassiveRestError('invalid_response') from None


def _transport(request: Request) -> Response:
    req = urllib.request.Request(request.url, headers=request.headers)
    # Never follow a redirect with the customer's credential header.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(req, timeout=15) as handle:
            return Response(handle.status, decode_response(handle,
                handle.headers.get('Content-Encoding', '')), dict(handle.headers))
    except urllib.error.HTTPError as error:
        return Response(error.code, {}, dict(error.headers))


class MassiveRestClient:
    """One shared per-key limiter; callers must reuse this client across planes."""

    def __init__(self, config: MassiveConfig, *, transport=None, clock=time.monotonic,
                 sleeper=time.sleep):
        self._config = config
        self._transport = transport or _transport
        self._clock = clock
        self._sleeper = sleeper
        self._products = ProductLimiter()
        self._window = deque()
        self._lock = threading.Lock()
        self._requests = 0
        self._limited = 0
        self._qpm = config.rest_qpm

    def apply_observed_limits(self, *, qpm):
        if type(qpm) is not int or qpm < 0:
            raise ValueError('Observed QPM must be nonnegative')
        with self._lock:
            self._qpm = min(self._config.rest_qpm, qpm)

    @property
    def stats(self) -> dict[str, int]:
        with self._lock:
            return {'requests': self._requests, 'rate_limited': self._limited}

    def _reserve(self):
        with self._lock:
            now = self._clock()
            while self._window and self._window[0] <= now - 60:
                self._window.popleft()
            if len(self._window) >= self._qpm:
                self._limited += 1
                raise MassiveRestError('rate_limited', status=429)
            self._window.append(now)
            self._requests += 1

    @staticmethod
    def _retry_delay(response: Response, attempt: int) -> float:
        value = next((v for k, v in response.headers.items() if k.lower() == 'retry-after'), None)
        delay = float(attempt + 1)
        if value is not None:
            try:
                delay = float(value)
            except (ValueError, TypeError):
                try:
                    instant = parsedate_to_datetime(value)
                    if instant.tzinfo is None:
                        raise ValueError('Missing timezone')
                    delay = max(0.0, (instant - datetime.now(timezone.utc)).total_seconds())
                except (ValueError, TypeError, OverflowError):
                    delay = float(attempt + 1)
        if not isfinite(delay) or delay < 0 or delay > 30:
            raise MassiveRestError('retry_after_exceeds_budget', status=503)
        return delay

    def get(self, path: str, *, products=None, max_attempts: int | None = None) -> dict:
        if max_attempts is None:
            attempts = 3
        else:
            if type(max_attempts) is not int or max_attempts < 1:
                raise ValueError('Positive integer max_attempts required')
            attempts = min(3, max_attempts)
        parts = urlsplit(path)
        if (parts.scheme or parts.netloc or not path.startswith('/') or path.startswith('//')
                or parts.fragment or '\\' in path
                or any(ord(char) < 32 for char in path)):
            raise MassiveRestError('invalid_path')
        pairs = [(name, value) for name, value in parse_qsl(parts.query, keep_blank_values=True)
                 if name.lower() not in ('apikey', 'api_key', 'key', 'token', 'access_token')]
        query = urlencode(pairs)
        safe_path = parts.path + ('?' + query if query else '')
        required = classify_products(safe_path)
        if products is not None:
            required = tuple(sorted(set(required) | set(products)))
        request = Request(self._config.base_url + safe_path,
                          {'X-Proxy-Key': self._config.api_key.get_secret_value(),
                           'Accept': 'application/json'})
        for attempt in range(attempts):
            with self._products.acquire(required):
                self._reserve()
                try:
                    response = self._transport(request)
                except Exception:
                    raise MassiveRestError('transport_failed') from None
            if response.status != 503 or attempt == attempts - 1:
                break
            self._sleeper(self._retry_delay(response, attempt))
        if response.status != 200:
            raise MassiveRestError('http_error', status=response.status)
        if not isinstance(response.payload, dict):
            raise MassiveRestError('invalid_response')
        if response.payload.get('status') in ('ERROR', 'NOT_AUTHORIZED'):
            raise MassiveRestError('provider_error')
        return response.payload

    def probe(self, path: str) -> dict:
        """Read-only account query on the configured node, e.g. /my-license.

        Same limiter, key header and redirect refusal as get(); the path may
        not name another origin or carry a caller-supplied credential.
        """
        if path.partition('?')[0] != '/my-license' or '#' in path:
            raise MassiveRestError('invalid_path')
        return self.get(path)

    def results(self, path: str, *, max_pages: int = 1000):
        seen = set()
        for _ in range(max_pages):
            if path in seen:
                raise MassiveRestError('pagination_cycle')
            seen.add(path)
            payload = self.get(path)
            rows = payload.get('results', [])
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise MassiveRestError('invalid_results')
            yield from rows
            next_url = payload.get('next_url')
            if not next_url:
                return
            if not isinstance(next_url, str):
                raise MassiveRestError('invalid_pagination')
            parts = urlsplit(next_url)
            path = parts.path + ('?' + parts.query if parts.query else '')
        raise MassiveRestError('pagination_limit')
