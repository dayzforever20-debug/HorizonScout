"""HorizonScout invite-only feedback pilot using PostgreSQL on Neon."""
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, urlencode
from urllib.request import urlopen
from urllib.error import HTTPError
from datetime import datetime, timezone
import json, os, csv, io, hmac, ipaddress, threading, time, base64
from contextlib import nullcontext
import psycopg
import accounts
import road_reports
import vehicle_profiles
import work_zones
import fleet
import ev_charging
import places
import fuel_prices
import place_review
import beta_management
import deployment_guard
import account_deletion
import owner_mfa
import owner_audit

ROOT = Path(__file__).resolve().parent
DATABASE_URL = os.environ.get('DATABASE_URL', '')
CODE = os.getenv('PILOT_CODE', '')
ADMIN = os.getenv('ADMIN_KEY', '')
HERE = os.getenv('HERE_API_KEY', '')
MAPS_KEY = os.getenv('ORS_API_KEY','').strip()
MAPS_UNAVAILABLE = '{"error":"Live mapping is not configured on this server."}'
MAX_GEOCODER_BYTES = 4_000_000
FREE_TIER = os.getenv('HORIZONSCOUT_FREE_TIER') == '1'
FLEET_PREVIEW = os.getenv('HORIZONSCOUT_FLEET_PREVIEW') == '1'
OWNER_USERNAME = os.getenv('HORIZONSCOUT_OWNER_USERNAME', '').strip().lower()
BETA_MANAGEMENT = FREE_TIER and bool(OWNER_USERNAME)
OWNER_TOTP_SEED = os.getenv('HORIZONSCOUT_OWNER_TOTP_SEED','')
STAGING = os.getenv('HORIZONSCOUT_ENVIRONMENT') == 'staging'
STAGING_ACCESS_KEY = os.getenv('HORIZONSCOUT_STAGING_ACCESS_KEY','')
if STAGING and (len(STAGING_ACCESS_KEY)<32 or STAGING_ACCESS_KEY in (CODE,ADMIN)):
    raise SystemExit('Set an independent staging access key of at least 32 characters.')
DELETION_PREVIEW = (FREE_TIER and os.getenv('HORIZONSCOUT_ENVIRONMENT') == 'staging'
                    and os.getenv('HORIZONSCOUT_DELETION_PREVIEW') == '1')
BETA_TESTERS = frozenset(name.strip().lower() for name in
    os.getenv('HORIZONSCOUT_BETA_TESTERS', '').split(',')
    if accounts.ACCOUNT_NAME.fullmatch(name.strip()))

def is_owner(username):
    return bool(username and OWNER_USERNAME and username == OWNER_USERNAME)

def is_beta_tester(username, db=None):
    if not username or is_owner(username):
        return False
    if BETA_MANAGEMENT and db is not None:
        return beta_management.enabled(db,username,BETA_TESTERS)
    return username in BETA_TESTERS


def has_full_access(username, db=None):
    return is_owner(username) or is_beta_tester(username,db)


PROFILE_PREVIEW = FREE_TIER and os.getenv('HORIZONSCOUT_PROFILE_PREVIEW') == '1'
TRUSTED_PROXIES = tuple(ipaddress.ip_network(item.strip()) for item in
                        os.getenv('HORIZONSCOUT_TRUSTED_PROXIES','').split(',') if item.strip())
FIELDS = ['id', 'session', 'time', 'trailer', 'task', 'kind', 'rating', 'note']
if len(CODE) < 12 or len(ADMIN) < 24 or CODE == ADMIN:
    raise SystemExit('Set distinct PILOT_CODE (12+ characters) and ADMIN_KEY (24+ characters).')
if not DATABASE_URL.startswith(('postgresql://', 'postgres://')):
    raise SystemExit('Set DATABASE_URL to the Neon PostgreSQL connection URI.')

def connect():
    return psycopg.connect(**deployment_guard.connection_options(DATABASE_URL, os.environ))

def init_db():
    with connect() as db:
        deployment_guard.verify_identity(db, os.environ.get('HORIZONSCOUT_ENVIRONMENT'))
        db.execute('CREATE TABLE IF NOT EXISTS feedback (id TEXT PRIMARY KEY, received TEXT NOT NULL, payload TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS quota (day TEXT PRIMARY KEY, calls INTEGER NOT NULL)')
        if FREE_TIER:
            accounts.init(db)
            if OWNER_USERNAME:
                owner_mfa.init(db)
                owner_audit.init(db)
            if DELETION_PREVIEW:
                account_deletion.init(db)
            road_reports.init(db)
            place_review.init(db)
            fuel_prices.init(db)
            fuel_prices.prune(db)
            if BETA_MANAGEMENT:
                beta_management.init(db)
            if FLEET_PREVIEW:
                fleet.init(db)
        if FREE_TIER and (PROFILE_PREVIEW or OWNER_USERNAME or BETA_TESTERS):
            vehicle_profiles.init(db)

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

