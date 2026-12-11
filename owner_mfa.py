"""Short-lived owner step-up using PyOTP, session binding and database replay protection.
Not a replacement for managed-auth MFA. No secret or OTP is stored in the database.
"""
import hashlib
import hmac
import re
import time
import accounts

STEP_SECONDS = 30
GRANT_MINUTES = 10
MAX_ATTEMPTS = 5

def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS owner_mfa_state (
        singleton boolean PRIMARY KEY CHECK (singleton),
        window_start TIMESTAMPTZ NOT NULL DEFAULT now(),
        attempts integer NOT NULL DEFAULT 0,
        last_step bigint NOT NULL DEFAULT -1,
        seed_tag bytea
    )""")
    db.execute("INSERT INTO owner_mfa_state(singleton) VALUES (true) ON CONFLICT DO NOTHING")
    db.execute("""CREATE TABLE IF NOT EXISTS owner_mfa_grants (
        token_hash bytea PRIMARY KEY REFERENCES account_sessions(token_hash) ON DELETE CASCADE,
        seed_tag bytea NOT NULL,
        expires_at TIMESTAMPTZ NOT NULL
    )""")

def seed_tag(seed):
    if not isinstance(seed,str) or not re.fullmatch(r"[A-Z2-7]{32,64}",seed):
        return None
    return hashlib.sha256(seed.encode("ascii")).digest()

def matching_step(seed, code, timestamp):
    if not isinstance(code,str) or not re.fullmatch(r"[0-9]{6}",code):
        return None
    import pyotp
    totp=pyotp.TOTP(seed, digits=6, interval=STEP_SECONDS)
    step=int(timestamp)//STEP_SECONDS
    for candidate in (step,step-1):
        if hmac.compare_digest(totp.generate_otp(candidate),code):
            return candidate
    return None

def verify(db, token, username, owner, seed, code):
    tag=seed_tag(seed)
    if not tag or not owner or username!=owner or not token:
        return False
    # Lock owner row first, consistent with password reset; verify the session again.
    db.execute("SELECT username FROM accounts WHERE username=%s FOR UPDATE",(owner,))
    if accounts.session_user(db,token)!=owner:
        return False
    db.execute("""UPDATE owner_mfa_state SET attempts=0,window_start=now()
        WHERE singleton AND window_start <= now()-interval '5 minutes'""")
    row=db.execute("""UPDATE owner_mfa_state SET attempts=attempts+1
        WHERE singleton AND attempts < %s RETURNING last_step,seed_tag""",(MAX_ATTEMPTS,)).fetchone()
    if not row:
        return False
    step=matching_step(seed,code,time.time())
    last,old_tag=row
    if step is None or (old_tag is not None and hmac.compare_digest(bytes(old_tag),tag) and step<=last):
        return False
    db.execute("UPDATE owner_mfa_state SET last_step=%s,seed_tag=%s WHERE singleton",(step,tag))
    db.execute("""INSERT INTO owner_mfa_grants(token_hash,seed_tag,expires_at)
        VALUES (%s,%s,now()+interval '10 minutes')
        ON CONFLICT(token_hash) DO UPDATE SET seed_tag=excluded.seed_tag,expires_at=excluded.expires_at""",
        (accounts.token_hash(token),tag))
    return True

def granted(db, token, username, owner, seed):
    tag=seed_tag(seed)
    if not tag or not token or not owner or username!=owner:
        return False
    return db.execute("""SELECT 1 FROM owner_mfa_grants g JOIN account_sessions s USING(token_hash)
        WHERE g.token_hash=%s AND g.seed_tag=%s AND g.expires_at>now()
        AND s.expires_at>now() AND s.username=%s""",(accounts.token_hash(token),tag,owner)).fetchone() is not None

def revoke(db, token):
    if token:
        db.execute("DELETE FROM owner_mfa_grants WHERE token_hash=%s",(accounts.token_hash(token),))
