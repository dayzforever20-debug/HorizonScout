"""Database-backed provider-call budget. Reserve before each upstream attempt."""
import hmac
from datetime import datetime, timezone

GLOBAL_DAILY = 100  # Preserve the current ceiling until provider terms are verified.
PRINCIPAL_DAILY = 20

def init(db):
    db.execute("CREATE TABLE IF NOT EXISTS quota (day TEXT PRIMARY KEY, calls INTEGER NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS map_principal_quota (
        day TEXT NOT NULL, principal_hash BYTEA NOT NULL,
        calls INTEGER NOT NULL CHECK (calls >= 0), PRIMARY KEY (day, principal_hash)
    )""")

def reserve(db, principal, secret):
    day = datetime.now(timezone.utc).date().isoformat()
    key = hmac.digest(secret.encode(), ("horizonscout-map-quota:"+day+":"+principal).encode(), "sha256")
    # All callers lock the global row first; never consume it for rejected principals.
    db.execute("INSERT INTO quota VALUES (%s,0) ON CONFLICT (day) DO NOTHING", (day,))
    used = db.execute("SELECT calls FROM quota WHERE day=%s FOR UPDATE", (day,)).fetchone()[0]
    if used >= GLOBAL_DAILY:
        return False
    row = db.execute("""INSERT INTO map_principal_quota VALUES (%s,%s,1)
        ON CONFLICT (day,principal_hash) DO UPDATE SET calls=map_principal_quota.calls+1
        WHERE map_principal_quota.calls < %s RETURNING calls""",
        (day,key,PRINCIPAL_DAILY)).fetchone()
    if not row:
        return False
    db.execute("UPDATE quota SET calls=calls+1 WHERE day=%s", (day,))
    return True

def prune(db):
    day = datetime.now(timezone.utc).date().isoformat()
    db.execute("DELETE FROM map_principal_quota WHERE day < %s", (day,))
    db.execute("DELETE FROM quota WHERE day < %s", (day,))
