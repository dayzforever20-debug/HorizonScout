"""Synthetic-only regression tests; no live database or external network."""
import os
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

with patch.dict(os.environ, {
    "DATABASE_URL": "postgresql://unused:unused@localhost/unused",
    "PILOT_CODE": "synthetic-pilot-code",
    "ADMIN_KEY": "synthetic-administrator-key-only",
    "HORIZONSCOUT_FREE_TIER": "1",
    "HORIZONSCOUT_OWNER_USERNAME": "synthetic_owner",
    "HORIZONSCOUT_TRUSTED_PROXIES": "",
}):
    import server


class PrivateFeedbackTests(unittest.TestCase):
    def request(self, path, key, identity, enabled=True, limited=False, mfa=True):
        handler = object.__new__(server.Handler)
        handler.path = path
        handler.headers = {"X-Admin-Key": key}
        handler.account_token = Mock(return_value="synthetic-session")
        handler.send_data = Mock()
        db = Mock()
        db.execute.return_value = []
        with patch.object(server, "FREE_TIER", enabled), \
             patch.object(server, "OWNER_USERNAME", "synthetic_owner"), \
             patch.object(server, "connect", return_value=nullcontext(db)), \
             patch.object(server.accounts, "session_user", return_value=identity), \
             patch.object(server.owner_mfa, "granted", return_value=mfa), \
             patch.object(server.owner_audit, "record"), \
             patch.object(server, "allow", return_value=not limited):
            handler.do_GET()
        return handler.send_data, db

    def test_key_alone_or_other_account_cannot_read_or_export(self):
        for path in ("/api/results", "/api/export"):
            for identity in (None, "other_user"):
                with self.subTest(path=path, identity=identity):
                    send, db = self.request(path, server.ADMIN, identity)
                    send.assert_called_once_with("{}", 403)
                    db.execute.assert_not_called()

    def test_owner_with_wrong_key_denied(self):
        for path in ("/api/results", "/api/export"):
            send, db = self.request(path, "wrong", "synthetic_owner")
            send.assert_called_once_with("{}", 403)
            db.execute.assert_not_called()

    def test_disabled_accounts_fail_closed(self):
        send, db = self.request("/api/results", server.ADMIN, "synthetic_owner", enabled=False)
        send.assert_called_once_with("{}", 403)
        db.execute.assert_not_called()

    def test_owner_without_recent_mfa_denied(self):
        for path in ("/api/results", "/api/export"):
            send, db = self.request(path, server.ADMIN, "synthetic_owner", mfa=False)
            send.assert_called_once_with("{}", 403)
            db.execute.assert_not_called()

    def test_rate_limited_owner_cannot_read(self):
        send, db = self.request("/api/results", server.ADMIN, "synthetic_owner", limited=True)
        send.assert_called_once_with("{}", 429)
        db.execute.assert_not_called()

    def test_owner_can_read_with_both_credentials(self):
        send, db = self.request("/api/results", server.ADMIN, "synthetic_owner")
        send.assert_called_once_with("[]")
        db.execute.assert_called_once()

    def test_owner_can_export_with_both_credentials(self):
        send, db = self.request("/api/export", server.ADMIN, "synthetic_owner")
        self.assertEqual(send.call_args.kwargs["download"], "HorizonScout-feedback.csv")
        db.execute.assert_called_once()

    def test_expiry_cleanup_has_bounded_predicates(self):
        db = Mock()
        server.prune_expired_private_data(db)
        statements = [call.args[0] for call in db.execute.call_args_list]
        self.assertEqual(len(statements), 4)
        self.assertIn("expires_at <= now()", statements[0])
        self.assertIn("day < (now() AT TIME ZONE 'UTC')::date", statements[1])
        self.assertIn("expires_at < now() - interval '24 hours'", statements[2])
        self.assertIn("48 hours", statements[3])


if __name__ == "__main__":
    unittest.main()
