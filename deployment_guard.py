"""Fail-closed deployment identity and verified database transport."""
import os
import re
import ssl
from pathlib import Path
from psycopg.conninfo import conninfo_to_dict
from psycopg import Error as DatabaseError

class DeploymentError(RuntimeError):
    pass

HOST = re.compile(r"ep-[a-z0-9-]+(?:\.[a-z0-9-]+)+\.neon\.tech", re.ASCII)
ALLOWED = {"host", "port", "dbname", "user", "password", "sslmode", "channel_binding"}

def connection_options(url, env):
    environment = env.get("HORIZONSCOUT_ENVIRONMENT", "")
    expected = env.get("HORIZONSCOUT_EXPECTED_DB_HOST", "")
    if environment not in ("staging", "production") or not HOST.fullmatch(expected):
        raise DeploymentError("Set the deployment environment and exact trusted Neon database hostname.")
    if any(key.startswith("PG") for key in env):
        raise DeploymentError("Remove PostgreSQL environment overrides before starting.")
    try:
        options = conninfo_to_dict(url)
    except (DatabaseError, ValueError, TypeError):
        raise DeploymentError("Invalid database connection configuration.") from None
    if set(options) - ALLOWED or options.get("host") != expected or options.get("port", "5432") != "5432":
        raise DeploymentError("Database connection does not match the approved endpoint.")
    if not all(options.get(k) for k in ("dbname", "user", "password")):
        raise DeploymentError("Database connection credentials are incomplete.")
    ca = env.get("HORIZONSCOUT_DB_CA_FILE") or ssl.get_default_verify_paths().cafile
    if not ca or not Path(ca).is_file():
        raise DeploymentError("A trusted CA bundle is required for database TLS.")
    options.update(sslmode="verify-full", sslrootcert=ca, channel_binding="require", connect_timeout=10)
    return options

def verify_identity(db, environment):
    row = db.execute("SELECT environment FROM hs_deployment.identity WHERE singleton = true").fetchone()
    if row != (environment,):
        raise DeploymentError("Database deployment identity does not match. Startup refused.")
