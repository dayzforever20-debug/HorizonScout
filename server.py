"""HorizonScout invite-only feedback pilot using PostgreSQL on Neon."""
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, urlencode
from urllib.request import urlopen
from urllib.error import HTTPError
from datetime import datetime, timezone
import json, os, csv, io, hmac, threading, time
import psycopg

ROOT = Path(__file__).resolve().parent
DATABASE_URL = os.environ.get('DATABASE_URL', '')
CODE = os.getenv('PILOT_CODE', '')
ADMIN = os.getenv('ADMIN_KEY', '')
HERE = os.getenv('HERE_API_KEY', '')
ENABLE = False  # Maps are not included in this pilot UI.
FIELDS = ['id', 'session', 'time', 'trailer', 'task', 'kind', 'rating', 'note']
if len(CODE) < 12 or len(ADMIN) < 24 or CODE == ADMIN:
    raise SystemExit('Set distinct PILOT_CODE (12+ characters) and ADMIN_KEY (24+ characters).')
if not DATABASE_URL.startswith(('postgresql://', 'postgres://')):
    raise SystemExit('Set DATABASE_URL to the Neon PostgreSQL connection URI.')

def connect():
    return psycopg.connect(DATABASE_URL, connect_timeout=10, sslmode='require')

def init_db():
    with connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS feedback (id TEXT PRIMARY KEY, received TEXT NOT NULL, payload TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS quota (day TEXT PRIMARY KEY, calls INTEGER NOT NULL)')

lock = threading.Lock()
limits = {}

def allow(bucket, limit, period=60):
    now = time.monotonic()
    with lock:
        a = [t for t in limits.get(bucket, []) if now-t < period]
        limits[bucket] = a
        if len(a) >= limit:
            return False
        a.append(now)
        return True

def quota():
    with connect() as db:
        day = datetime.now(timezone.utc).date().isoformat()
        db.execute('INSERT INTO quota VALUES (%s,0) ON CONFLICT (day) DO NOTHING', (day,))
        n = db.execute('UPDATE quota SET calls=calls+1 WHERE day=%s AND calls<100', (day,)).rowcount
        return bool(n)

def rows():
    with connect() as db:
        return [dict(json.loads(p), received=t) for t,p in db.execute('SELECT received,payload FROM feedback ORDER BY received DESC')]

def cell(v):
    v = str(v or '')
    return "'"+v if v.lstrip().startswith(('=','+','-','@')) or v.startswith(('\t','\r')) else v

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass  # Avoid logging private information.

    def send_data(self,data,status=200,mime='application/json; charset=utf-8',download=None):
        if isinstance(data,str):
            data=data.encode()
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')

        self.send_header('Referrer-Policy','strict-origin-when-cross-origin')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Permissions-Policy','geolocation=(self), camera=(), microphone=()')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline' https://unpkg.com/leaflet@1.9.4/; style-src 'self' 'unsafe-inline' https://unpkg.com/leaflet@1.9.4/; img-src 'self' data: blob: https://tile.openstreetmap.org https://unpkg.com/leaflet@1.9.4/; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

        if download:
            self.send_header('Content-Disposition',f'attachment; filename="{download}"')
        self.end_headers()
        self.wfile.write(data)

    def auth(self,header,secret):
        return hmac.compare_digest(self.headers.get(header,'').encode(),secret.encode())

    def read_json(self):
        n=int(self.headers.get('Content-Length','0'))
        if not 0<n<=8192:
            raise ValueError()
        p=json.loads(self.rfile.read(n))
        if not isinstance(p,dict):
            raise ValueError()
        return p

    def do_GET(self):
        path=urlparse(self.path).path
        pages={'/':'index.html','/dashboard':'dashboard.html','/privacy':'privacy.html'}
        if path in pages:
            return self.send_data((ROOT/pages[path]).read_bytes(),mime='text/html; charset=utf-8')
        if path=='/health':
            return self.send_data('{"ok":true}')
        if path=='/api/maps/status':
            enabled=ENABLE and self.auth('X-Pilot-Code',CODE)
            return self.send_data('{"enabled":true}' if enabled else '{}',200 if enabled else 403)
        if path in ('/api/results','/api/export'):
            if not self.auth('X-Admin-Key',ADMIN):
                return self.send_data('{}',403)
            try:
                data=rows()
            except psycopg.Error:
                return self.send_data('{}',503)
            if path.endswith('results'):
                return self.send_data(json.dumps(data))
            f=io.StringIO()
            w=csv.DictWriter(f,fieldnames=['received']+FIELDS)
            w.writeheader()
            w.writerows({k:cell(r.get(k)) for k in w.fieldnames} for r in data)
            return self.send_data('\ufeff'+f.getvalue(),mime='text/csv; charset=utf-8',download='HorizonScout-feedback.csv')
        return self.send_data('{}',404)

    def do_POST(self):
        path=urlparse(self.path).path
        if path not in ('/api/feedback','/api/maps/geocode','/api/maps/route'):
            return self.send_data('{}',404)
        if not self.auth('X-Pilot-Code',CODE):
            return self.send_data('{}',403)
        if not allow('feedback' if path=='/api/feedback' else 'maps',120 if path=='/api/feedback' else 20):
            return self.send_data('{}',429)
        try:
            p=self.read_json()
            if path=='/api/feedback':
                p={k:p[k] for k in FIELDS}
                if any(not isinstance(p[k],str) or len(p[k])>(1000 if k=='note' else 160) for k in FIELDS) or not p['note'].strip() or not p['id'] or not p['session'] or p['rating'] not in ('','1','2','3','4','5'):
                    raise ValueError()
                datetime.fromisoformat(p['time'].replace('Z','+00:00'))
                with connect() as db:
                    db.execute('INSERT INTO feedback VALUES (%s,%s,%s) ON CONFLICT (id) DO NOTHING',(p['id'],datetime.now(timezone.utc).isoformat(),json.dumps(p)))
                return self.send_data('{"received":true}')
            
            if path.endswith('geocode'):
                if not isinstance(p.get('q'), str) or not 1 <= len(p['q']) <= 200:
                    raise ValueError()

                key = os.getenv('ORS_API_KEY', '')
                if not key:
                    return self.send_data('{}', 503)

                if not quota():
                    return self.send_data('{}', 429)

                url = 'https://api.heigit.org/pelias/v1/search'
                params = {
                    'api_key': key,
                    'text': p['q'],
                    'size': 5
                }

                with urlopen(url + '?' + urlencode(params), timeout=15) as r:
                    body = r.read(4_000_001)
                    if len(body) > 4_000_000:
                        raise ValueError()

                results = json.loads(body)
                items = []

                for feature in results.get('features', []):
                    coords = feature['geometry']['coordinates']
                    items.append({
                        'title': feature['properties'].get('label', ''),
                        'position': {
                            'lat': coords[1],
                            'lng': coords[0]
                        }
                    })

                return self.send_data(json.dumps({'items': items}))

            if path == '/api/maps/route':
                from urllib.request import Request

                key = os.getenv('ORS_API_KEY', '')
                if not key:
                    return self.send_data('{}', 503)

                fields = {'origin', 'destination'}
                if set(p) not in (fields, fields | {'rig'}):
                    raise ValueError()

                profile = 'driving-car'
                options = None
                if 'rig' in p:
                    rig = p['rig']
                    bounds = {
                        'length_ft': (10, 100, 0.3048),
                        'height_ft': (4, 20, 0.3048),
                        'width_ft': (3, 20, 0.3048),
                        'weight_lb': (500, 150000, 0.00045359237)
                    }
                    if not isinstance(rig, dict) or set(rig) != set(bounds):
                        raise ValueError()
                    restrictions = {}
                    for name, (low, high, factor) in bounds.items():
                        value = rig[name]
                        if type(value) not in (int, float) or not low <= value <= high:
                            raise ValueError()
                        restrictions[name.split('_')[0]] = value * factor
                    profile = 'driving-hgv'
                    options = {
                        'vehicle_type': 'hgv',
                        'profile_params': {'restrictions': restrictions}
                    }

                coordinates = []

                for field in ('origin', 'destination'):
                    if not isinstance(p[field], str):
                        raise ValueError()

                    lat, lng = map(float, p[field].split(','))

                    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                        raise ValueError()

                    coordinates.append([lng, lat])

                if not quota():
                    return self.send_data('{}', 429)

                url = f'https://api.heigit.org/openrouteservice/v2/directions/{profile}/geojson'

                payload = {
                    'coordinates': coordinates,
                    'instructions': True
                }
                if options is not None:
                    payload['options'] = options

                request = Request(
                    url,
                    data=json.dumps(payload).encode('utf-8'),
                    headers={
                        'Authorization': key,
                        'Content-Type': 'application/json'
                    },
                    method='POST'
                )

                with urlopen(request, timeout=20) as r:
                    body = r.read(4_000_001)

                    if len(body) > 4_000_000:
                        raise ValueError()

                return self.send_data(body)

            return self.send_data('{}', 404)

        except (ValueError,KeyError,TypeError,UnicodeError):
            return self.send_data('{}',400)
        except psycopg.Error:
            return self.send_data('{}',503)
       
        except (OSError, HTTPError) as e:
            print(f"Mapping error: {type(e).__name__}, status: {getattr(e, 'code', 'unknown')}", flush=True)
            return self.send_data('{}',502)


if __name__=='__main__':
    try:
        init_db()
    except psycopg.Error:
        raise SystemExit('Database initialization failed. Check the Neon DATABASE_URL and connectivity.') from None
    port=int(os.getenv('PORT','8765'))
    print(f'HorizonScout beta listening on port {port}',flush=True)
    ThreadingHTTPServer(('0.0.0.0',port),Handler).serve_forever()