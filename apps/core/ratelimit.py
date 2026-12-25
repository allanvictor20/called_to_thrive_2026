"""Small fixed-window rate limiter backed by the Django cache.

Used for login, registration, recovery, verification and invite endpoints (SDD: rate-limited).
Production should use a shared cache (database or Redis) so limits apply across
worker processes.
"""
import hashlib
import ipaddress
import time

from django.conf import settings
from django.core.cache import cache

from .errors import Throttled


def client_ip(request) -> str:
    """The visitor's own address.

    Behind a proxy REMOTE_ADDR is the proxy, the same for everyone, so CLIENT_IP_HEADER names the header
    the host's edge fills in. X-Forwarded-For is not used: visitors can put any value in it."""
    raw = request.META.get("REMOTE_ADDR", "")
    header = getattr(settings, "CLIENT_IP_HEADER", "")
    if header:
        raw = request.headers.get(header) or raw
    try:
        address = ipaddress.ip_address(raw.strip())
    except ValueError:
        return "unknown"
    if address.version == 6:
        # One household or phone holds a whole /64 block, so count the block as one visitor.
        return str(ipaddress.ip_network((address, 64), strict=False).network_address)
    return str(address)


def _key(bucket: str, identity: str) -> tuple[str, int, int]:
    limit, window = settings.RATE_LIMITS[bucket]
    slot = int(time.time() // window)
    digest = hashlib.sha256(f"{bucket}:{identity}".encode()).hexdigest()[:32]
    return f"rl:{bucket}:{digest}:{slot}", limit, window


def check_rate(bucket: str, identity: str) -> None:
    key, limit, window = _key(bucket, identity)
    added = cache.add(key, 1, timeout=window + 5)
    count = 1 if added else cache.incr(key)
    if count > limit:
        raise Throttled("Too many attempts. Please wait a few minutes and try again.")


def refund_rate(bucket: str, identity: str) -> None:
    """Take back one counted attempt, so that successful sign-ins do not use up the limit."""
    key, _limit, _window = _key(bucket, identity)
    try:
        cache.decr(key)
    except ValueError:  # the window ended in between
        pass
