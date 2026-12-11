import io, json, sqlite3, unittest
from http.client import HTTPConnection
from unittest.mock import patch
import test_live_maps
import server
import beta_management as beta

class DB:
    def __init__(self):
        self.conn=sqlite3.connect(':memory:',check_same_thread=False)
        self.conn.execute('PRAGMA foreign_keys=ON')
        self.conn.execute('CREATE TABLE accounts(username TEXT PRIMARY KEY)')
        self.conn.executemany('INSERT INTO accounts VALUES (?)',[(x,) for x in ('owner','legacy','tester','other')])
        beta.init(self);self.conn.commit()
    def execute(self,sql,args=()):return self.conn.execute(sql.replace('%s','?'),args)
    def __enter__(self):return self
    def __exit__(self,t,v,tb):
        self.conn.rollback() if t else self.conn.commit()
    def rollback(self):self.conn.rollback()

class StorageTest(unittest.TestCase):
    def setUp(self):self.db=DB();self.addCleanup(self.db.conn.close);self.legacy=frozenset({'legacy'})
    def manage(self,user,action):return beta.manage(self.db,{'username':user,'action':action},'owner')[0]
    def test_registered_only_and_owner_protected(self):
        self.assertEqual(self.manage('missing','approve'),404)
        with self.assertRaises(ValueError):self.manage('owner','revoke')
        self.assertEqual(self.manage('TESTER','approve'),200);self.assertTrue(beta.enabled(self.db,'tester',self.legacy))
    def test_legacy_override_persistent(self):
        self.assertTrue(beta.enabled(self.db,'legacy',self.legacy));self.manage('legacy','revoke');self.assertFalse(beta.enabled(self.db,'legacy',self.legacy));self.manage('legacy','approve');self.assertTrue(beta.enabled(self.db,'legacy',self.legacy))
    def test_opt_in_counts_and_clear(self):
        self.manage('tester','approve');beta.record_route(self.db,'tester');self.assertEqual(beta.own_status(self.db,'tester',self.legacy)['route_count'],0)
        beta.consent(self.db,'tester',{'consent':True},self.legacy);beta.record_route(self.db,'tester');self.assertEqual(beta.own_status(self.db,'tester',self.legacy)['route_count'],1)
        self.manage('tester','revoke');beta.record_route(self.db,'tester');self.assertEqual(beta.own_status(self.db,'tester',self.legacy)['route_count'],1)
        beta.consent(self.db,'tester',{'consent':False},self.legacy);self.assertEqual(beta.own_status(self.db,'tester',self.legacy)['route_count'],0);self.assertIsNone(beta.own_status(self.db,'tester',self.legacy)['last_route_day'])
    def test_regular_user_cannot_opt_in_or_self_approve(self):
        self.assertEqual(beta.consent(self.db,'other',{'consent':True},self.legacy)[0],403)
        beta.consent(self.db,'other',{'consent':False},self.legacy);self.assertNotIn('other',[x['username'] for x in beta.list_members(self.db,self.legacy,'owner')])
        with self.assertRaises(ValueError):beta.consent(self.db,'other',{'consent':True,'username':'tester'},self.legacy)
    def test_feedback_attribution_and_own_delete(self):
        self.manage('tester','approve');p={'category':'safety','rating':3,'note':'Test warning unclear'}
        self.assertEqual(beta.feedback(self.db,'tester',p,self.legacy)[0],201);self.assertEqual(beta.feedback(self.db,'legacy',p,self.legacy)[0],201);self.assertEqual(beta.feedback(self.db,'other',p,self.legacy)[0],403)
        with self.assertRaises(ValueError):beta.feedback(self.db,'tester',dict(p,username='legacy'),self.legacy)
        beta.delete_feedback(self.db,'tester');self.assertEqual([r['username'] for r in beta.recent_feedback(self.db)],['legacy'])
    def test_legacy_opt_in(self):
        beta.consent(self.db,'legacy',{'consent':True},self.legacy);beta.record_route(self.db,'legacy');self.assertEqual(beta.own_status(self.db,'legacy',self.legacy)['route_count'],1)

