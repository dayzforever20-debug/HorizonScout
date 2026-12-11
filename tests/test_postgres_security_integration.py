"""Real PostgreSQL integration tests, ONLY for an ephemeral local CI database.
No Neon, Render, live accounts or external credentials are used.
"""
import os
import unittest
from unittest.mock import patch

import psycopg
import pyotp
import accounts
import account_deletion
import owner_mfa
import owner_audit
import map_quota

# Intentionally fixed loopback fixture; never read DATABASE_URL or deployment secrets.
DSN = "postgresql://hs_fixture:hs_fixture_only@127.0.0.1:5432/hs_fixture"
SEED = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # public test vector, never deploy

@unittest.skipUnless(os.getenv("HORIZONSCOUT_LOCAL_CI") == "1", "requires disposable local PostgreSQL")
class PostgreSQLSecurityTests(unittest.TestCase):
    def setUp(self):
        self.db = psycopg.connect(DSN, connect_timeout=5)
        self.addCleanup(self.db.close)
        self.addCleanup(self.db.rollback)
        ident = self.db.execute("SELECT current_database(),current_user").fetchone()
        self.assertEqual(ident, ("hs_fixture", "hs_fixture"))
        accounts.init(self.db)
        owner_mfa.init(self.db)
        owner_audit.init(self.db)
        account_deletion.init(self.db)

    def create_account(self, name):
        result = accounts.authenticate(self.db, name, "fictional-test-password", True)
        self.assertIsNotNone(result)
        return result

    def test_real_session_mfa_replay_and_reset_revocation(self):
        owner_token, recovery = self.create_account("fixture_owner")
        other_token, _ = self.create_account("fixture_other")
        self.assertEqual(accounts.session_user(self.db, owner_token), "fixture_owner")
        self.assertFalse(owner_mfa.granted(self.db, owner_token, "fixture_owner", "fixture_owner", SEED))
        stamp = 1800000015
        code = pyotp.TOTP(SEED).at(stamp)
        with patch.object(owner_mfa.time, "time", return_value=stamp):
            self.assertTrue(owner_mfa.verify(self.db, owner_token, "fixture_owner", "fixture_owner", SEED, code))
            self.assertFalse(owner_mfa.verify(self.db, owner_token, "fixture_owner", "fixture_owner", SEED, code))
        self.assertTrue(owner_mfa.granted(self.db, owner_token, "fixture_owner", "fixture_owner", SEED))
        self.assertFalse(owner_mfa.granted(self.db, other_token, "fixture_other", "fixture_owner", SEED))
        self.assertFalse(owner_mfa.granted(self.db, owner_token, "fixture_owner", "fixture_owner", "A"*32))
        self.assertIsNotNone(accounts.reset_password(self.db, "fixture_owner", recovery, "fictional-new-password"))
        self.assertIsNone(accounts.session_user(self.db, owner_token))
        self.assertFalse(owner_mfa.granted(self.db, owner_token, "fixture_owner", "fixture_owner", SEED))
        self.assertEqual(self.db.execute("SELECT count(*) FROM owner_mfa_grants").fetchone()[0], 0)
        self.assertEqual(accounts.session_user(self.db, other_token), "fixture_other")

    def test_deletion_intake_is_account_scoped_and_idempotent(self):
        token, _ = self.create_account("fixture_customer")
        other_token, _ = self.create_account("fixture_other")
        payload = {"password":"fictional-test-password","confirm":"DELETE MY ACCOUNT"}
        with self.assertRaises(ValueError):
            account_deletion.request(self.db, token, dict(payload, username="fixture_other"), "fixture_owner")
        self.assertEqual(account_deletion.request(self.db, token, dict(payload, password="wrong"), "fixture_owner")[0], 401)
        first = account_deletion.request(self.db, token, payload, "fixture_owner")
        second = account_deletion.request(self.db, token, payload, "fixture_owner")
        self.assertEqual(first, second)
        self.assertEqual(first[0], 202)
        self.assertFalse(first[1]["deleted"])
        self.assertTrue(first[1]["pending"])
        self.assertFalse(account_deletion.status(self.db, "fixture_other")["pending"])
        self.assertEqual(accounts.session_user(self.db, other_token), "fixture_other")
        self.assertEqual(self.db.execute("SELECT count(*) FROM accounts").fetchone()[0], 2)

    def test_mfa_attempt_limit_expiry_and_explicit_revocation(self):
        token, _ = self.create_account("fixture_owner")
        stamp = 1800000015
        code = pyotp.TOTP(SEED).at(stamp)
        wrong = "000000" if code != "000000" else "999999"
        with patch.object(owner_mfa.time, "time", return_value=stamp):
            for _ in range(owner_mfa.MAX_ATTEMPTS):
                self.assertFalse(owner_mfa.verify(self.db, token, "fixture_owner", "fixture_owner", SEED, wrong))
            self.assertFalse(owner_mfa.verify(self.db, token, "fixture_owner", "fixture_owner", SEED, code))
            self.db.execute("UPDATE owner_mfa_state SET window_start=now()-interval '6 minutes'")
            self.assertTrue(owner_mfa.verify(self.db, token, "fixture_owner", "fixture_owner", SEED, code))
            self.assertTrue(owner_mfa.granted(self.db, token, "fixture_owner", "fixture_owner", SEED))
            self.db.execute("UPDATE owner_mfa_grants SET expires_at=now()-interval '1 second'")
            self.assertFalse(owner_mfa.granted(self.db, token, "fixture_owner", "fixture_owner", SEED))
        with patch.object(owner_mfa.time, "time", return_value=stamp+30):
            self.assertTrue(owner_mfa.verify(self.db, token, "fixture_owner", "fixture_owner", SEED, pyotp.TOTP(SEED).at(stamp+30)))
        owner_mfa.revoke(self.db, token)
        self.assertFalse(owner_mfa.granted(self.db, token, "fixture_owner", "fixture_owner", SEED))
        self.assertEqual(accounts.session_user(self.db, token), "fixture_owner")

    def test_expired_session_and_independent_route_allowance(self):
        token, _ = self.create_account("fixture_customer")
        other_token, _ = self.create_account("fixture_other")
        self.assertEqual(accounts.remaining(self.db, "fixture_customer"), accounts.FREE_ROUTES)
        for remaining in reversed(range(accounts.FREE_ROUTES)):
            self.assertEqual(accounts.use_route(self.db, "fixture_customer"), remaining)
        self.assertIsNone(accounts.use_route(self.db, "fixture_customer"))
        self.assertEqual(accounts.remaining(self.db, "fixture_other"), accounts.FREE_ROUTES)
        self.db.execute("UPDATE account_sessions SET expires_at=now()-interval '1 second' WHERE token_hash=%s", (accounts.token_hash(token),))
        self.assertIsNone(accounts.session_user(self.db, token))
        self.assertEqual(accounts.session_user(self.db, other_token), "fixture_other")
        payload = {"password":"fictional-test-password","confirm":"DELETE MY ACCOUNT"}
        self.assertEqual(account_deletion.request(self.db, token, payload, "fixture_owner")[0], 401)

    def test_map_provider_budget_isolated(self):
        map_quota.init(self.db)
        secret="fictional-ci-quota-key"
        for _ in range(map_quota.PRINCIPAL_DAILY):
            self.assertTrue(map_quota.reserve(self.db,"account:fixture_a",secret))
        for _ in range(10):
            self.assertFalse(map_quota.reserve(self.db,"account:fixture_a",secret))
        self.assertEqual(self.db.execute("SELECT calls FROM quota").fetchone()[0],map_quota.PRINCIPAL_DAILY)
        self.assertTrue(map_quota.reserve(self.db,"account:fixture_b",secret))
        self.assertEqual(self.db.execute("SELECT calls FROM quota").fetchone()[0],map_quota.PRINCIPAL_DAILY+1)
        self.db.execute("UPDATE quota SET calls=%s",(map_quota.GLOBAL_DAILY,))
        self.assertFalse(map_quota.reserve(self.db,"account:fixture_c",secret))
        self.assertEqual(self.db.execute("SELECT count(*) FROM map_principal_quota").fetchone()[0],2)

    def test_recovery_rejects_invalid_codes_before_hashing(self):
        token, recovery = self.create_account("fixture_customer")
        _, other_recovery = self.create_account("fixture_other")
        with patch.object(accounts, "password_hash", side_effect=AssertionError("invalid recovery must not hash")):
            self.assertIsNone(accounts.reset_password(self.db, "fixture_customer", other_recovery, "fictional-new-password"))
            self.assertIsNone(accounts.reset_password(self.db, "missing_customer", recovery, "fictional-new-password"))
            self.assertIsNone(accounts.reset_password(self.db, "fixture_customer", "invalid", "fictional-new-password"))
        self.assertEqual(accounts.session_user(self.db, token), "fixture_customer")

    def test_recovery_is_single_use_and_revokes_all_customer_sessions(self):
        token, recovery = self.create_account("fixture_customer")
        second_token, _ = accounts.authenticate(self.db, "fixture_customer", "fictional-test-password", False)
        other_token, _ = self.create_account("fixture_other")
        replacement = accounts.reset_password(self.db, "fixture_customer", recovery, "fictional-new-password")
        self.assertIsNotNone(replacement)
        self.assertNotEqual(replacement, recovery)
        with patch.object(accounts, "password_hash", side_effect=AssertionError("used recovery must not hash")):
            self.assertIsNone(accounts.reset_password(self.db, "fixture_customer", recovery, "fictional-other-password"))
        self.assertIsNone(accounts.session_user(self.db, token))
        self.assertIsNone(accounts.session_user(self.db, second_token))
        self.assertEqual(accounts.session_user(self.db, other_token), "fixture_other")
        self.assertIsNone(accounts.authenticate(self.db, "fixture_customer", "fictional-test-password", False))
        self.assertIsNotNone(accounts.authenticate(self.db, "fixture_customer", "fictional-new-password", False))

    def test_audit_does_not_accept_arbitrary_content(self):
        owner_audit.record(self.db, "owner_verify", "allowed")
        owner_audit.record(self.db, "feedback_export", "allowed")
        with self.assertRaises(ValueError):
            owner_audit.record(self.db, "owner_verify", "fictional secret")
        rows = self.db.execute("SELECT event,outcome FROM owner_security_audit ORDER BY id").fetchall()
        self.assertEqual(rows, [("owner_verify","allowed"),("feedback_export","allowed")])

if __name__ == "__main__":
    unittest.main()
