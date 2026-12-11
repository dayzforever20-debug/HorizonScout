"""Minimal security audit trail: fixed event names, timestamps and outcomes only."""
EVENTS = frozenset({"owner_verify", "owner_revoke", "account_summary", "feedback_read",
                    "feedback_export", "beta_members_read", "beta_access_change",
                    "place_review_read", "place_review_change"})
OUTCOMES = frozenset({"allowed", "denied", "completed", "rejected"})

def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS owner_security_audit (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        happened_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        event TEXT NOT NULL CHECK (event IN ('owner_verify','owner_revoke','account_summary',
            'feedback_read','feedback_export','beta_members_read','beta_access_change',
            'place_review_read','place_review_change')),
        outcome TEXT NOT NULL CHECK (outcome IN ('allowed','denied','completed','rejected'))
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS owner_security_audit_time ON owner_security_audit(happened_at)")

def record(db,event,outcome):
    if event not in EVENTS or outcome not in OUTCOMES:
        raise ValueError("Unknown security audit event")
    db.execute("INSERT INTO owner_security_audit(event,outcome) VALUES (%s,%s)",(event,outcome))

def prune(db):
    db.execute("DELETE FROM owner_security_audit WHERE happened_at < now()-interval '90 days'")
