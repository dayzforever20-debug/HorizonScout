"""First fleet preview: a single private company per approved manager; no GPS collection."""
from uuid import uuid4
import re

KINDS = ('Truck', 'Trailer', 'Van', 'Other')


def init(db):
    db.execute('''CREATE TABLE IF NOT EXISTS fleet_companies (
        id TEXT PRIMARY KEY, manager TEXT NOT NULL UNIQUE REFERENCES accounts(username),
        name TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 100),
        created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
    db.execute('''CREATE TABLE IF NOT EXISTS fleet_vehicles (
        id TEXT PRIMARY KEY, company_id TEXT NOT NULL REFERENCES fleet_companies(id) ON DELETE CASCADE,
        unit TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('Truck','Trailer','Van','Other')),
        created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(company_id, unit))''')


def clean(value, limit, label):
    if not isinstance(value, str):
        raise ValueError(label + ' is required.')
    value = value.strip()
    if not value or len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError(f'{label} must contain 1 to {limit} printable characters.')
    return value


def status(db, user):
    row = db.execute('SELECT id, name FROM fleet_companies WHERE manager=%s', (user,)).fetchone()
    if not row:
        return {'company': None, 'vehicles': []}
    vehicles = db.execute('''SELECT v.id, v.unit, v.kind FROM fleet_vehicles v
        JOIN fleet_companies c ON c.id=v.company_id WHERE c.manager=%s ORDER BY v.unit''', (user,)).fetchall()
    return {'company': {'id': row[0], 'name': row[1]},
            'vehicles': [{'id': v[0], 'unit': v[1], 'kind': v[2]} for v in vehicles]}


def create_company(db, user, payload):
    if set(payload) != {'name'}:
        raise ValueError('Supply only a company name.')
    name = clean(payload['name'], 100, 'Company name')
    row = db.execute('''INSERT INTO fleet_companies(id, manager, name) VALUES (%s,%s,%s)
        ON CONFLICT(manager) DO NOTHING RETURNING id''', (str(uuid4()), user, name)).fetchone()
    return (201, status(db, user)) if row else (409, {'error': 'Your account already has a company.'})


def create_vehicle(db, user, payload):
    if set(payload) != {'unit', 'kind'}:
        raise ValueError('Supply only a vehicle unit and type.')
    unit = clean(payload['unit'], 40, 'Unit identifier').upper()
    if len(unit) > 40 or not re.fullmatch(r'[A-Z0-9][A-Z0-9 ._-]*', unit):
        raise ValueError('Use letters, numbers, spaces, periods, underscores or hyphens for the unit.')
    kind = payload['kind']
    if kind not in KINDS:
        raise ValueError('Choose a valid vehicle type.')
    # A client never supplies company_id. Every write derives it from the signed-in manager.
    row = db.execute('''INSERT INTO fleet_vehicles(id, company_id, unit, kind)
        SELECT %s, id, %s, %s FROM fleet_companies WHERE manager=%s
        ON CONFLICT(company_id, unit) DO NOTHING RETURNING id''', (str(uuid4()), unit, kind, user)).fetchone()
    if not row:
        return 409, {'error': 'Create your company first, or choose a different unit identifier.'}
    return 201, status(db, user)
