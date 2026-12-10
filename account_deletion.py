"""Staging-only authenticated deletion request intake. Does not erase accounts."""
import hmac
import accounts

def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS account_deletion_requests (
        username TEXT PRIMARY KEY REFERENCES accounts(username) ON DELETE CASCADE,
        requested_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""")

def status(db, user):
    record = db.execute(
        "SELECT requested_at FROM account_deletion_requests WHERE username=%s", (user,)
    ).fetchone()
    return {"pending": bool(record), "requested_at": record[0].isoformat() if record else None,
            "deleted": False}

def request(db, token, payload, owner):
    if set(payload) != {"password", "confirm"} or payload.get("confirm") != "DELETE MY ACCOUNT":
        raise ValueError("Confirm that you want to request account deletion.")
    password = payload.get("password")
    if not isinstance(password, str) or not 1 <= len(password) <= 128:
        raise ValueError("Enter your current password.")
    user = accounts.session_user(db, token)
    if not user:
        return 401, {"error": "Sign in and enter your current password."}
    if user == owner:
        return 403, {"error": "Owner accounts require a separate ownership-transfer process."}
    record = db.execute(
        "SELECT password_hash,salt FROM accounts WHERE username=%s FOR UPDATE", (user,)
    ).fetchone()
    if not record or not hmac.compare_digest(accounts.password_hash(password, record[1]), record[0]):
        return 401, {"error": "Sign in and enter your current password."}
    # Recheck the session after acquiring the account lock (e.g. concurrent password reset).
    if accounts.session_user(db, token) != user:
        return 401, {"error": "Sign in and enter your current password."}
    db.execute("""INSERT INTO account_deletion_requests(username) VALUES (%s)
        ON CONFLICT (username) DO NOTHING""", (user,))
    return 202, status(db, user)
