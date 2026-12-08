"""Voluntary Minnesota community fuel prices; no trip, address or GPS history."""
import hashlib, hmac, re, time, uuid

GRADES = ('regular', 'midgrade', 'premium', 'diesel', 'e85')
HEX = re.compile(r'[0-9a-f]{64}')
VERSION = re.compile(r'[0-9a-f]{32}')


def digest(secret, message):
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def station_id(item):
    # Use the provider's point identity consistently across search sections.
    return hashlib.sha256(f"{item['lat']:.5f}|{item['lng']:.5f}|{item['name'].strip().casefold()}".encode()).hexdigest()


def token(secret, station, now=None):
    expiry = int(time.time() if now is None else now) + 3600
    body = f'{station}.{expiry}'
    return f'{body}.{digest(secret, "fuel-station:"+body)}'


def verify(secret, value, now=None):
    if not isinstance(value, str) or len(value)>150:
        raise ValueError('invalid')
    parts = value.split('.')
    if len(parts)!=3 or not HEX.fullmatch(parts[0]) or not parts[1].isdigit() or not HEX.fullmatch(parts[2]):
        raise ValueError('invalid')
    station, expiry, sig = parts
    current = int(time.time() if now is None else now)
    if not current <= int(expiry) <= current+3600 or not hmac.compare_digest(sig,digest(secret,f'fuel-station:{station}.{expiry}')):
        raise ValueError('expired')
    return station


def parse(secret, data):
    station = verify(secret, data.get('station'))
    grade = data.get('grade')
    action = data.get('action')
    cents = data.get('cents')
    version = data.get('version')
    if grade not in GRADES or action not in ('report','confirm') or type(cents) is not int or not 50<=cents<=2000:
        raise ValueError('invalid')
    if version is not None and (not isinstance(version,str) or not VERSION.fullmatch(version)):
        raise ValueError('invalid')
    if action=='confirm' and version is None:
        raise ValueError('invalid')
    return station,grade,action,cents,version


def init(db):
    db.execute('''CREATE TABLE IF NOT EXISTS community_fuel_prices (
        station TEXT NOT NULL, grade TEXT NOT NULL, cents INTEGER NOT NULL,
        version TEXT NOT NULL, observed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY(station,grade))''')
    db.execute('''CREATE TABLE IF NOT EXISTS community_fuel_votes (
        station TEXT NOT NULL, grade TEXT NOT NULL, voter TEXT NOT NULL,
        PRIMARY KEY(station,grade,voter), FOREIGN KEY(station,grade)
        REFERENCES community_fuel_prices(station,grade) ON DELETE CASCADE)''')
    db.execute('CREATE INDEX IF NOT EXISTS community_fuel_expiry ON community_fuel_prices(observed_at)')


def prune(db):
    db.execute("DELETE FROM community_fuel_prices WHERE observed_at <= now()-interval '48 hours'")


def read(db, stations):
    if not stations:return {}
    result={}
    for st,g,c,v,t,n in db.execute('''SELECT p.station,p.grade,p.cents,p.version,p.observed_at,count(v.voter)
        FROM community_fuel_prices p LEFT JOIN community_fuel_votes v USING(station,grade)
        WHERE p.station=ANY(%s) AND p.observed_at>now()-interval '48 hours'
        GROUP BY p.station,p.grade,p.cents,p.version,p.observed_at''',(list(stations),)):
        result.setdefault(st,[]).append(dict(grade=g,cents=c,version=v,observed_at=t.isoformat(),confirmations=max(0,n-1)))
    return result


def submit(db, secret, user, station, grade, action, cents, version):
    # Station/grade-scoped pseudonym: never store the username with a fuel price.
    voter=digest(secret,f'fuel-voter:{station}:{grade}:{user}')
    db.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(station+':'+grade,))
    current=db.execute('''SELECT cents,version,observed_at>now()-interval '48 hours'
        FROM community_fuel_prices WHERE station=%s AND grade=%s FOR UPDATE''',(station,grade)).fetchone()
    if current and not current[2]:
        db.execute('DELETE FROM community_fuel_prices WHERE station=%s AND grade=%s',(station,grade))
        current=None
    # Protect against outdated confirmations or a price changed since the user opened it.
    if (current and version!=current[1]) or (not current and version is not None):
        return 'changed'
    if action=='confirm' and (not current or cents!=current[0]):return 'changed'
    if current and cents==current[0]:
        added=db.execute('''INSERT INTO community_fuel_votes VALUES (%s,%s,%s)
            ON CONFLICT DO NOTHING''',(station,grade,voter)).rowcount
        if not added:return 'duplicate'
        db.execute('UPDATE community_fuel_prices SET observed_at=now() WHERE station=%s AND grade=%s',(station,grade))
    else:
        if current:db.execute('DELETE FROM community_fuel_prices WHERE station=%s AND grade=%s',(station,grade))
        db.execute('INSERT INTO community_fuel_prices(station,grade,cents,version) VALUES (%s,%s,%s,%s)',(station,grade,cents,uuid.uuid4().hex))
        db.execute('INSERT INTO community_fuel_votes VALUES (%s,%s,%s)',(station,grade,voter))
    return 'saved'
