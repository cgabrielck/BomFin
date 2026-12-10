"""Bounded Finnhub GETs and credential-free publisher lookups."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from http.client import HTTPSConnection
import ipaddress
import json
from math import isfinite
import socket
from threading import BoundedSemaphore
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, OpenerDirector, ProxyHandler, Request, build_opener


_MAX_BODY = 2 * 1024 * 1024
_REDIRECTS = {301, 302, 303, 307, 308}
_HEAD_UNSUPPORTED = {403, 405, 501}
_EXTERNAL_BLOCK_STATUSES = {401, 403, 405, 406, 429, 451, 503}
_API_WORKERS = ThreadPoolExecutor(max_workers=8, thread_name_prefix='finnhub-api')
_API_SLOTS = BoundedSemaphore(8)
_PROBE_WORKERS = ThreadPoolExecutor(max_workers=8, thread_name_prefix='finnhub-probe')
_PROBE_SLOTS = BoundedSemaphore(8)
_NAT64_NETWORKS = (
    ipaddress.IPv6Network('64:ff9b::/96'),
    ipaddress.IPv6Network('64:ff9b:1::/48'),
)


class FinnhubUnavailable(RuntimeError):
    """A Finnhub request or response failed."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _bounded(call, timeout, *, workers=_API_WORKERS, slots=_API_SLOTS):
    # The caller stops waiting even if system DNS or a slow peer outlives the
    # socket timeout. Slow operations cannot accumulate in an unbounded queue.
    if not slots.acquire(blocking=False):
        raise TimeoutError
    try:
        future = workers.submit(call)
    except BaseException:
        slots.release()
        raise
    future.add_done_callback(lambda _: slots.release())
    try:
        return future.result(timeout)
    finally:
        future.cancel()


def _timeout(value, maximum):
    value = float(value)
    if not isfinite(value) or value <= 0:
        raise ValueError('invalid_timeout')
    return min(value, maximum)


def _transport(request, timeout):
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.read(_MAX_BODY + 1)
    except HTTPError as exc:
        exc.close()
        raise


class FinnhubClient:
    def __init__(self, api_key: str | None, *, transport=None, timeout=5.0):
        self._api_key = (api_key or '').strip()
        self._transport = transport or _transport
        self._timeout = _timeout(timeout, 5.0)

    @property
    def configured(self):
        return bool(self._api_key)

    def market_news(self):
        return self._fetch('news', {'category': 'general'})

    def company_news(self, symbol: str, start: date, end: date):
        return self._fetch('company-news', {'symbol': symbol, 'from': start, 'to': end})

    def earnings(self, symbol: str, start: date, end: date):
        return self._fetch('calendar/earnings', {'symbol': symbol, 'from': start, 'to': end},
                           collection='earningsCalendar')

    def _fetch(self, path, params, *, collection=None):
        try:
            if not self.configured:
                raise ValueError
            request = Request(f'https://finnhub.io/api/v1/{path}?{urlencode(params)}',
                              headers={'X-Finnhub-Token': self._api_key,
                                       'Accept': 'application/json'})
            body = _bounded(lambda: self._transport(request, self._timeout), self._timeout)
            if len(body) > _MAX_BODY:
                raise ValueError
            data = json.loads(body)
            if collection and isinstance(data, dict):
                data = data.get(collection)
            if not isinstance(data, list):
                raise ValueError
            return data
        except Exception:
            raise FinnhubUnavailable('news_unavailable') from None


def _https_parts(url, *, standard_port_only=False):
    if (not isinstance(url, str) or len(url) > 4096 or '\\' in url
            or any(char.isspace() or ord(char) < 32 for char in url)):
        raise ValueError
    url.encode('utf-8')
    parts = urlsplit(url)
    if (parts.scheme != 'https' or not parts.hostname or '%' in parts.hostname
            or parts.username is not None or parts.password is not None
            or parts.port == 0
            or (standard_port_only and parts.port not in (None, 443))):
        raise ValueError
    return parts


def _resolve(host, port):
    return tuple(row[4][0] for row in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))


def _is_public_address(ip):
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif any(ip in net for net in _NAT64_NETWORKS):
            return False
        else:
            embedded = [ip.sixtofour, *(ip.teredo or ())]
            if any(v4 is not None and not _is_public_address(v4) for v4 in embedded):
                return False
    return bool(ip.is_global and not ip.is_reserved and not ip.is_multicast
                and not (ip.version == 6 and ip.is_site_local))


def _public_ips(addresses):
    result = []
    for address in addresses:
        # Also accept raw getaddrinfo results from an injected resolver.
        ip = ipaddress.ip_address(address[4][0] if isinstance(address, tuple) else address)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not _is_public_address(ip):
            raise ValueError
        result.append(ip)
    if not result:
        raise ValueError
    return result


