"""Owner-reviewed directory additions/corrections. No trip history or submitter identity stored."""
import math
import uuid
import places


def init(db):
    db.execute('''CREATE TABLE IF NOT EXISTS place_suggestions (
        id TEXT PRIMARY KEY, category TEXT NOT NULL, name TEXT NOT NULL,
        lat DOUBLE PRECISION NOT NULL, lng DOUBLE PRECISION NOT NULL,
        address TEXT NOT NULL, evidence TEXT NOT NULL, target_name TEXT NOT NULL,
        target_lat DOUBLE PRECISION, target_lng DOUBLE PRECISION,
        state TEXT NOT NULL DEFAULT 'pending', created TIMESTAMPTZ NOT NULL DEFAULT now(),
        reviewed TIMESTAMPTZ)''')
    db.execute('CREATE INDEX IF NOT EXISTS place_review_lookup ON place_suggestions (state,category,lat,lng)')


def parse(data):
    if data.get('category') not in places.CATEGORIES:
        raise ValueError('Choose a directory category.')
    name=places.clean(data.get('name'),120)
    evidence=places.clean(data.get('evidence'),600)
    address=places.clean(data.get('address'),240)
    if not name or not evidence:
        raise ValueError('A place name and public supporting information are required.')
    lng,lat=places.point(data.get('coordinates'))
    target=data.get('target')
    if target is None:
        oldname,oldlat,oldlng='',None,None
    elif isinstance(target,dict):
        oldname=places.clean(target.get('name'),180)
        oldlng,oldlat=places.point(target.get('coordinates'))
    else:
        raise ValueError('Invalid correction target.')
    return (data['category'],name,lat,lng,address,evidence,oldname,oldlat,oldlng)


def submit(db,data):
    values=parse(data)
    # Serialize the queue cap; protect storage from unbounded pending submissions.
    db.execute('SELECT pg_advisory_xact_lock(81364722)')
    db.execute("DELETE FROM place_suggestions WHERE state='pending' AND created < now()-interval '90 days'")
    if db.execute("SELECT count(*) FROM place_suggestions WHERE state='pending'").fetchone()[0]>=500:
        return 429,{'error':'Review queue is full. Try again later.'}
    ident=uuid.uuid4().hex
    db.execute('''INSERT INTO place_suggestions(id,category,name,lat,lng,address,evidence,target_name,target_lat,target_lng)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',(ident,*values))
    return 201,{'result':'submitted'}


def review(db,data):
    ident=data.get('id'); action=data.get('action')
    if not isinstance(ident,str) or len(ident)!=32 or action not in ('approve','reject','remove'):
        raise ValueError('Invalid review action.')
    db.execute('SELECT pg_advisory_xact_lock(81364722)')
    if action=='approve' and db.execute("SELECT count(*) FROM place_suggestions WHERE state='approved'").fetchone()[0]>=5000:
        return 409,{'error':'Approved directory is full.'}
    if action=='approve':
        n=db.execute("UPDATE place_suggestions SET state='approved',reviewed=now() WHERE id=%s AND state='pending'",(ident,)).rowcount
    else:
        n=db.execute('DELETE FROM place_suggestions WHERE id=%s AND state=%s',(ident,'pending' if action=='reject' else 'approved')).rowcount
    return (200,{'result':action}) if n else (409,{'error':'Listing changed or no longer exists.'})


def queue(db):
    columns='id,category,name,lat,lng,address,evidence,target_name,target_lat,target_lng,state'
    rows=db.execute(f"SELECT {columns} FROM place_suggestions ORDER BY (state='pending') DESC,created DESC LIMIT 5500").fetchall()
    return [dict(zip(columns.split(','),r)) for r in rows]


def distance(p,geometry):
    if geometry['type']=='Point':return places.meters(p,geometry['coordinates'])
    # Local tangent approximation for bounded route sections; no driving-distance claim.
    best=float('inf')
    for a,b in zip(geometry['coordinates'],geometry['coordinates'][1:]):
        scale=math.cos(math.radians((a[1]+b[1]+p[1])/3))
        x=(b[0]-a[0])*scale; y=b[1]-a[1]
        u=(p[0]-a[0])*scale; v=p[1]-a[1]
        t=max(0,min(1,(u*x+v*y)/(x*x+y*y))) if x*x+y*y else 0
        best=min(best,places.meters(p,[a[0]+t*(b[0]-a[0]),a[1]+t*(b[1]-a[1])]))
    return best


def merge(db,category,query,results):
    geometry=query['geometry']['geojson']; radius=query['geometry']['buffer']
    rows=db.execute("""SELECT id,name,lat,lng,address,target_name,target_lat,target_lng
        FROM place_suggestions WHERE state='approved' AND category=%s ORDER BY reviewed ASC,id ASC""",(category,)).fetchall()
    out=list(results)
    for ident,name,lat,lng,address,oldname,oldlat,oldlng in rows:
        if oldlat is not None:
            out=[r for r in out if not ((r.get('name') or '')==oldname and places.meters([r['lng'],r['lat']],[oldlng,oldlat])<=3)]
        d=distance([lng,lat],geometry)
        if d>radius:continue
        # Avoid duplicate entries, including provider listings subsequently added upstream.
        out=[r for r in out if not ((r.get('name') or '').casefold()==name.casefold() and places.meters([r['lng'],r['lat']],[lng,lat])<=15)]
        out.append({'name':name,'kind':category.replace('_',' '),'lat':lat,'lng':lng,'address':address,'distance_m':d,'wheelchair':'unknown','hours':'','reviewed':True})
    out.sort(key=lambda r:r['distance_m'] if isinstance(r.get('distance_m'),(int,float)) else float('inf'))
    return out[:places.LIMIT]