class EndpointTest(unittest.TestCase):
    setUpClass=classmethod(test_live_maps.MappingEndpointsTest.setUpClass.__func__)
    def setUp(self):
        self.db=DB();self.addCleanup(self.db.conn.close)
        for name,value in [('FREE_TIER',True),('BETA_MANAGEMENT',True),('FLEET_PREVIEW',True),('PROFILE_PREVIEW',False),('OWNER_USERNAME','owner'),('BETA_TESTERS',frozenset({'legacy'})),('MAPS_KEY','test'),('connect',lambda:self.db),('allow',lambda *args:True), ('allow_all', lambda *_: True),('quota',lambda *_: True)]:
            p=patch.object(server,name,value);p.start();self.addCleanup(p.stop)
        p=patch.object(server.accounts,'session_user',return_value='owner');self.session=p.start();self.addCleanup(p.stop)
        # Simulate a previously verified owner session; the MFA verifier has separate tests.
        p=patch.object(server.owner_mfa,'granted',return_value=True);self.grant=p.start();self.addCleanup(p.stop)
        p=patch.object(server.owner_audit,'record');self.audit=p.start();self.addCleanup(p.stop)
    def request(self,path,payload=None,key=None,cross=False):
        c=HTTPConnection('127.0.0.1',self.http.server_port,timeout=5)
        headers={'Content-Type':'application/json'}
        if key is not None:headers['X-Admin-Key']=key
        if cross:headers['Sec-Fetch-Site']='cross-site'
        try:
            c.request('GET' if payload is None else 'POST',path,None if payload is None else json.dumps(payload),headers)
            r=c.getresponse();return r.status,json.loads(r.read()),r.getheader('X-Routes-Remaining')
        finally:c.close()
    def test_owner_and_key_both_required(self):
        for user,key,status in [(None,server.ADMIN,401),('tester',server.ADMIN,403),('owner','bad',403),('owner',server.ADMIN,200)]:
            self.session.return_value=user;self.assertEqual(self.request('/api/beta/members',key=key)[0],status)
    def test_owner_without_mfa_cannot_read_or_manage(self):
        self.grant.return_value=False
        self.assertEqual(self.request('/api/beta/members',key=server.ADMIN)[0],403)
        self.assertEqual(self.request('/api/beta/manage',{'username':'tester','action':'approve'},server.ADMIN)[0],403)
        self.assertFalse(beta.enabled(self.db,'tester',server.BETA_TESTERS))
    def test_cross_site_mutation(self):
        self.assertEqual(self.request('/api/beta/manage',{'username':'tester','action':'approve'},server.ADMIN,True)[0],403)
        self.assertFalse(beta.enabled(self.db,'tester',server.BETA_TESTERS))
    def test_approval_affects_account_and_route_and_revocation(self):
        self.assertEqual(self.request('/api/beta/manage',{'username':'tester','action':'approve'},server.ADMIN)[0],200)
        self.session.return_value='tester';body=self.request('/api/account')[1];self.assertTrue(body['beta_tester']);self.assertFalse(body['owner']);self.assertIsNone(body['remaining']);self.assertTrue(body['vehicle_profiles'])
        self.assertTrue(body['beta_program'])
        self.assertEqual(self.request('/api/beta/consent',{'consent':True})[0],200)
        route={'features':[{'properties':{'summary':{'distance':100,'duration':30}},'geometry':{'type':'LineString','coordinates':[[-94,45],[-94,46]]}}]}
        p={'origin':'45,-94','destination':'46,-94', 'vehicle_mode': 'car'}
        with patch.object(server,'urlopen',return_value=io.BytesIO(json.dumps(route).encode())),patch.object(server.accounts,'use_route') as use:
            self.assertEqual(self.request('/api/maps/route',p)[::2],(200,'unlimited'));use.assert_not_called()
        self.assertEqual(self.request('/api/beta/self')[1]['route_count'],1)
        self.session.return_value='owner';self.assertEqual(self.request('/api/beta/manage',{'username':'tester','action':'revoke'},server.ADMIN)[0],200)
        self.session.return_value='tester'
        with patch.object(server.accounts,'remaining',return_value=2):
            body=self.request('/api/account')[1];self.assertFalse(body['beta_tester']);self.assertEqual(body['remaining'],2);self.assertFalse(body['vehicle_profiles'])
            self.assertFalse(body['beta_program'])
        self.assertEqual(self.request('/api/fleet')[0],403);self.assertEqual(self.request('/api/vehicle-profiles')[0],404)
    def test_owner_unaffected(self):
        body=self.request('/api/account')[1];self.assertTrue(body['owner']);self.assertIsNone(body['limit']);self.assertFalse(body['beta_tester'])
        self.assertTrue(body['beta_program'])
    def test_beta_program_link_requires_beta_management_and_a_session(self):
        self.session.return_value = 'legacy'
        with patch.object(server, 'BETA_MANAGEMENT', False):
            body = self.request('/api/account')[1]
            self.assertTrue(body['beta_tester'])
            self.assertFalse(body['beta_program'])
        self.session.return_value = None
        self.assertNotIn('beta_program', self.request('/api/account')[1])
    def test_regular_cannot_manage_or_submit_feedback(self):
        self.session.return_value='other'
        self.assertEqual(self.request('/api/beta/manage',{'username':'other','action':'approve'},server.ADMIN)[0],403)
        self.assertEqual(self.request('/api/beta/feedback',{'category':'safety','rating':1,'note':'x'})[0],403)

    def test_approved_tester_feedback_appears_in_owner_list(self):
        approval = {'username': 'tester', 'action': 'approve'}
        self.assertEqual(self.request('/api/beta/manage', approval, server.ADMIN)[0], 200)

        self.session.return_value = 'tester'
        feedback = {'category': 'usability', 'rating': 4, 'note': 'The signup instructions were clear.'}
        status, receipt, _ = self.request('/api/beta/feedback', feedback)
        self.assertEqual((status, receipt), (201, {'received': True}))

        self.session.return_value = 'owner'
        status, results, _ = self.request('/api/beta/members', key=server.ADMIN)
        self.assertEqual(status, 200)
        self.assertEqual(len(results['feedback']), 1)
        entry = results['feedback'][0]
        self.assertEqual(entry['username'], 'tester')
        self.assertEqual({field: entry[field] for field in feedback}, feedback)
