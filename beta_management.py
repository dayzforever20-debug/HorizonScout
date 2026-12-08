"""Registered beta entitlements and explicitly opted-in aggregate usage, no route locations."""
from datetime import datetime, timezone
import accounts


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def init(db):
    db.execute('''CREATE TABLE IF NOT EXISTS beta_memberships (
        username TEXT PRIMARY KEY REFERENCES accounts(username) ON DELETE CASCADE,
        enabled BOOLEAN NOT NULL,
        consent BOOLEAN NOT NULL DEFAULT FALSE,
        route_count INTEGER NOT NULL DEFAULT 0 CHECK (route_count >= 0),
        last_route_day TEXT,
        updated TEXT NOT NULL
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS beta_feedback (
        id TEXT PRIMARY KEY,
        username TEXT NOT NULL REFERENCES accounts(username) ON DELETE CASCADE,
        received TEXT NOT NULL,
        category TEXT NOT NULL,
        rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
        note TEXT NOT NULL
    )''')


def registered(db, username):
    return db.execute('SELECT username FROM accounts WHERE username=%s', (username,)).fetchone() is not None


def enabled(db, username, legacy):
    row = db.execute('SELECT enabled FROM beta_memberships WHERE username=%s', (username,)).fetchone()
    return bool(row[0]) if row is not None else username in legacy


def manage(db, payload, owner):
    if set(payload) != {'username','action'}:
        raise ValueError('Invalid request.')
    raw = payload['username']
    action = payload['action']
    if not isinstance(raw,str) or not accounts.ACCOUNT_NAME.fullmatch(raw.strip()) or action not in ('approve','revoke'):
        raise ValueError('Enter a registered username and choose approve or revoke.')
    user = raw.strip().lower()
    if user == owner:
        raise ValueError('Owner privileges cannot be changed here.')
    if not registered(db,user):
        return 404, {'error':'Account not found. Ask the tester to register first.'}
    db.execute('''INSERT INTO beta_memberships (username,enabled,updated) VALUES (%s,%s,%s)
        ON CONFLICT (username) DO UPDATE SET enabled=excluded.enabled,updated=excluded.updated''',
        (user,action=='approve',stamp()))
    return 200, {'username':user,'enabled':action=='approve'}


def list_members(db, legacy, owner):
    rows = {}
    for user, active, consent, count, day, updated in db.execute('''SELECT username,enabled,consent,route_count,last_route_day,updated FROM beta_memberships ORDER BY username'''):
        if user != owner:
            rows[user] = dict(username=user,registered=True,enabled=active,consent=consent,route_count=count,last_route_day=day,updated=updated)
    for user in sorted(legacy - rows.keys() - {owner}):
        exists = registered(db,user)
        rows[user] = dict(username=user,registered=exists,enabled=exists,consent=False,route_count=0,last_route_day=None,updated=None)
    return sorted(rows.values(),key=lambda r:r['username'])


def own_status(db,user,legacy):
    row = db.execute('SELECT consent,route_count,last_route_day FROM beta_memberships WHERE username=%s',(user,)).fetchone()
    return {'enabled':enabled(db,user,legacy),'consent':bool(row and row[0]),'route_count':row[1] if row else 0,'last_route_day':row[2] if row else None}


def consent(db,user,payload,legacy):
    if set(payload) != {'consent'} or type(payload['consent']) is not bool:
        raise ValueError('Choose whether to share aggregate route activity.')
    value = payload['consent']
    if not enabled(db,user,legacy) and value:
        return 403, {'error':'Beta access is not active.'}
    if not value and not enabled(db,user,legacy) and db.execute('SELECT username FROM beta_memberships WHERE username=%s',(user,)).fetchone() is None:
        return 200, own_status(db,user,legacy)
    # Existing membership wins over the legacy list, including revocation.
    db.execute('''INSERT INTO beta_memberships (username,enabled,consent,updated) VALUES (%s,%s,%s,%s)
        ON CONFLICT (username) DO UPDATE SET consent=excluded.consent,
        route_count=CASE WHEN excluded.consent THEN beta_memberships.route_count ELSE 0 END,
        last_route_day=CASE WHEN excluded.consent THEN beta_memberships.last_route_day ELSE NULL END''',
        (user,user in legacy,value,stamp()))
    return 200, own_status(db,user,legacy)


def record_route(db,user):
    db.execute('''UPDATE beta_memberships SET route_count=route_count+1,last_route_day=%s
        WHERE username=%s AND enabled=TRUE AND consent=TRUE''',(datetime.now(timezone.utc).date().isoformat(),user))


def feedback(db,user,payload,legacy):
    import uuid
    if not enabled(db,user,legacy):
        return 403, {'error':'Beta access is not active.'}
    if set(payload) != {'category','rating','note'}:
        raise ValueError('Invalid feedback.')
    category,rating,note = payload['category'],payload['rating'],payload['note']
    if category not in ('usability','routing','safety','charging','other') or type(rating) is not int or not 1<=rating<=5 or not isinstance(note,str) or not 1<=len(note.strip())<=500:
        raise ValueError('Choose a category, rating and a short note.')
    db.execute('INSERT INTO beta_feedback VALUES (%s,%s,%s,%s,%s,%s)',(uuid.uuid4().hex,user,stamp(),category,rating,note.strip()))
    return 201, {'received':True}


def recent_feedback(db):
    return [dict(username=u,received=t,category=c,rating=r,note=n) for u,t,c,r,n in db.execute('SELECT username,received,category,rating,note FROM beta_feedback ORDER BY received DESC LIMIT 100')]


def delete_feedback(db,user):
    db.execute('DELETE FROM beta_feedback WHERE username=%s',(user,))
    return 200, {'deleted':True}
