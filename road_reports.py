"""Short-lived Minnesota road reports submitted by signed-in drivers."""

import json
from pathlib import Path

# U.S. Census Bureau 2024 cartographic state boundary, 1:20,000,000, FIPS 27.
MINNESOTA = json.loads(Path(__file__).with_name('minnesota.geojson').read_text())['coordinates'][0]
REPORT_HOURS = {'blowing_snow': 1, 'snow_drift': 2, 'whiteout': 1, 'black_ice': 2, 'icy_intersection': 2, 'untreated_winter': 3, 'loss_traction': 2, 'crash_report': 1, 'ice': 6, 'snow': 6, 'hazard': 4, 'traffic': 2, 'narrow': 4, 'narrow_parking': 4}


def init(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS road_reports (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            username TEXT NOT NULL REFERENCES accounts(username),
            condition TEXT NOT NULL, lat DOUBLE PRECISION NOT NULL, lng DOUBLE PRECISION NOT NULL,
            reported_at TIMESTAMPTZ NOT NULL DEFAULT now(), expires_at TIMESTAMPTZ NOT NULL
        )
    """)
    db.execute('CREATE INDEX IF NOT EXISTS road_reports_author_time ON road_reports (username,reported_at DESC)')
    db.execute('CREATE INDEX IF NOT EXISTS road_reports_expiry ON road_reports (expires_at)')


def in_minnesota(lat, lng):
    inside = False
    x1, y1 = MINNESOTA[-1]
    for x2, y2 in MINNESOTA:
        if (y1 > lat) != (y2 > lat) and lng < (x2-x1)*(lat-y1)/(y2-y1)+x1:
            inside = not inside
        x1, y1 = x2, y2
    return inside


def parse_report(payload):
    condition = payload.get('condition')
    lat, lng = payload.get('lat'), payload.get('lng')
    if not isinstance(condition,str) or condition not in REPORT_HOURS:
        raise ValueError('Choose a road condition.')
    if (type(lat) not in (int,float) or type(lng) not in (int,float)
            or not 43 <= lat <= 50 or not -98 <= lng <= -89
            or not in_minnesota(lat,lng)):
        raise ValueError('Choose a location inside the Minnesota pilot area.')
    return condition,round(lat,4),round(lng,4)


def create(db, user, condition, lat, lng):
    db.execute('SELECT username FROM accounts WHERE username=%s FOR UPDATE', (user,))
    count, recent = db.execute("""
        SELECT count(*), coalesce(bool_or(reported_at > now() - interval '5 minutes'),false)
        FROM road_reports WHERE username=%s AND reported_at > now() - interval '24 hours'
    """, (user,)).fetchone()
    if recent or count >= 5:
        return False
    db.execute("DELETE FROM road_reports WHERE expires_at < now() - interval '24 hours'")
    db.execute("""
        INSERT INTO road_reports (username,condition,lat,lng,expires_at)
        VALUES (%s,%s,%s,%s,now() + %s * interval '1 hour')
    """, (user,condition,lat,lng,REPORT_HOURS[condition]))
    return True


def recent(db):
    records = db.execute("""
        SELECT id,condition,lat,lng,reported_at,expires_at FROM road_reports
        WHERE expires_at > now() ORDER BY reported_at DESC,id DESC LIMIT 500
    """)
    return [
        dict(id=id_,condition=condition,lat=lat,lng=lng,
             reported_at=reported.isoformat(),expires_at=expires.isoformat())
        for id_,condition,lat,lng,reported,expires in records
    ]
