import io
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import work_zones


NOW = datetime(2026, 12, 5, 18, tzinfo=timezone.utc)


def work_zone(event_type='work-zone', impact='all-lanes-closed', **properties):
    return {
        'type': 'Feature',
        'geometry': {'type': 'LineString', 'coordinates': [[-93.2, 45], [-93.1, 45]]},
        'properties': {
            'core_details': {'event_type': event_type, 'road_names': ['MN 65'], 'direction': 'northbound'},
            'start_date': (NOW - timedelta(hours=1)).isoformat(),
            'end_date': (NOW + timedelta(hours=1)).isoformat(),
            'vehicle_impact': impact,
            **properties,
        },
    }


def feed(features, updated=NOW):
    return json.dumps({'type': 'FeatureCollection', 'road_event_feed_info': {'update_date': updated.isoformat()},
                       'features': features}).encode()


class WorkZoneFeedTest(unittest.TestCase):
    def test_includes_current_closures_and_active_point_reports(self):
        point = work_zone(impact='flagging', event_status='active')
        point['geometry'] = {'type': 'MultiPoint', 'coordinates': [[-93.25, 45, 250]]}
        result = work_zones.parse_feed(feed([work_zone(), point]), NOW)
        self.assertEqual(result['updated_at'], NOW.isoformat())
        closure, flagging = result['zones']
        self.assertEqual((closure['impact'], closure['road'], closure['direction']),
                         ('all-lanes-closed', 'MN 65', 'northbound'))
        self.assertEqual(flagging['geometry']['coordinates'], [[-93.25, 45]])

    def test_ignores_detours_pending_ended_future_and_invalid_geometry(self):
        bad = work_zone()
        bad['geometry']['coordinates'][1] = [True, 45]
        result = work_zones.parse_feed(feed([
            work_zone(event_type='detour'), work_zone(event_status='pending'),
            work_zone(end_date=NOW.isoformat()), work_zone(start_date=(NOW + timedelta(minutes=1)).isoformat()),
            bad,
        ]), NOW)
        self.assertEqual(result['zones'], [])

    def test_rejects_stale_and_malformed_feeds(self):
        for body in (b'[]', b'malformed', feed({}, NOW), feed([], NOW - timedelta(hours=2))):
            with self.subTest(body=body), self.assertRaises(ValueError):
                work_zones.parse_feed(body, NOW)

    def test_caches_a_valid_feed_between_requests(self):
        now = datetime.now(timezone.utc)
        with patch.multiple(work_zones, refresh_at=0, cached_data=None), \
             patch.object(work_zones, 'urlopen', return_value=io.BytesIO(feed([], now))) as request:
            self.assertEqual(json.loads(work_zones.current())['zones'], [])
            self.assertIsNotNone(work_zones.current())
            request.assert_called_once()

    def test_briefly_caches_an_unavailable_feed(self):
        with patch.multiple(work_zones, refresh_at=0, cached_data=None), \
             patch.object(work_zones, 'urlopen', side_effect=TimeoutError) as request:
            self.assertIsNone(work_zones.current())
            self.assertIsNone(work_zones.current())
            request.assert_called_once()
