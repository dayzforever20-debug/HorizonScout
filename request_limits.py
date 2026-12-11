"""Atomic process-local request budgets. Not a distributed rate limiter."""
import threading
import time

lock = threading.Lock()
limits = {}
_expiry = {}
_MAX_BUCKETS = 20000
_next_sweep = 0.0

def allow_all(*checks):
    """Reserve every budget or none, with a bounded store of active buckets."""
    global _next_sweep
    if len({b for b, _, _ in checks}) != len(checks):
        raise ValueError("Duplicate rate-limit bucket")
    with lock:
        now = time.monotonic()
        if now >= _next_sweep:
            for key in list(_expiry):
                if _expiry[key] <= now:
                    limits.pop(key, None)
                    _expiry.pop(key, None)
            _next_sweep = now + 60
        active = [(b, n, p, [t for t in limits.get(b, []) if now-t < p])
                  for b, n, p in checks]
        if any(len(a) >= n for b,n,p,a in active):
            return False
        if len(limits) + sum(b not in limits for b,n,p,a in active) > _MAX_BUCKETS:
            return False
        for b,n,p,a in active:
            limits[b] = a + [now]
            _expiry[b] = now + p
        return True

def allow(bucket, limit, period=60):
    return allow_all((bucket, limit, period))
