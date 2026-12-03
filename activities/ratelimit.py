"""Tiny cache-backed rate limiter (no extra packages)."""
from django.core.cache import cache


def too_many(key, limit, window_seconds):
    """Return True if `key` has exceeded `limit` calls in `window_seconds`."""
    # add() returns False if key already exists; first call in a window returns True.
    if cache.add(key, 1, window_seconds):
        return False
    try:
        count = cache.incr(key)
    except ValueError:  # key expired between add and incr
        cache.set(key, 1, window_seconds)
        return False
    return count > limit
