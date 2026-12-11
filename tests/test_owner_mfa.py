"""Synthetic MFA tests; no live accounts, database or secrets."""
import unittest
from unittest.mock import Mock,patch
import owner_mfa

# Public RFC 6238 example secret, NEVER deploy it.
SEED="GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"

class OwnerMFATests(unittest.TestCase):
    def test_rfc_example_and_invalid_codes(self):
        self.assertEqual(owner_mfa.matching_step(SEED,"287082",59),1)
        self.assertEqual(owner_mfa.matching_step(SEED,"287082",60),1)
        self.assertIsNone(owner_mfa.matching_step(SEED,"287082",90))
        self.assertIsNone(owner_mfa.matching_step(SEED,"abc123",59))

    def test_no_seed_nonowner_or_no_session_fail_closed(self):
        db=Mock()
        for token,user,seed in [(None,"owner",SEED),("test","other",SEED),("test","owner","")]:
            self.assertFalse(owner_mfa.granted(db,token,user,"owner",seed))
            self.assertFalse(owner_mfa.verify(db,token,user,"owner",seed,"287082"))
        db.execute.assert_not_called()

    def test_used_code_cannot_issue_another_grant(self):
        db=Mock()
        db.execute.return_value.fetchone.return_value=(1,owner_mfa.seed_tag(SEED))
        with patch.object(owner_mfa.accounts,"session_user",return_value="owner"),patch.object(owner_mfa.time,"time",return_value=59):
            self.assertFalse(owner_mfa.verify(db,"synthetic","owner","owner",SEED,"287082"))
        self.assertEqual(db.execute.call_count,3)

    def test_valid_code_creates_session_bound_grant(self):
        db=Mock()
        db.execute.return_value.fetchone.return_value=(-1,None)
        with patch.object(owner_mfa.accounts,"session_user",return_value="owner"),patch.object(owner_mfa.time,"time",return_value=59):
            self.assertTrue(owner_mfa.verify(db,"synthetic","owner","owner",SEED,"287082"))
        args=db.execute.call_args.args
        self.assertIn("10 minutes",args[0])
        self.assertEqual(args[1],(owner_mfa.accounts.token_hash("synthetic"),owner_mfa.seed_tag(SEED)))
        self.assertNotIn("287082",str(db.execute.call_args_list))

    def test_database_attempt_limit_blocks_new_grant(self):
        db=Mock()
        db.execute.return_value.fetchone.return_value=None
        with patch.object(owner_mfa.accounts,"session_user",return_value="owner"):
            self.assertFalse(owner_mfa.verify(db,"synthetic","owner","owner",SEED,"287082"))
        self.assertEqual(db.execute.call_count,3)

    def test_grant_lookup_is_bound_to_session_seed_owner_and_expiry(self):
        db=Mock()
        db.execute.return_value.fetchone.return_value=None
        self.assertFalse(owner_mfa.granted(db,"synthetic","owner","owner",SEED))
        query,args=db.execute.call_args.args
        self.assertIn("g.expires_at>now()",query)
        self.assertIn("s.expires_at>now()",query)
        self.assertEqual(args,(owner_mfa.accounts.token_hash("synthetic"),owner_mfa.seed_tag(SEED),"owner"))

if __name__=="__main__":
    unittest.main()