def _pinned_request(parts, ip, method, timeout):
    port = parts.port or 443
    connection = HTTPSConnection(parts.hostname, port, timeout=timeout)

    def connect(_address, timeout, _source):
        # Pin the TCP destination to the audited address while retaining the
        # article hostname for Host, TLS SNI and certificate verification.
        family = socket.AF_INET if ip.version == 4 else socket.AF_INET6
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            sock.settimeout(timeout)
            sock.connect((str(ip), port))
            return sock
        except BaseException:
            sock.close()
            raise

    connection._create_connection = connect
    try:
        target = urlunsplit(('', '', parts.path or '/', parts.query, ''))
        connection.request(method, target)
        response = connection.getresponse()
        with response:
            return response.status, response.getheader('Location')
    finally:
        connection.close()


def _probe(opener, url, parts, ip, method, timeout):
    if opener is None:
        return _pinned_request(parts, ip, method, timeout)
    # The injected opener is a trusted single-hop transport seam for fixtures.
    try:
        reply = opener.open(Request(url, method=method), timeout=timeout)
    except HTTPError as exc:
        reply = exc
    if isinstance(reply, tuple):
        return reply
    with reply:
        return reply.code, reply.headers.get('Location')


def _publisher_name(host, aliases):
    domain = host.rstrip('.').lower()
    suffix = domain
    while suffix:
        if suffix in aliases:
            return aliases[suffix]
        suffix = suffix.partition('.')[2]
    return domain.removeprefix('www.')


def resolve_publisher(url, *, opener=None, resolver=None, timeout=3.0, aliases=None):
    """Return the final HTTPS publisher or None so callers can keep the source.

    An injected opener must make a single request with no redirects.
    The resolver accepts a hostname and port.
    """
    # A urllib opener can redirect, proxy, or resolve again before returning.
    if isinstance(opener, OpenerDirector):
        return None
    try:
        timeout = _timeout(timeout, 3.0)
        deadline = monotonic() + timeout
        return _bounded(lambda: _follow(url, opener, resolver or _resolve,
                                        deadline, aliases or {}), timeout,
                        workers=_PROBE_WORKERS, slots=_PROBE_SLOTS)
    except Exception:
        return None


def _is_same_host_root_redirect(url, current_host, location):
    target = urlsplit(urljoin(url, location))
    target_host = (target.hostname or '').rstrip('.').lower()
    origin_host = current_host.rstrip('.').lower()
    return (
        target.scheme == 'https'
        and bool(target_host)
        and target_host == origin_host
        and target.path in ('', '/')
        and not target.query
    )


def _follow(url, opener, resolver, deadline, aliases):
    def remaining():
        seconds = deadline - monotonic()
        if seconds <= 0:
            raise TimeoutError
        return seconds

    origin_parts = _https_parts(url, standard_port_only=True)
    origin_host = origin_parts.hostname.rstrip('.').lower()
    for hop in range(4):
        remaining()
        parts = _https_parts(url, standard_port_only=True)
        addresses = _public_ips(resolver(parts.hostname, parts.port or 443))
        ip = min(addresses, key=lambda address: address.version)
        host = parts.hostname.rstrip('.').lower()
        crossed_external = (
            hop > 0
            and host != origin_host
            and host != 'finnhub.io'
            and not host.endswith('.finnhub.io')
        )
        try:
            initial_method = 'GET' if (opener is None and hop == 0 and host == 'finnhub.io') else 'HEAD'
            status, location = _probe(opener, url, parts, ip, initial_method, remaining())
            if crossed_external and status in _EXTERNAL_BLOCK_STATUSES:
                return _publisher_name(parts.hostname, aliases)
            retried_root_redirect = initial_method == 'GET'
            if initial_method == 'HEAD' and status in _HEAD_UNSUPPORTED:
                status, location = _probe(opener, url, parts, ip, 'GET', remaining())
            elif (initial_method == 'HEAD' and status in _REDIRECTS and location
                  and _is_same_host_root_redirect(url, parts.hostname, location)):
                retried_root_redirect = True
                status, location = _probe(opener, url, parts, ip, 'GET', remaining())
        except (TimeoutError, OSError):
            if crossed_external:
                return _publisher_name(parts.hostname, aliases)
            raise
        if 200 <= status < 300:
            return _publisher_name(parts.hostname, aliases)
        if crossed_external and status in _EXTERNAL_BLOCK_STATUSES:
            return _publisher_name(parts.hostname, aliases)
        if (not crossed_external and retried_root_redirect and status in _REDIRECTS
                and location and _is_same_host_root_redirect(url, parts.hostname, location)):
            return None
        if status not in _REDIRECTS or not location or hop == 3:
            return None
        url = urljoin(url, location)
    return None
