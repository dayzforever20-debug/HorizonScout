"""Saved vehicle dimensions and shared truck routing limits."""

from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

TRUCK_MODES = {'trailer', 'delivery', 'winter', 'cargo_van', 'box_truck', 'step_van', 'electric_van', 'electric_box_truck', 'rv_a', 'rv_b', 'rv_c', 'rv_super_c', 'rv_tow', 'rental_small', 'rental_medium', 'rental_large', 'rental_tow'}
MAX_PROFILES = 8
RIG_BOUNDS = {
    'length_ft': (10, 100, 0.3048),
    'height_ft': (4, 20, 0.3048),
    'width_ft': (3, 20, 0.3048),
    'weight_lb': (500, 150000, 0.00045359237)
}


def parse_rig(rig):
    if not isinstance(rig, dict) or rig.keys() != RIG_BOUNDS.keys():
        raise ValueError('Enter length, height, width and loaded weight.')
    for dimension, (low, high, _) in RIG_BOUNDS.items():
        value = rig[dimension]
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError('Enter vehicle dimensions within the displayed limits.')
    return rig


def provider_restrictions(rig):
    return {
        name.split('_')[0]: rig[name] * factor
        for name, (_, _, factor) in RIG_BOUNDS.items()
    }


def route_configuration(payload):
    """Require an explicit mode; never infer a car from missing measurements."""
    if not isinstance(payload, dict):
        raise ValueError('Choose your actual vehicle before routing.')
    mode = payload.get('vehicle_mode')
    if not isinstance(mode, str) or mode not in (TRUCK_MODES | {'car'}):
        raise ValueError('Choose your actual vehicle before routing.')
    if mode == 'car':
        if 'rig' in payload:
            raise ValueError('Car mode cannot include a truck or trailer rig.')
        return 'driving-car', None
    rig = parse_rig(payload.get('rig'))
    return 'driving-hgv', {
        'vehicle_type': 'hgv',
        'profile_params': {'restrictions': provider_restrictions(rig)}
    }


def init(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS vehicle_profiles (
            id UUID PRIMARY KEY, username TEXT NOT NULL REFERENCES accounts(username),
            name TEXT NOT NULL, name_key TEXT NOT NULL, mode TEXT NOT NULL, rig JSONB NOT NULL,
            UNIQUE (username, name_key)
        )
    """)


def list_for_account(db, username):
    rows = db.execute(
        'SELECT id,name,mode,rig FROM vehicle_profiles WHERE username=%s ORDER BY name_key',
        (username,)
    )
    return [dict(id=str(id_), name=name, mode=mode if mode in TRUCK_MODES else 'trailer', rig=rig)
            for id_, name, mode, rig in rows]


def profile_id(value):
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError('Choose a saved vehicle profile.')
    return UUID(value)


def save(db, username, payload):
    action = payload.get('action')
    if action == 'delete':
        id_ = profile_id(payload.get('id'))
        changed = db.execute(
            'DELETE FROM vehicle_profiles WHERE username=%s AND id=%s',(username,id_)
        ).rowcount
        return (200, {}) if changed else (404, {'error':'Saved vehicle profile not found.'})
    if action not in ('create','update'):
        raise ValueError('Choose a profile action.')
    name = payload.get('name')
    if not isinstance(name, str):
        raise ValueError('Enter a profile name from 2 to 48 characters.')
    name = name.strip()
    if not 2 <= len(name) <= 48 or not name.isprintable():
        raise ValueError('Enter a profile name from 2 to 48 characters.')
    mode = payload.get('mode')
    if not isinstance(mode, str) or mode not in TRUCK_MODES:
        raise ValueError('Choose a supported vehicle type.')
    rig = Jsonb(parse_rig(payload.get('rig')))
    if action == 'update':
        id_ = profile_id(payload.get('id'))
        changed = db.execute("""
            UPDATE vehicle_profiles SET name=%s,name_key=%s,mode=%s,rig=%s
            WHERE username=%s AND id=%s
        """, (name,name.casefold(),mode,rig,username,id_)).rowcount
        return (200, {'id':str(id_)}) if changed else (404, {'error':'Saved vehicle profile not found.'})
    db.execute('SELECT username FROM accounts WHERE username=%s FOR UPDATE',(username,))
    count = db.execute('SELECT count(*) FROM vehicle_profiles WHERE username=%s',(username,)).fetchone()[0]
    if count >= MAX_PROFILES:
        return 409, {'error':f'You can store up to {MAX_PROFILES} vehicles.'}
    id_ = uuid4()
    db.execute("""
        INSERT INTO vehicle_profiles (id,username,name,name_key,mode,rig) VALUES (%s,%s,%s,%s,%s,%s)
    """, (id_,username,name,name.casefold(),mode,rig))
    return 201, {'id':str(id_)}
