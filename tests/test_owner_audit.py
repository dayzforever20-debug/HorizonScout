"""Security audit contract: only predefined event names and outcomes, never user payloads."""
import unittest
from unittest.mock import Mock
import owner_audit

class AuditTests(unittest.TestCase):
    def test_known_event_stores_only_category_and_outcome(self):
        db=Mock()
        owner_audit.record(db,"feedback_export","allowed")
        db.execute.assert_called_once_with(
            "INSERT INTO owner_security_audit(event,outcome) VALUES (%s,%s)",
            ("feedback_export","allowed"))
    def test_arbitrary_data_rejected(self):
        db=Mock()
        for event,outcome in [("username: fictional","allowed"),("owner_verify","123456")]:
            with self.assertRaises(ValueError):
                owner_audit.record(db,event,outcome)
        db.execute.assert_not_called()
    def test_expiry_is_bounded(self):
        db=Mock()
        owner_audit.prune(db)
        db.execute.assert_called_once_with("DELETE FROM owner_security_audit WHERE happened_at < now()-interval '90 days'")
