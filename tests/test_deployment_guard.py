"""No database or network calls; synthetic deployment configurations only."""
import tempfile
import unittest
from unittest.mock import Mock
from deployment_guard import connection_options, verify_identity, DeploymentError

HOST = "ep-example-staging.c-1.us-east-2.aws.neon.tech"
URL = "postgresql://fake:synthetic@" + HOST + "/neondb?sslmode=require&channel_binding=require"

class DeploymentGuardTests(unittest.TestCase):
    def setUp(self):
        self.ca = tempfile.NamedTemporaryFile()
        self.addCleanup(self.ca.close)
        self.env = {"HORIZONSCOUT_ENVIRONMENT": "staging",
                    "HORIZONSCOUT_EXPECTED_DB_HOST": HOST,
                    "HORIZONSCOUT_DB_CA_FILE": self.ca.name}

    def test_tls_cannot_be_downgraded_by_uri(self):
        opts = connection_options(URL.replace("sslmode=require", "sslmode=disable"), self.env)
        self.assertEqual(opts["sslmode"], "verify-full")
        self.assertEqual(opts["channel_binding"], "require")
        self.assertEqual(opts["host"], HOST)

    def test_wrong_endpoint_refused(self):
        with self.assertRaises(DeploymentError):
            connection_options(URL.replace(HOST, "ep-other.c-1.us-east-2.aws.neon.tech"), self.env)

    def test_missing_environment_refused(self):
        with self.assertRaises(DeploymentError):
            connection_options(URL, {**self.env, "HORIZONSCOUT_ENVIRONMENT": ""})

    def test_connection_overrides_refused(self):
        for suffix in ("&hostaddr=127.0.0.1", "&service=unknown", "&options=-c%20search_path%3Dpublic"):
            with self.subTest(suffix=suffix), self.assertRaises(DeploymentError):
                connection_options(URL + suffix, self.env)
        with self.assertRaises(DeploymentError):
            connection_options(URL, {**self.env, "PGHOSTADDR": "127.0.0.1"})

    def test_missing_ca_refused(self):
        with self.assertRaises(DeploymentError):
            connection_options(URL, {**self.env, "HORIZONSCOUT_DB_CA_FILE": self.ca.name + "-absent"})

    def test_matching_identity(self):
        db = Mock()
        db.execute.return_value.fetchone.return_value = ("staging",)
        verify_identity(db, "staging")

    def test_wrong_or_missing_identity_refused(self):
        db = Mock()
        for result in (("production",), None):
            db.execute.return_value.fetchone.return_value = result
            with self.assertRaises(DeploymentError):
                verify_identity(db, "staging")

if __name__ == "__main__":
    unittest.main()
