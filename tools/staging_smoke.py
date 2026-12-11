"""Run ONLY against a dedicated staging deployment; no routing or paid API calls."""
import argparse
import concurrent.futures
import json
import statistics
import time
import urllib.request
import urllib.error
from urllib.parse import urlsplit

def request(url):
    start = time.monotonic()
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            ok = response.status == 200 and json.load(response).get("ready") is True
    except (OSError, ValueError):
        ok = False
    return ok, time.monotonic() - start

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--confirm-staging", action="store_true", required=True)
    parser.add_argument("--requests", type=int, default=40)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    u = urlsplit(args.url)
    if u.scheme != "https" or not u.hostname or "staging" not in u.hostname or u.username or u.password or u.path not in ("", "/") or u.query or u.fragment:
        parser.error("Use a dedicated HTTPS staging host with staging in its hostname.")
    if not 1 <= args.requests <= 200 or not 1 <= args.workers <= 10:
        parser.error("Limited smoke test only: 1–200 requests and 1–10 workers.")
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(request, [args.url.rstrip("/") + "/ready"] * args.requests))
    times = sorted(t for _, t in results)
    failures = sum(not ok for ok, _ in results)
    p95 = times[max(0, (95 * len(times) + 99) // 100 - 1)]
    print(json.dumps({"requests": len(times), "failures": failures, "median_seconds": statistics.median(times), "p95_seconds": p95}))
    raise SystemExit(1 if failures or p95 > 2 else 0)

if __name__ == "__main__":
    main()
