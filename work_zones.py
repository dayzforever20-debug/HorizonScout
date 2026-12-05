"""Read and normalize the public MnDOT Work Zone Data Exchange feed."""

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from urllib.request import urlopen

FEED_URL = 'https://mn.carsprogram.org/carsapi_v1/api/wzdx'
MAX_FEED_BYTES = 4_000_000
CACHE_SECONDS = 60
MAX_FEED_AGE = timedelta(minutes=15)
cache_lock = threading.Lock()
cached_data = None
refresh_at = 0


def timestamp(value):
    if isinstance(value, str):
        try:
            date = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if date.tzinfo is not None:
                return date
        except ValueError:
            pass
    return None


def coordinates(geometry):
    if not isinstance(geometry, dict):
        return None
    kind = geometry.get('type')
    points = geometry.get('coordinates')
    if kind not in ('MultiPoint', 'LineString') or not isinstance(points, list):
        return None
    if len(points) < (2 if kind == 'LineString' else 1):
        return None
    if any(not isinstance(point, list) or len(point) < 2
           or type(point[0]) not in (int, float) or not -180 <= point[0] <= 180
           or type(point[1]) not in (int, float) or not -90 <= point[1] <= 90 for point in points):
        return None
    return {'type': kind, 'coordinates': [point[:2] for point in points]}


def text(value, limit):
    return ' '.join(value.split())[:limit] if isinstance(value, str) else ''


def parse_feed(body, now):
    if len(body) > MAX_FEED_BYTES:
        raise ValueError('Work zone feed exceeded its size limit.')
    document = json.loads(body)
    if not isinstance(document, dict) or document.get('type') != 'FeatureCollection':
        raise ValueError('Invalid work zone response.')
    info = document.get('road_event_feed_info')
    updated = timestamp(info.get('update_date')) if isinstance(info, dict) else None
    if updated is None or not -timedelta(minutes=2) <= now - updated <= MAX_FEED_AGE:
        raise ValueError('Work zone feed timestamp is outside its valid range.')
    features = document.get('features')
    if not isinstance(features, list):
        raise ValueError('Invalid work zone list.')

    zones = []
    for feature in features:
        properties = feature.get('properties') if isinstance(feature, dict) else None
        if not isinstance(properties, dict) or properties.get('event_status') not in (None, 'active'):
            continue
        core = properties.get('core_details')
        if not isinstance(core, dict) or core.get('event_type') != 'work-zone':
            continue
        start, end = timestamp(properties.get('start_date')), timestamp(properties.get('end_date'))
        if start is None or end is None or not start <= now < end:
            continue
        geometry = coordinates(feature.get('geometry'))
        if geometry is None:
            continue
        roads = core.get('road_names')
        roads = [text(road, 64) for road in roads[:5]] if isinstance(roads, list) else []
        zones.append({'geometry': geometry, 'road': ' / '.join(filter(None, roads)),
                      'direction': text(core.get('direction'), 36),
                      'description': text(core.get('description'), 480),
                      'impact': text(properties.get('vehicle_impact'), 64)})
    return {'updated_at': updated.isoformat(), 'zones': zones}


def current():
    global cached_data, refresh_at
    with cache_lock:
        if time.monotonic() < refresh_at:
            return cached_data
        try:
            with urlopen(FEED_URL, timeout=5) as response:
                body = response.read(MAX_FEED_BYTES + 1)
            cached_data = json.dumps(parse_feed(body, datetime.now(timezone.utc)))
        except (OSError, HTTPException, ValueError, RecursionError):
            cached_data = None
        refresh_at = time.monotonic() + CACHE_SECONDS
        return cached_data
