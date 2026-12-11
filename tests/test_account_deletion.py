"""Synthetic unit tests for deletion request intake; no live DB access."""
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch
import account_deletion

class DeletionRequestTests(unittest.TestCase):
    def setUp(self):
        self.db=Mock()
        self.payload={"password":"fictional-password","confirm":"DELETE MY ACCOUNT"}
        self.time=datetime(2026,12,10,tzinfo=timezone.utc)

    def test_confirmation_required(self):
        with self.assertRaises(ValueError):
            account_deletion.request(self.db,"session",{"password":"test"},"owner")
        self.db.execute.assert_not_called()

    def test_client_cannot_choose_another_account(self):
        with self.assertRaises(ValueError):
            account_deletion.request(self.db,"session",{**self.payload,"username":"other"},"owner")
        self.db.execute.assert_not_called()

    def test_signed_out_rejected(self):
        with patch.object(account_deletion.accounts,"session_user",return_value=None):
            status,_=account_deletion.request(self.db,"session",self.payload,"owner")
        self.assertEqual(status,401)
        self.db.execute.assert_not_called()

    def test_owner_protected(self):
        with patch.object(account_deletion.accounts,"session_user",return_value="owner"):
            status,_=account_deletion.request(self.db,"session",self.payload,"owner")
        self.assertEqual(status,403)
        self.db.execute.assert_not_called()

    def test_wrong_password_does_not_enqueue(self):
        self.db.execute.return_value.fetchone.return_value=(b"expected",b"salt")
        with patch.object(account_deletion.accounts,"session_user",return_value="alice"), patch.object(account_deletion.accounts,"password_hash",return_value=b"wrong"):
            status,_=account_deletion.request(self.db,"session",self.payload,"owner")
        self.assertEqual(status,401)
        self.assertEqual(self.db.execute.call_count,1)

    def test_revoked_session_does_not_enqueue(self):
        self.db.execute.return_value.fetchone.return_value=(b"expected",b"salt")
        with patch.object(account_deletion.accounts,"session_user",side_effect=["alice",None]), patch.object(account_deletion.accounts,"password_hash",return_value=b"expected"):
            status,_=account_deletion.request(self.db,"session",self.payload,"owner")
        self.assertEqual(status,401)
        self.assertEqual(self.db.execute.call_count,1)

    def test_valid_request_is_scoped_idempotent_and_not_erasure(self):
        self.db.execute.return_value.fetchone.side_effect=[(b"expected",b"salt"),(self.time,)]
        with patch.object(account_deletion.accounts,"session_user",return_value="alice"), patch.object(account_deletion.accounts,"password_hash",return_value=b"expected"):
            status,body=account_deletion.request(self.db,"session",self.payload,"owner")
        self.assertEqual(status,202)
        self.assertTrue(body["pending"])
        self.assertFalse(body["deleted"])
        writes=self.db.execute.call_args_list
        self.assertIn("ON CONFLICT (username) DO NOTHING",writes[1].args[0])
        self.assertEqual(writes[1].args[1],("alice",))
        self.assertEqual(writes[2].args[1],("alice",))
        self.assertNotIn(self.payload["password"],str(writes))

if __name__=="__main__":
    unittest.main()
