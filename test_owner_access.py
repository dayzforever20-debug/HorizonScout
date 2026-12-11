import io
import json
import unittest
from http.client import HTTPConnection
from unittest.mock import MagicMock, patch
import test_live_maps
import server

class OwnerAccessTest(unittest.TestCase):
    setUpClass = classmethod(test_live_maps.MappingEndpointsTest.setUpClass.__func__)
    def setUp(self):
        for name, value in [('FREE_TIER', True), ('PROFILE_PREVIEW', False), ('OWNER_USERNAME', 'owner_test'), ('BETA_TESTERS', frozenset({'beta_test'})), ('MAPS_KEY','test-key'), ('allow',lambda *_: True), ('allow_all', lambda *_: True)]:
            p=patch.object(server,name,value);p.start();self.addCleanup(p.stop)
        self.db=MagicMock(); self.db.__enter__.return_value=self.db
        for target,value in [('connect',lambda:self.db),('quota',lambda *_: True)]:
            p=patch.object(server,target,value);p.start();self.addCleanup(p.stop)
        self.session=patch.object(server.accounts,'session_user',return_value='owner_test').start()
        self.addCleanup(patch.stopall)
    def request(self,path,payload=None,pilot_code=None):
        c=HTTPConnection('127.0.0.1',self.http.server_port,timeout=5)
        try:
            headers={'Content-Type':'application/json'}
            if pilot_code is not None: headers['X-Pilot-Code']=pilot_code
            c.request('GET' if payload is None else 'POST',path,None if payload is None else json.dumps(payload),headers)
            r=c.getresponse();return r.status,json.loads(r.read()),r.getheader('X-Routes-Remaining')
        finally:c.close()
    def route(self):
        data={'features':[{'properties':{'summary':{'distance':100,'duration':30}},'geometry':{'type':'LineString','coordinates':[[-94,45],[-94,46]]}}]}
        with patch.object(server,'urlopen',return_value=io.BytesIO(json.dumps(data).encode())):
            return self.request('/api/maps/route',{'origin':'45,-94','destination':'46,-94', 'vehicle_mode': 'car'})
    def test_owner_status(self):
        with patch.object(server.accounts,'remaining') as remaining:
            status,body,_=self.request('/api/account')
            self.assertEqual(status,200);self.assertTrue(body['owner']);self.assertIsNone(body['limit']);self.assertIsNone(body['remaining']);self.assertTrue(body['vehicle_profiles']);remaining.assert_not_called()
    def test_owner_route_no_monthly_charge(self):
        with patch.object(server.accounts,'use_route') as use:
            self.assertEqual(self.route()[::2],(200,'unlimited'));use.assert_not_called()
    def test_owner_still_subject_to_provider_quota(self):
        with patch.object(server,'quota',return_value=False):self.assertEqual(self.route()[0],429)
    def test_regular_user_keeps_limit(self):
        self.session.return_value='regular'
        with patch.object(server.accounts,'remaining',return_value=0),patch.object(server.accounts,'use_route',return_value=None):
            body=self.request('/api/account')[1];self.assertFalse(body['owner']);self.assertEqual(body['limit'],3);self.assertEqual(body['remaining'],0);self.assertFalse(body['vehicle_profiles']);self.assertEqual(self.route()[0],429)
    def test_regular_user_cannot_access_owner_profiles(self):
        self.session.return_value='regular';self.assertEqual(self.request('/api/vehicle-profiles')[0],404)
    def test_owner_profile_access(self):
        with patch.object(server.vehicle_profiles,'list_for_account',return_value=[]):self.assertEqual(self.request('/api/vehicle-profiles')[0],200)
    def test_signed_out_cannot_use_owner_routes(self):
        self.session.return_value=None;self.assertEqual(self.route()[0],401);self.assertIsNone(self.request('/api/account')[1]['username'])
    def test_reserved_owner_cannot_be_registered(self):
        with patch.object(server.accounts,'authenticate') as auth:
            self.assertEqual(self.request('/api/account/register',{'username':'Owner_Test','password':'test-password-123'})[0],409);auth.assert_not_called()
    def test_owner_invalid_route_rejected(self):
        with patch.object(server,'urlopen',return_value=io.BytesIO(b'{}')):
            self.assertEqual(self.request('/api/maps/route',{'origin':'45,-94','destination':'46,-94', 'vehicle_mode': 'car'})[0],502)

    def test_beta_status_not_owner(self):
        self.session.return_value = 'beta_test'
        status, body, _ = self.request('/api/account')
        self.assertEqual(status, 200)
        self.assertFalse(body['owner'])
        self.assertTrue(body['beta_tester'])
        self.assertIsNone(body['limit'])
        self.assertIsNone(body['remaining'])
        self.assertTrue(body['vehicle_profiles'])

    def test_beta_routes_bypass_monthly_limit_only(self):
        self.session.return_value = 'beta_test'
        with patch.object(server.accounts, 'use_route') as use:
            self.assertEqual(self.route()[::2], (200, 'unlimited'))
            use.assert_not_called()
        with patch.object(server, 'quota', return_value=False):
            self.assertEqual(self.route()[0], 429)

    def test_beta_profile_access(self):
        self.session.return_value = 'beta_test'
        with patch.object(server.vehicle_profiles, 'list_for_account', return_value=[]):
            self.assertEqual(self.request('/api/vehicle-profiles')[0], 200)

    def test_beta_cannot_access_admin_dashboard_data(self):
        self.session.return_value = 'beta_test'
        self.assertEqual(self.request('/api/results')[0], 403)

    def test_beta_name_reserved_after_approval(self):
        with patch.object(server.accounts, 'authenticate') as auth:
            self.assertEqual(self.request('/api/account/register', {'username':'Beta_Test','password':'test-password-123'})[0],409)
            auth.assert_not_called()

    def test_revoking_beta_access_restores_regular_limit(self):
        self.session.return_value = 'beta_test'
        with patch.object(server, 'BETA_TESTERS', frozenset()), patch.object(server.accounts,'remaining',return_value=2):
            body = self.request('/api/account')[1]
            self.assertFalse(body['beta_tester'])
            self.assertEqual(body['remaining'],2)
            self.assertFalse(body['vehicle_profiles'])

    def test_pilot_code_cannot_replace_account_authentication(self):
        self.session.return_value=None
        with patch.object(server,'urlopen') as provider, patch.object(server,'quota') as quota:
            for path,payload in [
                ('/api/maps/geocode',{'q':'Howard Lake'}),
                ('/api/maps/route',{'origin':'45,-94','destination':'46,-94','vehicle_mode':'car'})
            ]:
                self.assertEqual(self.request(path,payload,server.CODE)[0],401)
            provider.assert_not_called()
            quota.assert_not_called()

    def test_pilot_code_cannot_bypass_monthly_allowance(self):
        self.session.return_value='regular'
        payload={'origin':'45,-94','destination':'46,-94','vehicle_mode':'car'}
        with patch.object(server.accounts,'use_route',return_value=None) as use:
            self.assertEqual(self.request('/api/maps/route',payload,server.CODE)[0],429)
            use.assert_called_once()
