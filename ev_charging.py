"""Public EV directory lookup. No stored location history or real-time availability claims."""
import json
import math
from urllib.parse import urlencode
from urllib.request import urlopen

URL = 'https://developer.nlr.gov/api/alt-fuel-stations/v1/nearest.json'
CONNECTORS = {'all','J1772','J1772COMBO','TESLA','CHADEMO','J3271'}
LEVELS = {'all','2','dc_fast'}
MAX_BYTES = 2_000_000


def number(x, low, high):
    return type(x) in (int,float) and low <= x <= high


def parse_query(p):
    if not isinstance(p,dict) or set(p) != {'lat','lng','radius','connector','level'}:
        raise ValueError('Invalid search')
    if not number(p['lat'],-90,90) or not number(p['lng'],-180,180):
        raise ValueError('Invalid coordinates')
    if type(p['radius']) is not int or p['radius'] not in (5,10,25,50):
        raise ValueError('Invalid radius')
    if not isinstance(p['connector'],str) or p['connector'] not in CONNECTORS or not isinstance(p['level'],str) or p['level'] not in LEVELS:
        raise ValueError('Invalid filters')
    return dict(latitude=p['lat'],longitude=p['lng'],radius=p['radius'],ev_connector_type=p['connector'],ev_charging_level=p['level'],fuel_type='ELEC',access='public',status='E',limit=20)


def clean(value,limit=200):
    return value[:limit] if isinstance(value,str) else ''


def distance(lat,lng,s_lat,s_lng):
    a,b,c,d=map(math.radians,(lat,lng,s_lat,s_lng))
    h=math.sin((c-a)/2)**2+math.cos(a)*math.cos(c)*math.sin((d-b)/2)**2
    return 3958.76*2*math.asin(math.sqrt(min(1,max(0,h))))


def normalize(raw, query):
    if len(raw)>MAX_BYTES: raise ValueError('Response too large')
    obj=json.loads(raw)
    if not isinstance(obj,dict) or not isinstance(obj.get('fuel_stations'),list):
        raise ValueError('Invalid directory response')
    stations=[]
    for s in obj['fuel_stations']:
        if not isinstance(s,dict) or s.get('access_code')!='public' or s.get('status_code')!='E' or s.get('fuel_type_code')!='ELEC': continue
        lat,lng=s.get('latitude'),s.get('longitude')
        if not number(lat,-90,90) or not number(lng,-180,180): continue
        name=clean(s.get('station_name'))
        if not name: continue
        connectors=s.get('ev_connector_types')
        connectors=[c for c in connectors if isinstance(c,str) and c in CONNECTORS-{'all'}] if isinstance(connectors,list) else []
        if query['ev_connector_type']!='all' and query['ev_connector_type'] not in connectors: continue
        level=query['ev_charging_level']
        if level!='all':
            count=s.get('ev_level2_evse_num' if level=='2' else 'ev_dc_fast_num')
            if not number(count,1,100000): continue
        miles=distance(query['latitude'],query['longitude'],lat,lng)
        if miles>query['radius']: continue
        stations.append(dict(name=name,lat=lat,lng=lng,address=', '.join(filter(None,(clean(s.get(k)) for k in ('street_address','city','state','zip')))),network=clean(s.get('ev_network')),connectors=connectors,distance_mi=round(miles,2),hours=clean(s.get('access_days_time'),300),pricing=clean(s.get('ev_pricing'),300)))
    return sorted(stations,key=lambda s:s['distance_mi'])[:20]


def lookup(query,key):
    with urlopen(URL+'?'+urlencode(dict(query,api_key=key)),timeout=12) as response:
        return normalize(response.read(MAX_BYTES+1),query)
