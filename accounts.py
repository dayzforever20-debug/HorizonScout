"""Free-tier accounts, sessions and monthly route allowances."""

import hashlib
import hmac
import ipaddress
import re
import secrets
from datetime import datetime, timezone
from http.cookies import CookieError, SimpleCookie

FREE_ROUTES = 3
DAILY_SIGNUPS_PER_NETWORK = 3
COOKIE = 'horizonscout_session'
SESSION_SECONDS = 30 * 24 * 60 * 60
ACCOUNT_NAME = re.compile(r'[a-zA-Z0-9_]{3,32}')
SESSION_TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')


def init(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS accounts (
            username TEXT PRIMARY KEY, password_hash BYTEA NOT NULL, salt BYTEA NOT NULL
        )
    ''')
    db.execute('ALTER TABLE accounts ADD COLUMN IF NOT EXISTS recovery_hash BYTEA')
    db.execute('''
        CREATE TABLE IF NOT EXISTS account_sessions (
            token_hash BYTEA PRIMARY KEY, username TEXT NOT NULL REFERENCES accounts(username),
            expires_at TIMESTAMPTZ NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS account_route_usage (
            username TEXT NOT NULL REFERENCES accounts(username), month DATE NOT NULL,
            routes INTEGER NOT NULL CHECK (routes >= 0), PRIMARY KEY (username, month)
        )
    ''')

    db.execute("""
        CREATE TABLE IF NOT EXISTS account_signup_limits (
            day DATE NOT NULL, network_hash BYTEA NOT NULL,
            signups INTEGER NOT NULL CHECK (signups >= 0), PRIMARY KEY (day, network_hash)
        )
    """)


def network_address(peer, forwarded_for, trusted_proxies):
    address = normalize_address(peer)

    def trusted(candidate):
        return any(candidate in network for network in trusted_proxies)

    if forwarded_for and trusted(address) and len(forwarded_for) <= 1024:
        try:
            chain = [normalize_address(item.strip()) for item in forwarded_for.split(',')]
        except ValueError:
            chain = []
        for candidate in reversed(chain):
            if not trusted(candidate):
                address = candidate
                break
    prefix = 64 if address.version == 6 else 32
    return ipaddress.ip_network((address, prefix), strict=False).with_prefixlen


def normalize_address(value):
    if '%' in value:
        raise ValueError('Scoped addresses are not accepted.')
    address = ipaddress.ip_address(value)
    return getattr(address, 'ipv4_mapped', None) or address


def reserve_signup(db, network, secret):
    day = datetime.now(timezone.utc).date()
    key = hmac.digest(secret.encode(), f'horizonscout-signup:{day}:{network}'.encode(), 'sha256')
    db.execute('DELETE FROM account_signup_limits WHERE day < %s', (day,))
    row = db.execute("""
        INSERT INTO account_signup_limits VALUES (%s,%s,1)
        ON CONFLICT (day, network_hash) DO UPDATE SET signups=account_signup_limits.signups+1
        WHERE account_signup_limits.signups < %s
        RETURNING signups
    """, (day, key, DAILY_SIGNUPS_PER_NETWORK)).fetchone()
    return row is not None


def token_hash(token):
    return hashlib.sha256(token.encode('ascii')).digest()


def get_token(header):
    try:
        cookie = SimpleCookie(header).get(COOKIE)
    except CookieError:
        return None
    if cookie and SESSION_TOKEN.fullmatch(cookie.value):
        return cookie.value
    return None


def cookie_header(token=None):
    age = SESSION_SECONDS if token else 0
    return f'{COOKIE}={token or ""}; Path=/; Max-Age={age}; HttpOnly; Secure; SameSite=Strict'


def password_hash(password, salt):
    return hashlib.scrypt(password.encode('utf-8'), salt=bytes(salt), n=2**15, r=8, p=3, maxmem=64*1024*1024)


def credentials(payload, creating):
    name = payload.get('username')
    password = payload.get('password')
    minimum = 12 if creating else 1
    if not isinstance(name, str) or not ACCOUNT_NAME.fullmatch(name):
        raise ValueError('Use a username of 3–32 letters, numbers or underscores.')
    if not isinstance(password, str) or not minimum <= len(password) <= 128:
        raise ValueError('Use a password of 12–128 characters.' if creating else 'Enter your password.')
    return name.lower(), password


def authenticate(db, username, password, creating):
    recovery = None
    if creating:
        salt = secrets.token_bytes(16)
        recovery = secrets.token_urlsafe(32)
        created = db.execute(
            'INSERT INTO accounts (username,password_hash,salt,recovery_hash) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING',
            (username, password_hash(password, salt), salt, token_hash(recovery))
        ).rowcount
        if not created:
            return None
    else:
        record = db.execute(
            'SELECT password_hash,salt FROM accounts WHERE username=%s FOR UPDATE', (username,)
        ).fetchone()
        expected, salt = record or (bytes(64), bytes(16))
        if not hmac.compare_digest(password_hash(password, salt), expected) or not record:
            return None
    token = secrets.token_urlsafe(32)
    db.execute('DELETE FROM account_sessions WHERE expires_at <= now()')
    db.execute(
        "INSERT INTO account_sessions VALUES (%s,%s,now() + interval '30 days')",
        (token_hash(token), username)
    )
    return token, recovery


def replace_recovery_code(db, username, password):
    record = db.execute(
        'SELECT password_hash,salt FROM accounts WHERE username=%s FOR UPDATE', (username,)
    ).fetchone()
    if not record or not hmac.compare_digest(password_hash(password, record[1]), record[0]):
        return None
    recovery = secrets.token_urlsafe(32)
    db.execute('UPDATE accounts SET recovery_hash=%s WHERE username=%s', (token_hash(recovery), username))
    return recovery


def reset_password(db, username, recovery, password):
    if not isinstance(recovery, str) or not SESSION_TOKEN.fullmatch(recovery.strip()):
        return None
    supplied_hash = token_hash(recovery.strip())
    # Reject invalid high-entropy recovery tokens before expensive scrypt.
    # Lock the matching account so a concurrent reset cannot reuse the token.
    if not db.execute(
        'SELECT username FROM accounts WHERE username=%s AND recovery_hash=%s FOR UPDATE',
        (username, supplied_hash)
    ).fetchone():
        return None
    replacement = secrets.token_urlsafe(32)
    salt = secrets.token_bytes(16)
    updated = db.execute(
        'UPDATE accounts SET password_hash=%s,salt=%s,recovery_hash=%s WHERE username=%s AND recovery_hash=%s',
        (password_hash(password, salt), salt, token_hash(replacement), username, supplied_hash)
    ).rowcount
    if not updated:
        return None
    db.execute('DELETE FROM account_sessions WHERE username=%s', (username,))
    return replacement


def session_user(db, token):
    if token:
        row = db.execute(
            'SELECT username FROM account_sessions WHERE token_hash=%s AND expires_at > now()',
            (token_hash(token),)
        ).fetchone()
        if row:
            return row[0]
    return None


def revoke(db, token):
    if token:
        db.execute('DELETE FROM account_sessions WHERE token_hash=%s', (token_hash(token),))


def current_month():
    return datetime.now(timezone.utc).date().replace(day=1)


def remaining(db, username):
    row = db.execute(
        'SELECT routes FROM account_route_usage WHERE username=%s AND month=%s',
        (username, current_month())
    ).fetchone()
    return max(0, FREE_ROUTES - row[0]) if row else FREE_ROUTES


def use_route(db, username):
    row = db.execute('''
        INSERT INTO account_route_usage VALUES (%s,%s,1)
        ON CONFLICT (username, month) DO UPDATE SET routes=account_route_usage.routes+1
        WHERE account_route_usage.routes < %s
        RETURNING routes
    ''', (username, current_month(), FREE_ROUTES)).fetchone()
    return FREE_ROUTES - row[0] if row else None
