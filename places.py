"""Bounded, on-demand OpenStreetMap POI lookup. No database or location logging."""
import json
import math
from urllib.request import Request, urlopen

URL = 'https://api.heigit.org/openpoiservice/v0/pois'
# HeiGIT OpenPOI category identifiers, not vehicle-access certifications.
CATEGORIES = {
    'fuel': [596], 'food': [564, 566, 567, 570], 'parking': [601],
    'lodging': [108, 109], 'shopping': [451, 475, 518],
    'camping': [103, 104], 'boat': [277, 287], 'fishing': [270, 464],
    'parks': [279, 280, 625], 'dog_parks': [268], 'water_parks': [295], 'restrooms': [179], 'repair': [590, 439, 526],
    'health': [202, 206, 208], 'supplies': [421, 457, 458, 469, 478],
}
LIMIT = 30


def point(value):
    if (not isinstance(value, list) or len(value) != 2 or
            any(type(x) not in (int, float) or not math.isfinite(x) for x in value) or
            not -180 <= value[0] <= 180 or not -90 <= value[1] <= 90):
        raise ValueError('Invalid coordinates')
    return value


def meters(a, b):
    lon1, lat1 = map(math.radians, a)
    lon2, lat2 = map(math.radians, b)
    h = math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 12742000 * math.asin(math.sqrt(min(1, max(0, h))))


def parse_query(data):
    category = data.get('category')
    if not isinstance(category, str) or category not in CATEGORIES:
        raise ValueError('Invalid category')
    scope = data.get('scope')
    coords = data.get('coordinates')
    radius = data.get('radius')
    if type(radius) is not int or radius not in (500, 1000, 2000):
        raise ValueError('Invalid radius')
    if scope == 'near':
        geometry = {'type': 'Point', 'coordinates': point(coords)}
    elif scope == 'route':
        if radius > 1000 or not isinstance(coords, list) or not 2 <= len(coords) <= 240:
            raise ValueError('Invalid route section')
        for p in coords:
            point(p)
        length = sum(meters(a,b) for a,b in zip(coords,coords[1:]))
        if not 0 < length <= 21000 or any(abs(a[0]-b[0])>180 for a,b in zip(coords,coords[1:])):
            raise ValueError('Invalid route section length')
        geometry = {'type': 'LineString', 'coordinates': coords}
    else:
        raise ValueError('Invalid scope')
    return {'request':'pois','geometry':{'geojson':geometry,'buffer':radius},
            'filters':{'category_ids':CATEGORIES[category]},'limit':LIMIT,'sortby':'distance'}


def clean(value, length=180):
    return ''.join(c for c in value if c.isprintable()).strip()[:length] if isinstance(value,str) else ''


def parse_results(data, query):
    if not isinstance(data,dict) or not isinstance(data.get('features'),list):
        raise ValueError('Invalid provider response')
    results=[]; seen=set()
    allowed = set(map(str,query['filters']['category_ids']))
    for item in data['features'][:LIMIT]:
        try:
            geometry = item['geometry']; props = item['properties']
            if geometry['type'] != 'Point': continue
            lng,lat = point(geometry['coordinates'])
            ids = props['category_ids']; tags = props.get('osm_tags') or {}
            if not isinstance(ids,dict) or not isinstance(tags,dict): continue
            match = next((str(k) for k in ids if str(k) in allowed),None)
            if match is None: continue
            name = clean(tags.get('name'))
            kind = clean(ids[match].get('category_name'),60).replace('_',' ')
            if not kind: continue
            distance=props.get('distance')
            if type(distance) not in (int,float) or not math.isfinite(distance) or distance<0:
                distance=None
            if distance is not None and distance > query['geometry']['buffer'] + 1: continue
            ident=(round(lat,6),round(lng,6),name)
            if ident in seen: continue
            seen.add(ident)
            wc=tags.get('wheelchair'); wc=wc if wc in ('yes','limited','no','designated') else 'unknown'
            results.append({'name':name,'kind':kind,'lat':lat,'lng':lng,'distance_m':distance,
                'wheelchair':wc,'hours':clean(tags.get('opening_hours'),240),
                'address':clean(tags.get('address'),240)})
        except (KeyError,TypeError,ValueError,AttributeError,OverflowError):
            continue
    if data['features'] and not results:
        raise ValueError('Provider returned no usable listings')
    return results


def lookup(query,key):
    req=Request(URL,data=json.dumps(query).encode(),headers={'Authorization':key,
        'Content-Type':'application/json','Accept':'application/json','User-Agent':'HorizonScout/1.0'},method='POST')
    with urlopen(req,timeout=15) as response:
        raw=response.read(2_000_001)
    if len(raw)>2_000_000: raise ValueError('Response too large')
    return parse_results(json.loads(raw),query)
