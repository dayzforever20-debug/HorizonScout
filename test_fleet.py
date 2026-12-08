import sqlite3
import unittest
from unittest.mock import patch, MagicMock
from http.client import HTTPConnection
import json
import fleet
import test_live_maps
import server

class Database:
    def __init__(self):
        self.conn=sqlite3.connect(':memory:')
        self.conn.execute('PRAGMA foreign_keys=ON')
        self.conn.create_function('char_length',1,len)
        self.conn.execute('CREATE TABLE accounts(username TEXT PRIMARY KEY)')
        self.conn.executemany('INSERT INTO accounts VALUES (?)',[('alpha',),('beta',),('gamma',)])
    def execute(self, sql, args=()):
        return self.conn.execute(sql.replace('%s','?'), args)

class FleetStorageTest(unittest.TestCase):
    def setUp(self):
        self.db=Database();self.addCleanup(self.db.conn.close);fleet.init(self.db)
    def test_isolation_and_duplicate_unit_across_companies(self):
        for user,name in [('alpha','Alpha Snow'),('beta','Beta Construction')]:
            self.assertEqual(fleet.create_company(self.db,user,{'name':name})[0],201)
            self.assertEqual(fleet.create_vehicle(self.db,user,{'unit':'truck-01','kind':'Truck'})[0],201)
        fleet.create_vehicle(self.db,'alpha',{'unit':'trailer-02','kind':'Trailer'})
        self.assertEqual(len(fleet.status(self.db,'alpha')['vehicles']),2)
        self.assertEqual(len(fleet.status(self.db,'beta')['vehicles']),1)
        self.assertEqual(fleet.status(self.db,'gamma'),{'company':None,'vehicles':[]})
    def test_cannot_forge_company_id(self):
        fleet.create_company(self.db,'alpha',{'name':'Alpha'})
        with self.assertRaises(ValueError):
            fleet.create_vehicle(self.db,'beta',{'unit':'A','kind':'Truck','company_id':fleet.status(self.db,'alpha')['company']['id']})
        self.assertEqual(fleet.status(self.db,'alpha')['vehicles'],[])
    def test_duplicates(self):
        self.assertEqual(fleet.create_company(self.db,'alpha',{'name':'Alpha'})[0],201)
        self.assertEqual(fleet.create_company(self.db,'alpha',{'name':'Other'})[0],409)
        self.assertEqual(fleet.create_vehicle(self.db,'alpha',{'unit':'a','kind':'Truck'})[0],201)
        self.assertEqual(fleet.create_vehicle(self.db,'alpha',{'unit':'A','kind':'Truck'})[0],409)
    def test_vehicle_requires_company(self):
        self.assertEqual(fleet.create_vehicle(self.db,'gamma',{'unit':'A','kind':'Truck'})[0],409)
    def test_validation(self):
        for bad in [{'name':''},{'name':42},{'name':'a\nb'},{'name':'x'*101}]:
            with self.assertRaises(ValueError):fleet.create_company(self.db,'alpha',bad)
        for bad in [{'unit':'','kind':'Truck'},{'unit':'A','kind':'Invalid'},{'unit':'A','kind':'Truck','manager':'beta'}]:
            with self.assertRaises(ValueError):fleet.create_vehicle(self.db,'alpha',bad)

class FleetEndpointTest(unittest.TestCase):
    setUpClass=classmethod(test_live_maps.MappingEndpointsTest.setUpClass.__func__)
    def setUp(self):
        self.db=MagicMock();self.db.__enter__.return_value=self.db
        for key,val in [('FREE_TIER',True),('FLEET_PREVIEW',True),('OWNER_USERNAME','alpha'),('BETA_TESTERS',frozenset({'beta'})),('connect',lambda:self.db),('allow',lambda *_:True)]:
            p=patch.object(server,key,val);p.start();self.addCleanup(p.stop)
        p=patch.object(server.accounts,'session_user',return_value='alpha');self.session=p.start();self.addCleanup(p.stop)
    def request(self,path='/api/fleet',payload=None,headers=None):
        c=HTTPConnection('127.0.0.1',self.http.server_port,timeout=5)
        try:
            c.request('POST' if payload is not None else 'GET',path,json.dumps(payload) if payload is not None else None,headers or {'Content-Type':'application/json'})
            r=c.getresponse();return r.status,json.loads(r.read())
        finally:c.close()
    def test_signed_out_and_unapproved_rejected(self):
        for user,status in [(None,401),('gamma',403)]:
            self.session.return_value=user
            with patch.object(fleet,'status') as fn:
                self.assertEqual(self.request()[0],status);fn.assert_not_called()
    def test_only_session_manager_passed(self):
        self.session.return_value='beta'
        with patch.object(fleet,'create_company',return_value=(201,{})) as fn:
            self.assertEqual(self.request('/api/fleet/company',{'name':'Beta'})[0],201)
            fn.assert_called_once_with(self.db,'beta',{'name':'Beta'})
    def test_cross_site_post_rejected(self):
        self.assertEqual(self.request('/api/fleet/company',{'name':'Alpha'},{'Content-Type':'application/json','Sec-Fetch-Site':'cross-site'})[0],403)
    def test_disabled_preview(self):
        with patch.object(server,'FLEET_PREVIEW',False):self.assertEqual(self.request()[0],404)
