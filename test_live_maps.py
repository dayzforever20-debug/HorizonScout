"""Run with python -m unittest -v test_live_maps after installing psycopg."""

import io
import json
import os
import threading
import unittest
from http.client import HTTPConnection
from unittest.mock import patch

with patch.dict(os.environ, {
    'PILOT_CODE': 'test-pilot-code-1234',
    'ADMIN_KEY': 'test-admin-key-0123456789-abcdef',
    'DATABASE_URL': 'postgresql://example.invalid/test',
}):
    import server


def point(label, coordinates):
    return {'geometry': {'type': 'Point', 'coordinates': coordinates}, 'properties': {'label': label}}


class MappingEndpointsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        cls.addClassCleanup(cls.http.server_close)
        cls.worker = threading.Thread(target=cls.http.serve_forever)
        cls.worker.start()
        cls.addClassCleanup(cls.worker.join)
        cls.addClassCleanup(cls.http.shutdown)

    def setUp(self):
        for name, value in (('CODE', 'test-pilot-code-1234'), ('FREE_TIER', False),
                            ('MAPS_KEY', 'test-provider-key-1234'), ('allow', lambda *_: True), ('allow_all', lambda *_: True),
                            ('quota', lambda *_: True)):
            patcher = patch.object(server, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def request(self, path, payload=None, pilot_code=None):
        connection = HTTPConnection('127.0.0.1', self.http.server_port, timeout=5)
        try:
            headers = {'Content-Type': 'application/json'}
            if pilot_code is not None:
                headers['X-Pilot-Code'] = pilot_code
            connection.request('GET' if payload is None else 'POST', path,
                               None if payload is None else json.dumps(payload), headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def geocode(self, body):
        with patch.object(server, 'urlopen', return_value=io.BytesIO(body)):
            return self.request('/api/maps/geocode', {'q': 'Howard Lake, MN'}, server.CODE)

    def test_public_pages_remain_reachable_when_mapping_is_unconfigured(self):
        # Local HTTP smoke check, not a claim about external crawler access.
        # Staging access remains protected in its separate security tests.
        with patch.object(server, 'STAGING', False), patch.object(server, 'MAPS_KEY', ''), patch.object(server, 'connect') as db:
            for path, markers in [
                ('/', ('id="plannerSignIn"', 'id="welcomeSignIn"', 'id="hsPracticeLink"', 'Try the practice drive')),
                ('/privacy', ('Driver road reports', 'four decimal places', '24 hours')),
            ]:
                for agent in ('Mozilla/5.0', 'HorizonScout-QA/1.0'):
                    with self.subTest(path=path, agent=agent):
                        connection = HTTPConnection('127.0.0.1', self.http.server_port, timeout=5)
                        try:
                            connection.request('GET', path, headers={'User-Agent': agent})
                            response = connection.getresponse()
                            self.assertEqual(response.status, 200)
                            self.assertIn('text/html', response.getheader('Content-Type'))
                            body = response.read().decode('utf-8')
                            for marker in markers:
                                self.assertIn(marker, body)
                            if path == '/':
                                self.assertLess(body.index('id="welcomePlannerLink"'), body.index('id="hsPracticeLink"'))
                                self.assertLess(body.index('id="hsPracticeLink"'), body.index('href="/camera-transparency"'))
                        finally:
                            connection.close()
            db.assert_not_called()

    def test_status_reports_configuration_and_access_without_key(self):
        self.assertEqual(self.request('/api/maps/status'), (200, {'enabled': True, 'access': 'pilot'}))
        with patch.object(server, 'FREE_TIER', True):
            self.assertEqual(self.request('/api/maps/status'), (200, {'enabled': True, 'access': 'account'}))
        with patch.object(server, 'MAPS_KEY', ''):
            self.assertEqual(self.request('/api/maps/status'), (
                200, {'enabled': False, 'access': 'pilot', 'reason': 'not_configured'}
            ))

    def test_mapping_requests_still_require_access(self):
        with patch.object(server, 'urlopen') as provider:
            self.assertEqual(self.request('/api/maps/geocode', {'q': 'Howard Lake'})[0], 403)
            self.assertEqual(self.request('/api/maps/geocode', {'q': 'Howard Lake'}, 'wrong code')[0], 403)
            provider.assert_not_called()

    def test_unconfigured_mapping_does_not_call_provider(self):
        with patch.object(server, 'MAPS_KEY', ''), patch.object(server, 'urlopen') as provider:
            for path, payload in (('/api/maps/geocode', {'q': 'Howard Lake'}),
                                  ('/api/maps/route', {'origin': '45,-94', 'destination': '46,-94', 'vehicle_mode': 'car'})):
                with self.subTest(path=path):
                    status, body = self.request(path, payload, server.CODE)
                    self.assertEqual(status, 503)
                    self.assertIn('not configured', body['error'])
            provider.assert_not_called()

    def test_bad_user_input_is_still_a_400(self):
        with patch.object(server, 'urlopen') as provider:
            self.assertEqual(self.request('/api/maps/geocode', {'q': []}, server.CODE)[0], 400)
            provider.assert_not_called()

    def test_route_requires_consistent_vehicle_mode_before_quota(self):
        base = {'origin': '45,-94', 'destination': '46,-94'}
        rig = {'length_ft': 40, 'height_ft': 13.5, 'width_ft': 8, 'weight_lb': 12000}
        invalid = [
            {}, {'vehicle_mode': ''}, {'vehicle_mode': None},
            {'vehicle_mode': ['car']}, {'vehicle_mode': 'unknown'},
            {'rig': rig}, {'vehicle_mode': 'car', 'rig': rig},
            {'vehicle_mode': 'trailer'}, {'vehicle_mode': 'rv_a', 'rig': {}},
            {'vehicle_mode': 'trailer', 'rig': dict(rig, height_ft=0)},
            {'vehicle_mode': 'trailer', 'rig': dict(rig, height_ft=True)},
        ]
        with patch.object(server, 'quota') as quota, patch.object(server, 'urlopen') as provider:
            for case in invalid:
                with self.subTest(case=case):
                    status, body = self.request('/api/maps/route', dict(base, **case), server.CODE)
                    self.assertEqual(status, 400)
                    self.assertTrue(body.get('error'))
            quota.assert_not_called()
            provider.assert_not_called()

    def test_all_supported_truck_modes_use_hgv_restrictions(self):
        base = {'origin': '45,-94', 'destination': '46,-94'}
        rig = {'length_ft': 40, 'height_ft': 13.5, 'width_ft': 8, 'weight_lb': 12000}
        response = {'features': [{'geometry': {'type': 'LineString', 'coordinates': [[-94,45],[-94,46]]},
                    'properties': {'summary': {'distance': 1000, 'duration': 60}}}]}
        calls = []
        def provider(req, timeout):
            calls.append((req.full_url, json.loads(req.data)))
            return io.BytesIO(json.dumps(response).encode())
        with patch.object(server, 'urlopen', side_effect=provider):
            for mode in sorted(server.vehicle_profiles.TRUCK_MODES):
                with self.subTest(mode=mode):
                    self.assertEqual(self.request('/api/maps/route', dict(base, vehicle_mode=mode, rig=rig), server.CODE)[0], 200)
                    url, body = calls[-1]
                    self.assertIn('/driving-hgv/', url)
                    restrictions = body['options']['profile_params']['restrictions']
                    self.assertAlmostEqual(restrictions['height'], 13.5 * 0.3048)
                    self.assertAlmostEqual(restrictions['weight'], 12000 * 0.00045359237)
            self.assertEqual(self.request('/api/maps/route', dict(base, vehicle_mode='car'), server.CODE)[0], 200)
            self.assertIn('/driving-car/', calls[-1][0])
            self.assertNotIn('options', calls[-1][1])

    def test_invalid_provider_responses_return_502(self):
        bodies = [b'not JSON', b'\xff', b'[]', b'null', b'{}', b'{"features":{}}',
                  b'{"features":null}', b'{"features":[{}]}', b'[' * 10000,
                  b'x' * (server.MAX_GEOCODER_BYTES + 1)]
        for index, body in enumerate(bodies):
            with self.subTest(case=index):
                status, result = self.geocode(body)
                self.assertEqual(status, 502)
                self.assertIn('mapping provider', result['error'])

    def test_invalid_features_are_skipped_when_a_valid_location_exists(self):
        features = [
            None, {}, {'geometry': {}}, {'properties': {'label': 'No geometry'}},
            point(None, [-94, 45]), point('   ', [-94, 45]), point('Short', [-94]),
            point('String', ['-94', 45]), point('Boolean', [True, 45]),
            point('Nonfinite', [float('nan'), 45]), point('Out of range', [-181, 45]),
            point('Out of range', [-94, 91]), point('Howard Lake, MN', [-94.07, 45.06, 310]),
        ]
        self.assertEqual(self.geocode(json.dumps({'features': features}).encode()), (200, {
            'items': [{'title': 'Howard Lake, MN', 'position': {'lat': 45.06, 'lng': -94.07}}]
        }))

    def test_empty_search_results_are_valid(self):
        self.assertEqual(self.geocode(b'{"features":[]}'), (200, {'items': []}))
