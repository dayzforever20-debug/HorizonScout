import io,json,unittest
from unittest.mock import patch
from urllib.error import HTTPError
import test_live_maps, server
class TerrainProviderTest(unittest.TestCase):
    setUpClass=classmethod(test_live_maps.MappingEndpointsTest.setUpClass.__func__)
    setUp=test_live_maps.MappingEndpointsTest.setUp
    request=test_live_maps.MappingEndpointsTest.request
    def call(self,fail=0,alternative=False,quota=None):
        calls=[]
        def provider(req,timeout):
            calls.append(json.loads(req.data))
            if len(calls)<=fail:raise HTTPError(req.full_url,400,'unsupported',{},None)
            return io.BytesIO(json.dumps({'features':[{'geometry':{'type':'LineString','coordinates':[[-94,45,200],[-94,45.01,300]]},'properties':{'summary':{'distance':1000,'duration':60}}}]}).encode())
        with patch.object(server,'urlopen',side_effect=provider),patch.object(server,'quota',side_effect=quota or [True]*4):
            status,body=self.request('/api/maps/route',{'origin':'45,-94','destination':'46,-94', 'vehicle_mode': 'car','alternatives':alternative},server.CODE)
        return status,body,calls
    def test_elevation_requested(self):
        status,body,calls=self.call();self.assertEqual(status,200);self.assertTrue(calls[0]['elevation']);self.assertEqual(body['features'][0]['geometry']['coordinates'][1][2],300)
    def test_fallback_keeps_alternative_request(self):
        status,_,calls=self.call(fail=1,alternative=True);self.assertEqual(status,200);self.assertNotIn('elevation',calls[1]);self.assertIn('alternative_routes',calls[1]);self.assertEqual(calls[0]['coordinates'],calls[1]['coordinates'])
    def test_fallback_both_optional_fields(self):
        status,_,calls=self.call(fail=2,alternative=True);self.assertEqual(status,200);self.assertNotIn('alternative_routes',calls[2]);self.assertNotIn('elevation',calls[2])
    def test_fallback_respects_quota(self):
        status,_,calls=self.call(fail=1,quota=[True,False]);self.assertEqual(status,429);self.assertEqual(len(calls),1)
