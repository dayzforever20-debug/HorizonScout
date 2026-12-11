"""Staging gate checks use fictional credentials and no network."""
import base64
import os
import unittest
from unittest.mock import Mock,patch
with patch.dict(os.environ,{"DATABASE_URL":"postgresql://fake:fake@localhost/fake","PILOT_CODE":"synthetic-pilot","ADMIN_KEY":"synthetic-admin-key-example"}):
    import server

class StagingAccessTests(unittest.TestCase):
    def test_private_pages_and_writes_require_gate(self):
        h=object.__new__(server.Handler)
        h.headers={}
        h.send_data=Mock()
        with patch.object(server,"STAGING",True),patch.object(server,"STAGING_ACCESS_KEY","x"*40):
            self.assertFalse(h.staging_allowed("/"))
            self.assertFalse(h.staging_allowed("/api/account/register",True))
            self.assertFalse(h.staging_allowed("/ready",True))
            self.assertTrue(h.staging_allowed("/health"))
            self.assertTrue(h.staging_allowed("/ready"))
            h.headers={"Authorization":"Basic "+base64.b64encode(b"staging:"+b"x"*40).decode()}
            self.assertTrue(h.staging_allowed("/"))
            self.assertTrue(h.staging_allowed("/api/account/register",True))
    def test_nonstaging_unchanged(self):
        h=object.__new__(server.Handler)
        with patch.object(server,"STAGING",False):
            self.assertTrue(h.staging_allowed("/"))
