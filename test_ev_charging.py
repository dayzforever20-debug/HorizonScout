import io, json, unittest
from unittest.mock import patch
import ev_charging as ev
import test_live_maps
import server
import vehicle_profiles

P = dict(lat=45,lng=-93,radius=10,connector='J1772COMBO',level='dc_fast')
S = dict(station_name='Example charger',access_code='public',status_code='E',fuel_type_code='ELEC',latitude=45.01,longitude=-93.01,ev_connector_types=['J1772COMBO'],ev_dc_fast_num=2)

class EVTests(unittest.TestCase):
    def test_filters_and_bounds(self):
        for change in ({'lat':True},{'lat':float('nan')},{'lng':181},{'radius':100},{'connector':[]},{'level':'unknown'},{'api_key':'injection'}):
            with self.subTest(change=change), self.assertRaises(ValueError): ev.parse_query(dict(P,**change))
        q=ev.parse_query(P); self.assertEqual((q['access'],q['fuel_type'],q['status']),('public','ELEC','E'))
    def test_public_matching_stations_only(self):
        rows=[S,dict(S,access_code='private'),dict(S,status_code='T'),dict(S,ev_connector_types=['TESLA']),dict(S,ev_dc_fast_num=0),dict(S,latitude=49),dict(S,latitude=True),None]
        r=ev.normalize(json.dumps({'fuel_stations':rows}).encode(),ev.parse_query(P));self.assertEqual(len(r),1);self.assertGreater(r[0]['distance_mi'],0)
    def test_invalid_response_not_empty_success(self):
        for body in (b'null',b'{}',b'bad',b'x'*(ev.MAX_BYTES+1)):
            with self.assertRaises(ValueError):ev.normalize(body,ev.parse_query(P))
    def test_lookup(self):
        with patch.object(ev,'urlopen',return_value=io.BytesIO(json.dumps({'fuel_stations':[S]}).encode())) as fetch:
            self.assertEqual(len(ev.lookup(ev.parse_query(P),'test-key')),1)
            url=fetch.call_args.args[0];self.assertIn('developer.nlr.gov/',url);self.assertIn('api_key=test-key',url)
    def test_delivery_profile_modes(self):
        self.assertTrue({'cargo_van','box_truck','step_van','electric_van','electric_box_truck','delivery','trailer','winter'} <= vehicle_profiles.TRUCK_MODES)

class EVEndpointTests(test_live_maps.MappingEndpointsTest):
    def test_free_no_account_and_no_mapping_quota(self):
        with patch.dict(server.os.environ,{'AFDC_API_KEY':'test-key'}),patch.object(ev,'lookup',return_value=[]),patch.object(server,'quota',side_effect=AssertionError('must not consume route quota')):
            status,body=self.request('/api/ev/charging',P);self.assertEqual(status,200);self.assertFalse(body['live_availability'])
    def test_missing_key(self):
        with patch.dict(server.os.environ,{'AFDC_API_KEY':''}),patch.object(ev,'lookup') as lookup:
            self.assertEqual(self.request('/api/ev/charging',P)[0],503);lookup.assert_not_called()
    def test_invalid_request_and_rate_limit(self):
        with patch.dict(server.os.environ,{'AFDC_API_KEY':'test-key'}),patch.object(ev,'lookup') as lookup:
            self.assertEqual(self.request('/api/ev/charging',dict(P,radius=999))[0],400)
            with patch.object(server,'allow_all',return_value=False):self.assertEqual(self.request('/api/ev/charging',P)[0],429)
            lookup.assert_not_called()
    def test_provider_error(self):
        with patch.dict(server.os.environ,{'AFDC_API_KEY':'test-key'}),patch.object(ev,'lookup',side_effect=ValueError('invalid')):
            self.assertEqual(self.request('/api/ev/charging',P)[0],502)
# Reuse the existing HTTP fixture without running its inherited tests twice.
for name in vars(test_live_maps.MappingEndpointsTest):
    if name.startswith('test_'): setattr(EVEndpointTests,name,None)
