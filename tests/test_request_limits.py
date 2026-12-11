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