def geocode_items(body):
    if len(body) > MAX_GEOCODER_BYTES:
        return None
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data,dict) or not isinstance(data.get('features'),list):
        return None

    items = []
    for feature in data['features']:
        if not isinstance(feature,dict):
            continue
        geometry, properties = feature.get('geometry'), feature.get('properties')
        if not isinstance(geometry,dict) or not isinstance(properties,dict):
            continue
        coords, label = geometry.get('coordinates'), properties.get('label')
        label = label.strip() if isinstance(label,str) else ''
        if (geometry.get('type') != 'Point' or not isinstance(coords,list) or len(coords) < 2
                or not label or not label.isprintable()):
            continue
        lng, lat = coords[:2]
        if (type(lng) not in (int,float) or not -180 <= lng <= 180
                or type(lat) not in (int,float) or not -90 <= lat <= 90):
            continue
        items.append({'title':label,'position':{'lat':lat,'lng':lng}})
    return items if items or not data['features'] else None


def valid_route_response(body):
    try:
        feature = json.loads(body)['features'][0]
        summary = feature['properties']['summary']
        geometry = feature['geometry']
        route_type = geometry['type']
        coordinates = geometry['coordinates']
        if route_type == 'LineString':
            lines = [coordinates]
        elif route_type == 'MultiLineString':
            lines = coordinates
        else:
            return False
        return (
            all(type(summary[key]) in (int,float) and 0 <= summary[key] < float('inf')
                for key in ('distance','duration'))
            and isinstance(lines,list) and bool(lines)
            and all(isinstance(line,list) and len(line) >= 2 and all(
                isinstance(point,list) and len(point) >= 2
                and type(point[0]) in (int,float) and -180 <= point[0] <= 180
                and type(point[1]) in (int,float) and -90 <= point[1] <= 90
                for point in line
            ) for line in lines)
        )
    except (ValueError, KeyError, TypeError, IndexError):
        return False


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass  # Avoid logging private information.

    def send_data(self,data,status=200,mime='application/json; charset=utf-8',download=None,headers=()):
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
        for name, value in headers:
            self.send_header(name,value)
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

    def account_token(self):
        return accounts.get_token(self.headers.get('Cookie',''))

    def owner_authorized(self,db,user):
        return (is_owner(user) and self.auth('X-Admin-Key',ADMIN)
                and owner_mfa.granted(db,self.account_token(),user,OWNER_USERNAME,OWNER_TOTP_SEED))

    def owner_security(self):
        if not FREE_TIER or not OWNER_USERNAME:
            return self.send_data('{}',404)
        if (self.headers.get_content_type() != 'application/json'
                or self.headers.get('Sec-Fetch-Site') != 'same-origin'):
            return self.send_data('{}',403)
        if not self.auth('X-Admin-Key',ADMIN):
            return self.send_data('{}',403)
        if not owner_mfa.seed_tag(OWNER_TOTP_SEED):
            return self.send_data('{"error":"Owner verification is not configured."}',503)
        try:
            payload=self.read_json()
            with connect() as db:
                token=self.account_token()
                user=accounts.session_user(db,token)
                if not is_owner(user):
                    return self.send_data('{}',403)
                if payload == {'action':'lock'}:
                    owner_mfa.revoke(db,token)
                    owner_audit.record(db,'owner_revoke','completed')
                    verified=False
                elif set(payload)=={'code'}:
                    verified=owner_mfa.verify(db,token,user,OWNER_USERNAME,OWNER_TOTP_SEED,payload['code'])
                    owner_audit.record(db,'owner_verify','allowed' if verified else 'denied')
                else:
                    return self.send_data('{}',400)
            if payload == {'action':'lock'}:
                return self.send_data('{"locked":true}')
            return self.send_data(json.dumps({'verified':verified,'expires_in_seconds':600 if verified else 0}),200 if verified else 403)
        except (ValueError,TypeError,RecursionError):
            return self.send_data('{}',400)
        except (psycopg.Error,ImportError):
            return self.send_data('{"error":"Owner verification unavailable."}',503)

    def account_status(self):
        if not FREE_TIER:
            return self.send_data('{"enabled":false}')
        try:
            with connect() as db:
                user = accounts.session_user(db,self.account_token())
                result = {'enabled':True,'username':user,'limit':accounts.FREE_ROUTES}
                if user:
                    result['owner'] = is_owner(user)
                    result['beta_tester'] = is_beta_tester(user,db)
                    full_access = result['owner'] or result['beta_tester']
                    result['beta_program'] = BETA_MANAGEMENT and full_access
                    result['fleet_preview'] = FLEET_PREVIEW and full_access
                    if full_access:
                        result['limit'] = None
                        result['remaining'] = None
                    else:
                        result['remaining'] = accounts.remaining(db,user)
                    result['vehicle_profiles'] = PROFILE_PREVIEW or full_access
            return self.send_data(json.dumps(result))
        except psycopg.Error:
            return self.send_data('{}',503)

    def update_account(self,path):
        if not FREE_TIER:
            return self.send_data('{}',404)
        if self.headers.get_content_type() != 'application/json':
            return self.send_data('{}',415)
        if self.headers.get('Sec-Fetch-Site') == 'cross-site':
            return self.send_data('{}',403)
        network = accounts.network_address(
            self.client_address[0], ','.join(self.headers.get_all('X-Forwarded-For',[])), TRUSTED_PROXIES
        )
        if path != '/api/account/logout' and (
            not allow('account-auth',30) or not allow('account-auth:'+network,8)
        ):
            return self.send_data('{"error":"Too many attempts. Try again in a minute."}',429)
        try:
            if path == '/api/account/logout':
                with connect() as db:
                    accounts.revoke(db,self.account_token())
                return self.send_data('{}',headers=(('Set-Cookie',accounts.cookie_header()),))
            payload = self.read_json()
            if path == '/api/account/recovery-code':
                password = payload.get('password')
                if not isinstance(password,str) or not 1 <= len(password) <= 128:
                    raise ValueError('Enter your current password.')
                with connect() as db:
                    user = accounts.session_user(db,self.account_token())
                    recovery = accounts.replace_recovery_code(db,user,password) if user else None
                if not recovery:
                    return self.send_data('{"error":"Sign in and enter your current password."}',401)
                return self.send_data(json.dumps({'recovery_code':recovery}))
            if path == '/api/account/reset':
                user,password = accounts.credentials(payload,True)
                with connect() as db:
                    recovery = accounts.reset_password(db,user,payload.get('recovery_code'),password)
                if not recovery:
                    return self.send_data('{"error":"Incorrect username or recovery code."}',401)
                return self.send_data(json.dumps({'recovery_code':recovery}),
                                      headers=(('Set-Cookie',accounts.cookie_header()),))
            creating = path == '/api/account/register'
            user,password = accounts.credentials(payload,creating)
            if creating and has_full_access(user):
                return self.send_data('{"error":"That username is unavailable."}',409)
            with connect() as db:
                if creating and not accounts.reserve_signup(db,network,ADMIN):
                    return self.send_data('{"error":"This network has reached its daily signup limit. Sign in or try again tomorrow (UTC)."}',429)
                result = accounts.authenticate(db,user,password,creating)
                if result:
                    accounts.revoke(db,self.account_token())
                elif creating:
                    db.rollback()
            if not result:
                message = 'That username is unavailable.' if creating else 'Incorrect username or password.'
                return self.send_data(json.dumps({'error':message}),409 if creating else 401)
            token,recovery = result
            return self.send_data(json.dumps({'recovery_code':recovery} if recovery else {}),
                                  headers=(('Set-Cookie',accounts.cookie_header(token)),))
        except ValueError as error:
            return self.send_data(json.dumps({'error':str(error)}),400)
        except psycopg.Error:
            return self.send_data('{}',503)

    def deletion_request(self, write=False):
        if not DELETION_PREVIEW:
            return self.send_data('{}',404)
        if write and (self.headers.get_content_type() != 'application/json'
                      or self.headers.get('Sec-Fetch-Site') != 'same-origin'):
            return self.send_data('{}',403)
        try:
            with connect() as db:
                token = self.account_token()
                user = accounts.session_user(db, token)
                if not user:
                    return self.send_data('{"error":"Sign in first."}',401)
                if not allow('deletion-global',30) or not allow('deletion-user:'+user,5):
                    return self.send_data('{"error":"Please wait before trying again."}',429)
                if write:
                    status, body = account_deletion.request(db,token,self.read_json(),OWNER_USERNAME)
                else:
                    status, body = 200, account_deletion.status(db,user)
            return self.send_data(json.dumps(body),status)
        except (ValueError, TypeError, RecursionError) as error:
            return self.send_data(json.dumps({'error':'Invalid deletion request.'}),400)
        except psycopg.Error:
            return self.send_data('{"error":"Deletion service temporarily unavailable."}',503)

    def vehicle_profile_request(self,write=False):
        if not FREE_TIER or not (PROFILE_PREVIEW or OWNER_USERNAME or BETA_TESTERS):
            return self.send_data('{}',404)
        if write and (self.headers.get_content_type() != 'application/json'
                      or self.headers.get('Sec-Fetch-Site') == 'cross-site'):
            return self.send_data('{}',403)
        try:
            with connect() as db:
                user = accounts.session_user(db,self.account_token())
                if not user:
                    return self.send_data('{"error":"Sign in to manage your vehicles."}',401)
                if not (PROFILE_PREVIEW or has_full_access(user,db)):
                    return self.send_data('{}',404)
                if write:
                    if not allow('vehicle-profiles:'+user,20):
                        return self.send_data('{"error":"Please wait before making more profile changes."}',429)
                    status,body = vehicle_profiles.save(db,user,self.read_json())
                else:
                    status,body = 200,{'profiles':vehicle_profiles.list_for_account(db,user)}
            return self.send_data(json.dumps(body),status)
        except psycopg.errors.UniqueViolation:
            return self.send_data('{"error":"A vehicle with that name already exists."}',409)
        except ValueError as error:
            return self.send_data(json.dumps({'error':str(error)}),400)
        except psycopg.Error:
            return self.send_data('{}',503)

    def fleet_request(self, action=None):
        if not FREE_TIER or not FLEET_PREVIEW:
            return self.send_data('{}',404)
        if action and self.headers.get_content_type() != 'application/json':
            return self.send_data('{}',415)
        if action and self.headers.get('Sec-Fetch-Site') == 'cross-site':
            return self.send_data('{}',403)
        try:
            with connect() as db:
                user = accounts.session_user(db,self.account_token())
                if not user:
                    return self.send_data('{"error":"Sign in to use the fleet preview."}',401)
                if not has_full_access(user,db):
                    return self.send_data('{"error":"Fleet preview is invite-only."}',403)
                if not allow('fleet:'+user,30):
                    return self.send_data('{"error":"Please try again shortly."}',429)
                if action == 'company':
                    status,body = fleet.create_company(db,user,self.read_json())
                elif action == 'vehicle':
                    status,body = fleet.create_vehicle(db,user,self.read_json())
                else:
                    status,body = 200,fleet.status(db,user)
            return self.send_data(json.dumps(body),status)
        except ValueError as error:
            return self.send_data(json.dumps({'error':str(error) or 'Invalid request.'}),400)
        except psycopg.Error:
            return self.send_data('{"error":"Fleet service temporarily unavailable."}',503)

    def beta_request(self,action,write=False):
        if not FREE_TIER or not BETA_MANAGEMENT:
            return self.send_data('{}',404)
        if write and (self.headers.get_content_type() != 'application/json'
                      or self.headers.get('Sec-Fetch-Site') == 'cross-site'):
            return self.send_data('{}',403)
        try:
            with connect() as db:
                user = accounts.session_user(db,self.account_token())
                if not user:
                    return self.send_data('{"error":"Sign in first."}',401)
                if action in ('members','manage') and not self.owner_authorized(db,user):
                    return self.send_data('{"error":"Owner session, administrator key and recent authenticator verification required."}',403)
                if not allow('beta-management:'+user,30):
                    return self.send_data('{"error":"Please try again shortly."}',429)
                if action == 'members':
                    owner_audit.record(db,'beta_members_read','allowed')
                    status,body = 200,{'members':beta_management.list_members(db,BETA_TESTERS,OWNER_USERNAME),
                                       'feedback':beta_management.recent_feedback(db)}
                elif action == 'manage':
                    status,body = beta_management.manage(db,self.read_json(),OWNER_USERNAME)
                    owner_audit.record(db,'beta_access_change','completed' if status==200 else 'rejected')
                elif is_owner(user):
                    return self.send_data('{"error":"Use the owner dashboard."}',403)
                elif action == 'self':
                    status,body = 200,beta_management.own_status(db,user,BETA_TESTERS)
                elif action == 'consent':
                    status,body = beta_management.consent(db,user,self.read_json(),BETA_TESTERS)
                elif action == 'feedback':
                    if not allow('beta-feedback:'+user,5,3600):
                        return self.send_data('{"error":"Feedback limit reached. Try again later."}',429)
                    status,body = beta_management.feedback(db,user,self.read_json(),BETA_TESTERS)
                elif action == 'delete-feedback':
                    if self.read_json() != {}:
                        raise ValueError('Invalid request.')
                    status,body = beta_management.delete_feedback(db,user)
                else:
                    return self.send_data('{}',404)
            return self.send_data(json.dumps(body),status)
        except ValueError as error:
            return self.send_data(json.dumps({'error':str(error) or 'Invalid request.'}),400)
        except psycopg.Error:
            return self.send_data('{"error":"Beta management temporarily unavailable."}',503)

    def staging_allowed(self,path,write=False):
        if not STAGING or (not write and path in ('/health','/ready')):
            return True
        expected = b'Basic '+base64.b64encode(('staging:'+STAGING_ACCESS_KEY).encode('utf-8'))
        if len(STAGING_ACCESS_KEY)>=32 and hmac.compare_digest(self.headers.get('Authorization','').encode('utf-8'),expected):
            return True
        self.send_data('{"error":"Private synthetic testing environment."}',401,
                       headers=(('WWW-Authenticate','Basic realm="HorizonScout staging"'),))
        return False

    def do_GET(self):
        path=urlparse(self.path).path
        if not self.staging_allowed(path):
            return
        pages={'/':'index.html','/dashboard':'dashboard.html','/privacy':'privacy.html',
               '/camera-transparency':'camera-transparency.html'}
        if FREE_TIER and FLEET_PREVIEW:
            pages['/fleet']='fleet.html'
        if BETA_MANAGEMENT:
            pages['/beta-testers']='beta-testers.html'
        if FREE_TIER and OWNER_USERNAME:
            pages['/place-review']='place-review.html'
        if FREE_TIER and OWNER_USERNAME:
            pages['/owner-security']='owner-security.html'
        if DELETION_PREVIEW:
            pages['/account-deletion']='account-deletion.html'
        if path == '/api/account/deletion-request':
            return self.deletion_request()
        if path == '/api/place-suggestions/review':
            return self.place_review_request('list')
        if path in ('/api/beta/members','/api/beta/self'):
            return self.beta_request(path.rsplit('/',1)[-1])
        if path=='/api/fleet':
            return self.fleet_request()
        if path == '/languages.js':
            return self.send_data((ROOT/'languages.js').read_bytes(),mime='application/javascript; charset=utf-8')
        if path in pages:
            return self.send_data((ROOT/pages[path]).read_bytes(),mime='text/html; charset=utf-8')
        if path=='/api/vehicle-profiles':
            return self.vehicle_profile_request()
        if path=='/api/account':
            return self.account_status()
        if path=='/api/road-reports':
            if not FREE_TIER:
                return self.send_data('{}',404)
            try:
                with connect() as db:
                    reports = road_reports.recent(db)
                return self.send_data(json.dumps({'reports':reports}))
            except psycopg.Error:
                return self.send_data('{}',503)
        if path == '/api/owner/summary':
            if not FREE_TIER or not OWNER_USERNAME:
                return self.send_data('{}',404)
            if not self.auth('X-Admin-Key',ADMIN):
                return self.send_data('{}',403)
            try:
                with connect() as db:
                    if not self.owner_authorized(db,accounts.session_user(db,self.account_token())):
                        return self.send_data('{}',403)
                    owner_audit.record(db,'account_summary','allowed')
                    total = db.execute('SELECT count(*) FROM accounts').fetchone()[0]
                    active = db.execute('SELECT count(DISTINCT username) FROM account_sessions WHERE expires_at > now()').fetchone()[0]
                    routes = db.execute('SELECT coalesce(sum(routes),0) FROM account_route_usage WHERE month=%s', (accounts.current_month(),)).fetchone()[0]
                return self.send_data(json.dumps({'accounts':total,'accounts_with_valid_sessions':active,'metered_routes_this_month':routes,'billing_configured':False,'pro_subscribers':None,'revenue':None}))
            except psycopg.Error:
                return self.send_data('{}',503)
        if path == '/ready':
            try:
                with connect() as db:
                    db.execute('SELECT 1').fetchone()
                return self.send_data('{"ready":true}')
            except psycopg.Error:
                return self.send_data('{"ready":false}',503)
        if path=='/health':
            return self.send_data('{"ok":true}')
        if path=='/api/work-zones':
            data = work_zones.current()
            if data is None:
                return self.send_data('{"error":"Minnesota 511 work-zone data is temporarily unavailable."}',503)
            return self.send_data(data)
        if path=='/api/maps/status':
            status = {'enabled':bool(MAPS_KEY),'access':'account' if FREE_TIER else 'pilot'}
            if not MAPS_KEY:
                status['reason'] = 'not_configured'
            return self.send_data(json.dumps(status))
        if path in ('/api/results','/api/export'):
            # Fail closed: possession of a static key alone cannot expose feedback.
            if not FREE_TIER or not OWNER_USERNAME or not self.auth('X-Admin-Key',ADMIN):
                return self.send_data('{}',403)
            try:
                with connect() as db:
                    if not self.owner_authorized(db,accounts.session_user(db,self.account_token())):
                        return self.send_data('{}',403)
                    if not allow('owner-feedback-read',60):
                        return self.send_data('{}',429)
                    owner_audit.record(db,'feedback_export' if path.endswith('export') else 'feedback_read','allowed')
                    data = [dict(json.loads(p), received=t) for t,p in db.execute(
                        'SELECT received,payload FROM feedback ORDER BY received DESC')]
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

    def charging_request(self):
        if self.headers.get_content_type() != 'application/json':
            return self.send_data('{}',415)
        if self.headers.get('Sec-Fetch-Site') == 'cross-site':
            return self.send_data('{}',403)
        try:
            query = ev_charging.parse_query(self.read_json())
        except (ValueError, TypeError):
            return self.send_data('{"error":"Select a valid search location and charger filter."}',400)
        key = os.getenv('AFDC_API_KEY','').strip()
        if not key:
            return self.send_data('{"error":"Charging directory is not configured yet."}',503)
        network = accounts.network_address(self.client_address[0], ','.join(self.headers.get_all('X-Forwarded-For',[])), TRUSTED_PROXIES)
        if not allow('ev-charging',30) or not allow('ev-charging:'+network,5):
            return self.send_data('{"error":"Charging search limit reached. Try again shortly."}',429)
        try:
            stations = ev_charging.lookup(query,key)
            return self.send_data(json.dumps({'stations':stations,'source':'US DOE AFDC','live_availability':False}))
        except (OSError, ValueError, TypeError, RecursionError):
            return self.send_data('{"error":"Charging directory temporarily unavailable. Try again later."}',502)

    def places_request(self):
        if self.headers.get_content_type() != 'application/json':
            return self.send_data('{}',415)
        if self.headers.get('Sec-Fetch-Site') == 'cross-site':
            return self.send_data('{}',403)
        try:
            data = self.read_json()
            query = places.parse_query(data)
        except (ValueError, TypeError, OverflowError, RecursionError):
            return self.send_data('{"error":"invalid"}',400)
        if not MAPS_KEY:
            return self.send_data('{"error":"not_configured"}',503)
        network = accounts.network_address(self.client_address[0], ','.join(self.headers.get_all('X-Forwarded-For',[])), TRUSTED_PROXIES)
        # Separate request budgets from route calculations; no search history.
        if not allow('places-global-day',100,86400) or not allow('places-global-minute',20) or not allow('places:'+network,5):
            return self.send_data('{"error":"limit"}',429)
        try:
            results = places.lookup(query,MAPS_KEY)
            if FREE_TIER and query['filters']['category_ids']==places.CATEGORIES['fuel']:
                stations = {fuel_prices.station_id(item):item for item in results
                            if road_reports.in_minnesota(item['lat'],item['lng'])}
                if stations:
                    try:
                        with connect() as db:
                            prices = fuel_prices.read(db,stations)
                        for station,item in stations.items():
                            item['fuel_token'] = fuel_prices.token(ADMIN,station)
                            item['fuel_prices'] = prices.get(station,[])
                    except psycopg.Error:
                        pass  # Optional prices must not block directory lookup.
            if FREE_TIER:
                try:
                    with connect() as db:
                        results = place_review.merge(db,data['category'],query,results)
                except psycopg.Error:
                    return self.send_data('{"error":"unavailable"}',503)
            return self.send_data(json.dumps({'places':results,'source':'HeiGIT / OpenStreetMap contributors','limit':places.LIMIT}))
        except HTTPError as error:
            return self.send_data('{"error":"limit"}' if error.code == 429 else '{"error":"unavailable"}',429 if error.code == 429 else 502)
        except (OSError, ValueError, TypeError, OverflowError, RecursionError):
            return self.send_data('{"error":"unavailable"}',502)

    def place_review_request(self,action):
        if not FREE_TIER or not OWNER_USERNAME:
            return self.send_data('{}',404)
        if action != 'list' and (self.headers.get_content_type() != 'application/json' or self.headers.get('Sec-Fetch-Site') == 'cross-site'):
            return self.send_data('{}',403)
        try:
            with connect() as db:
                user=accounts.session_user(db,self.account_token())
                if not user:
                    return self.send_data('{"error":"Sign in first."}',401)
                if action != 'submit' and not self.owner_authorized(db,user):
                    return self.send_data('{"error":"Owner session, administrator key and recent authenticator verification required."}',403)
                if not allow('place-review-global',60) or not allow('place-review:'+action+':'+user,5 if action=='submit' else 30,3600 if action=='submit' else 60):
                    return self.send_data('{"error":"Request limit reached."}',429)
                if action=='submit':
                    status,body=place_review.submit(db,self.read_json())
                elif action=='list':
                    owner_audit.record(db,'place_review_read','allowed')
                    status,body=200,{'items':place_review.queue(db)}
                else:
                    status,body=place_review.review(db,self.read_json())
                    owner_audit.record(db,'place_review_change','completed' if status==200 else 'rejected')
            return self.send_data(json.dumps(body),status)
        except (ValueError,TypeError,OverflowError,RecursionError):
            return self.send_data('{"error":"Invalid suggestion or review."}',400)
        except psycopg.Error:
            return self.send_data('{"error":"Review service temporarily unavailable."}',503)

    def fuel_request(self):
        if not FREE_TIER:
            return self.send_data('{}',404)
        if self.headers.get_content_type() != 'application/json':
            return self.send_data('{}',415)
        if self.headers.get('Sec-Fetch-Site') == 'cross-site':
            return self.send_data('{}',403)
        try:
            station,grade,action,cents,version = fuel_prices.parse(ADMIN,self.read_json())
        except (ValueError,TypeError,OverflowError):
            return self.send_data('{"error":"invalid"}',400)
        network=accounts.network_address(self.client_address[0], ','.join(self.headers.get_all('X-Forwarded-For',[])), TRUSTED_PROXIES)
        if not allow('fuel-global',60) or not allow('fuel-network:'+network,12):
            return self.send_data('{"error":"limit"}',429)
        try:
            with connect() as db:
                user=accounts.session_user(db,self.account_token())
                if not user:return self.send_data('{"error":"signin"}',401)
                if not allow('fuel-user:'+fuel_prices.digest(ADMIN,'fuel-rate:'+user),10,3600):
                    return self.send_data('{"error":"limit"}',429)
                result=fuel_prices.submit(db,ADMIN,user,station,grade,action,cents,version)
                prices=fuel_prices.read(db,[station]).get(station,[])
            return self.send_data(json.dumps({'result':result,'prices':prices}),200 if result=='saved' else 409)
        except psycopg.Error:
            return self.send_data('{"error":"unavailable"}',503)

    def do_POST(self):
        path=urlparse(self.path).path
        if not self.staging_allowed(path,write=True):
            return
        if path == '/api/owner/security':
            return self.owner_security()
        if path in ('/api/beta/manage','/api/beta/consent','/api/beta/feedback','/api/beta/delete-feedback'):
            return self.beta_request(path.rsplit('/',1)[-1],write=True)
        if path == '/api/account/deletion-request':
            return self.deletion_request(write=True)
        if path == '/api/place-suggestions':
            return self.place_review_request('submit')
        if path == '/api/place-suggestions/review':
            return self.place_review_request('review')
        if path == '/api/fuel-prices':
            return self.fuel_request()
        if path == '/api/places':
            return self.places_request()
        if path == '/api/ev/charging':
            return self.charging_request()
        if path in ('/api/account/register','/api/account/login','/api/account/logout',
                    '/api/account/recovery-code','/api/account/reset'):
            return self.update_account(path)
        if path in ('/api/fleet/company','/api/fleet/vehicle'):
            return self.fleet_request(path.rsplit('/',1)[-1])
        if path == '/api/vehicle-profiles':
            return self.vehicle_profile_request(write=True)
        if path == '/api/road-reports':
            if not FREE_TIER:
                return self.send_data('{}',404)
            if self.headers.get_content_type() != 'application/json':
                return self.send_data('{}',415)
            if self.headers.get('Sec-Fetch-Site') == 'cross-site':
                return self.send_data('{}',403)
            try:
                with connect() as db:
                    user = accounts.session_user(db,self.account_token())
                    if not user:
                        return self.send_data('{"error":"Sign in to share a road report."}',401)
                    report = road_reports.parse_report(self.read_json())
                    created = road_reports.create(db,user,*report)
                if not created:
                    return self.send_data('{"error":"Wait five minutes between reports. You can submit up to five in 24 hours."}',429)
                return self.send_data('{"received":true}',201)
            except ValueError as error:
                return self.send_data(json.dumps({'error':str(error)}),400)
            except psycopg.Error:
                return self.send_data('{}',503)
        if path not in ('/api/feedback','/api/maps/geocode','/api/maps/route'):
            return self.send_data('{}',404)
        user = None
        try:
            if not self.auth('X-Pilot-Code',CODE):
                if not FREE_TIER or path == '/api/feedback':
                    return self.send_data('{}',403)
                if self.headers.get_content_type() != 'application/json':
                    return self.send_data('{}',415)
                if self.headers.get('Sec-Fetch-Site') == 'cross-site':
                    return self.send_data('{}',403)
                with connect() as db:
                    user = accounts.session_user(db,self.account_token())
                if not user:
                    return self.send_data('{"error":"Sign in to use live routing."}',401)
            if not allow('feedback' if path=='/api/feedback' else 'maps',120 if path=='/api/feedback' else 20):
                return self.send_data('{}',429)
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

                if not MAPS_KEY:
                    return self.send_data(MAPS_UNAVAILABLE,503)

                if not quota():
                    return self.send_data('{}', 429)

                url = 'https://api.heigit.org/pelias/v1/search'
                params = {
                    'api_key': MAPS_KEY,
                    'text': p['q'],
                    'size': 5
                }

                with urlopen(url + '?' + urlencode(params), timeout=15) as response:
                    items = geocode_items(response.read(MAX_GEOCODER_BYTES+1))
                if items is None:
                    return self.send_data('{"error":"The mapping provider returned an invalid address search response. Try again shortly."}',502)
                return self.send_data(json.dumps({'items': items}))

            if path == '/api/maps/route':
                from urllib.request import Request

                if not MAPS_KEY:
                    return self.send_data(MAPS_UNAVAILABLE,503)

                fields = {'origin', 'destination'}
                if not fields <= p.keys() or p.keys() - fields - {'rig','alternatives'}:
                    raise ValueError()
                if 'alternatives' in p and type(p['alternatives']) is not bool:
                    raise ValueError()

                profile = 'driving-car'
                options = None
                if 'rig' in p:
                    rig = vehicle_profiles.parse_rig(p['rig'])
                    restrictions = vehicle_profiles.provider_restrictions(rig)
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

                url = f'https://api.heigit.org/openrouteservice/v2/directions/{profile}/geojson'

                payload = {
                    'coordinates': coordinates,
                    'instructions': True,
                    'elevation': True
                }
                if options is not None:
                    payload['options'] = options

                if p.get('alternatives'):
                    payload['alternative_routes'] = {'target_count':2,'share_factor':0.6,'weight_factor':1.4}

                def fetch_route():
                    request = Request(
                        url,data=json.dumps(payload).encode('utf-8'),
                        headers={'Authorization':MAPS_KEY,'Content-Type':'application/json'},method='POST'
                    )
                    with urlopen(request, timeout=20) as response:
                        return response.read(4_000_001)

                if BETA_MANAGEMENT and user:
                    with connect() as entitlement_db:
                        full_access = has_full_access(user,entitlement_db)
                else:
                    full_access = has_full_access(user)
                with connect() if user and not full_access else nullcontext() as usage_db:
                    if user and not full_access:
                        remaining = accounts.use_route(usage_db,user)
                        if remaining is None:
                            return self.send_data('{"error":"You have used all 3 free routes this month."}',429)
                    if not quota():
                        if usage_db:
                            usage_db.rollback()
                        return self.send_data('{}',429)
                    while True:
                        try:
                            body = fetch_route()
                            break
                        except HTTPError as error:
                            # Preserve normal routing if optional elevation or alternatives are rejected.
                            if error.code != 400:
                                raise
                            optional = next((key for key in ('elevation','alternative_routes') if key in payload),None)
                            if optional is None:
                                raise
                            error.close()
                            del payload[optional]
                            if not quota():
                                if usage_db:
                                    usage_db.rollback()
                                return self.send_data('{}',429)
                    if len(body) > 4_000_000:
                        raise ValueError()
                    if user and not valid_route_response(body):
                        if usage_db:
                            usage_db.rollback()
                        return self.send_data('{"error":"Mapping provider returned no usable route."}',502)
                if BETA_MANAGEMENT and user and full_access and not is_owner(user):
                    try:
                        with connect() as tracking_db:
                            beta_management.record_route(tracking_db,user)
                    except psycopg.Error:
                        pass  # Optional aggregate tracking must not block a valid route.
                headers = (('X-Routes-Remaining','unlimited' if full_access else str(remaining)),) if user else ()
                return self.send_data(body,headers=headers)

            return self.send_data('{}', 404)

        except (ValueError,KeyError,TypeError,UnicodeError,IndexError):
            return self.send_data('{}',400)
        except psycopg.Error:
            return self.send_data('{}',503)
       
        except (OSError, HTTPError) as e:
            print(f"Mapping error: {type(e).__name__}, status: {getattr(e, 'code', 'unknown')}", flush=True)
            return self.send_data('{}',502)


def prune_expired_private_data(db):
    # Apply the existing retention limits even when no new reports or signups arrive.
    db.execute("DELETE FROM account_sessions WHERE expires_at <= now()")
    db.execute("DELETE FROM account_signup_limits WHERE day < (now() AT TIME ZONE 'UTC')::date")
    db.execute("DELETE FROM road_reports WHERE expires_at < now() - interval '24 hours'")
    fuel_prices.prune(db)


def clean_expired_data():
    while True:
        try:
            with connect() as db:
                prune_expired_private_data(db)
                if OWNER_USERNAME:
                    owner_audit.prune(db)
        except psycopg.Error:
            print('Scheduled retention cleanup failed; retrying.', flush=True)
        time.sleep(3600)


if __name__=='__main__':
    try:
        init_db()
    except (psycopg.Error, deployment_guard.DeploymentError):
        raise SystemExit('Database startup refused. Verify deployment identity, approved hostname, credentials and TLS trust configuration.') from None
    if FREE_TIER:
        threading.Thread(target=clean_expired_data,daemon=True).start()
    port=int(os.getenv('PORT','8765'))
    print(f'HorizonScout beta listening on port {port}',flush=True)
    ThreadingHTTPServer(('0.0.0.0',port),Handler).serve_forever()
