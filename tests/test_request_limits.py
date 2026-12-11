import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import request_limits as rl

class AtomicLimitsTests(unittest.TestCase):
    def setUp(self):
        with rl.lock:
            rl.limits.clear()
            rl._expiry.clear()
            rl._next_sweep = 0

    def test_rejected_network_cannot_spend_global_budget(self):
        def places(network):
            return rl.allow_all(("net:"+network,5,60),("minute",20,60),("day",100,86400))
        self.assertEqual(sum(places("a") for _ in range(100)),5)
        self.assertEqual(len(rl.limits["day"]),5)
        self.assertTrue(places("b"))

    def test_login_flood_cannot_spend_other_network_budget(self):
        def login(network):
            return rl.allow_all(("auth:"+network,8,60),("auth",30,60))
        self.assertEqual(sum(login("a") for _ in range(100)),8)
        self.assertTrue(login("b"))

    def test_atomic_under_concurrency(self):
        with ThreadPoolExecutor(max_workers=16) as pool:
            results=list(pool.map(lambda _:rl.allow_all(("principal",8,60),("global",30,60)),range(100)))
        self.assertEqual(sum(results),8)
        self.assertEqual(len(rl.limits["global"]),8)

    def test_expiry(self):
        with patch.object(rl.time,"monotonic",return_value=100):
            self.assertTrue(rl.allow("old",1,60))
            self.assertFalse(rl.allow("old",1,60))
        with patch.object(rl.time,"monotonic",return_value=161):
            self.assertTrue(rl.allow("new",1,60))
            self.assertNotIn("old",rl.limits)
            self.assertTrue(rl.allow("old",1,60))

    def test_capacity_rejection_is_atomic_and_recovers_after_expiry(self):
        with patch.object(rl, "_MAX_BUCKETS", 3):
            with patch.object(rl.time, "monotonic", return_value=100):
                self.assertTrue(rl.allow_all(("global", 10, 120), ("net:a", 2, 60)))
                self.assertTrue(rl.allow("net:b", 2, 60))
                self.assertFalse(rl.allow_all(("global", 10, 120), ("net:c", 2, 60)))
                self.assertEqual(len(rl.limits["global"]), 1)
                self.assertNotIn("net:c", rl._expiry)
                self.assertEqual(len(rl.limits), 3)
                self.assertTrue(rl.allow("net:a", 2, 60))
            with patch.object(rl.time, "monotonic", return_value=160):
                self.assertTrue(rl.allow_all(("global", 10, 120), ("net:c", 2, 60)))
                self.assertEqual(len(rl.limits["global"]), 2)
                self.assertNotIn("net:a", rl.limits)
                self.assertNotIn("net:b", rl._expiry)

    def test_global_budget_under_concurrent_distinct_principals(self):
        def request(i):
            return rl.allow_all((f"net:{i}", 5, 60), ("global", 20, 60))
        with ThreadPoolExecutor(max_workers=16) as pool:
            results = list(pool.map(request, range(100)))
        self.assertEqual(sum(results), 20)
        self.assertEqual(len(rl.limits["global"]), 20)
        for i, accepted in enumerate(results):
            self.assertEqual(f"net:{i}" in rl.limits, accepted)
            self.assertEqual(f"net:{i}" in rl._expiry, accepted)

    def test_duplicate_bucket_is_rejected_without_mutation(self):
        with self.assertRaises(ValueError):
            rl.allow_all(("same", 5, 60), ("same", 10, 120))
        self.assertEqual(rl.limits, {})
        self.assertEqual(rl._expiry, {})
