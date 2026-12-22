import datetime as dt
from pathlib import Path
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch

import adsb_observatory as obs
import aircraft_history as history
import adsb_radar as radar
from royal_sdr import App

T=dt.datetime(2026,12,20,12,tzinfo=dt.timezone.utc).timestamp()
RX=(43.68,-79.63)


def plane(ident='abc123',lat=43.9,lon=-79.63,**kwargs):
    row=dict(hex=ident,lat=lat,lon=lon,seen=.1,seen_pos=.1,flight='ACA123')
    row.update(kwargs)
    return row


class CoverageTests(unittest.TestCase):
    def test_only_manual_or_fresh_gps(self):
        for loc in (None,obs.ReceiverLocation('airport',*RX,T-1),
                    obs.ReceiverLocation('wifi',*RX,T-1),
                    obs.ReceiverLocation('gps',*RX,T-20,T-11),
                    obs.ReceiverLocation('manual',90.1,0,T-1),
                    obs.ReceiverLocation('manual',*RX,T+1)):
            self.assertEqual(obs.coverage_samples([plane()],T,loc,T),[])
        for loc in (obs.ReceiverLocation('manual',*RX,T-1),
                    obs.ReceiverLocation('gps',*RX,T-1,T)):
            samples=obs.coverage_samples([plane()],T,loc,T)
            self.assertEqual(len(samples),1)
            self.assertAlmostEqual(samples[0]['distance'],radar.relative(RX,(43.9,-79.63))[0])
            self.assertEqual(samples[0]['sector'],0)

    def test_reject_missing_stale_derived_and_pre_activation_positions(self):
        loc=obs.ReceiverLocation('manual',*RX,T-1)
        rows=[plane('000001',seen_pos=None),plane('000002',seen_pos=6),
              plane('000003',seen=11),plane('000004',lat=91),
              plane('000005',type='mlat'),plane('000006',tisb=['lat','lon']),
              plane('000007',seen_pos=2),plane('000008',lat=0,lon=0),
              plane('000009',seen_pos=True),plane('00000a',seen='nan'),
              plane('00000b',seen_pos=-1)]
        self.assertEqual(obs.coverage_samples(rows,T,loc,T),[])
        self.assertEqual(obs.coverage_samples([plane()],T,loc,T+6),[])
        gps=obs.ReceiverLocation('gps',*RX,T-20,T-6)
        self.assertEqual(obs.coverage_samples([plane()],T,gps,T),[])
        self.assertEqual(len(obs.coverage_samples([plane(),plane()],T,loc,T)),1)

    def test_sites_records_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'history.sqlite3'
            archive=history.HistoryDB(path=path); store=obs.ObservatoryStore(archive)
            rows=[plane(),plane('123456',lat=None,lon=None)]
            archive.record(rows,T)
            # Airport and Wi-Fi are explicitly ineligible, even with real coordinates.
            store.capture(rows,T,obs.ReceiverLocation('airport',*RX,T-1),T)
            self.assertEqual(store.sites(),[])
            self.assertIsNone(store.records(T)['range'])
            self.assertEqual(store.records(T)['unique'],2)
            self.assertEqual(store.records(T)['peak_aircraft'][0],2)
            manual=obs.ReceiverLocation('manual',*RX,T)
            store.capture(rows,T+1,manual,T+1)
            store.capture(rows,T+2,manual,T+2)
            # Farther aircraft subsequently updates max, not existing dates.
            store.capture([plane(lat=44.1)],T+3,manual,T+3)
            s=store.sites()[0]
            self.assertEqual(s['source'],'manual')
            self.assertAlmostEqual(s['max_range'],radar.relative(RX,(44.1,-79.63))[0])
            self.assertEqual(s['max_rx_lat'],RX[0]);self.assertEqual(s['max_air_lat'],44.1)
            self.assertEqual(sum(r['samples'] for r in store.cells(s['id'])),3)
            peak=s['max_range']
            # No coordinate source: neither range nor cells may change.
            store.capture([plane(lat=46)],T+4,None,T+4)
            self.assertEqual(store.sites()[0]['max_range'],peak)
            store.capture(rows,T+5,obs.ReceiverLocation('manual',43.7,-79.63,T+4),T+5)
            self.assertEqual(len(store.sites()),2)
            gps=obs.ReceiverLocation('gps',*RX,T+5,T+6)
            store.capture(rows,T+6,gps,T+6)
            # GPS jitter shares a site but exact sample coordinates calculate range.
            store.capture(rows,T+7,obs.ReceiverLocation('gps',43.6801,-79.63,T+5,T+7),T+7)
            self.assertEqual(len(store.sites()),3)
            store.capture(rows,T+8,obs.ReceiverLocation('gps',43.69,-79.63,T+5,T+8),T+8)
            self.assertEqual(len(store.sites()),4)
            store.capture(rows,T+30,gps,T+30)
            self.assertEqual(len(store.sites()),4)
            self.assertEqual(store.records(T)['longest_session'][0],8)
            store.reset_session()
            store.capture(rows,T+31,None,T+31)
            self.assertEqual(store.records(T)['longest_session'][0],8)
            archive.close()
            archive=history.HistoryDB(path=path); store=obs.ObservatoryStore(archive)
            self.assertEqual(len(store.sites()),4)
            self.assertAlmostEqual(store.records(T)['range']['max_range'],peak)
            self.assertEqual(store.records(T)['unique'],2)
            self.assertEqual(store.records(T)['best_day'],('2026-12-20',2))
            archive.close()

    def test_cached_position_not_counted_twice(self):
        db=history.HistoryDB(demo=True); store=obs.ObservatoryStore(db)
        loc=obs.ReceiverLocation('manual',*RX,T-1)
        store.capture([plane()],T,loc,T)
        store.capture([plane(seen_pos=1.1)],T+1,loc,T+1)
        store.capture([plane()],T+1,loc,T+1)   # repeated JSON snapshot
        self.assertEqual(sum(c['samples'] for c in store.cells(store.sites()[0]['id'])),1)
        db.close()

    def test_collection_optional_metadata_and_existing_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'catalog.sqlite3'
            with sqlite3.connect(path) as c:
                c.execute('CREATE TABLE aircraft(hex TEXT,registration TEXT,type_code TEXT,model TEXT)')
                c.execute('CREATE TABLE airlines(icao TEXT,name TEXT,iata TEXT)')
                c.execute('INSERT INTO aircraft VALUES(?,?,?,?)',('ABC123','C-FABC','B789','Boeing 787-9'))
                c.execute('INSERT INTO airlines VALUES(?,?,?)',('ZZZ','Example Airline','ZZ'))
            db=history.HistoryDB(demo=True);db.record([plane(),plane('123456',flight='ZZZ23',t='A320')],T)
            store=obs.ObservatoryStore(db)
            self.assertEqual(store.sites(),[])  # no historical spatial backfill
            collection={r['address']:r for r in store.collection(path)}
            self.assertEqual(collection['abc123']['model'],'Boeing 787-9')
            self.assertEqual(collection['abc123']['registration'],'C-FABC')
            self.assertEqual(collection['abc123']['airline'],'Air Canada')
            self.assertEqual(collection['123456']['type_code'],'A320')
            self.assertEqual(collection['123456']['airline'],'Example Airline')
            db.close()


class ObservatoryUITests(unittest.TestCase):
    def setUp(self):
        a=App.__new__(App)
        a.demo=True;a.b=Mock(mode='adsb')
        a.radar_center=(43.68,-79.63);a.radar_history=Mock(tracks={});a.radar_sample_at=0
        a.b.aircraft.return_value={'aircraft':[plane(t='B789')]}
        a.air_history=history.HistoryPage(a)
        a.air_info=SimpleNamespace(local=SimpleNamespace(path=Path('/nonexistent/catalog')))
        a.observatory=obs.ObservatoryPage(a,a.air_history.db)
        a.s=SimpleNamespace(getmaxyx=lambda:(24,78))
        a.header=Mock();a.put=Mock();a.hint=Mock();a.prompt=Mock(return_value='43.68,-79.63')
        a.page='adsb';a.gain_trial=False;a.radar_view=True
        self.a=a
    def tearDown(self): self.a.air_history.close()
    def test_integration_no_airport_center_leak_and_tabs(self):
        a=self.a;o=a.observatory
        with patch('royal_sdr.time.time',return_value=T),patch('royal_sdr.time.monotonic',return_value=10):
            a.update_radar_history()
            self.assertEqual(o.store.sites(),[])
            self.assertEqual(o.store.records(T)['unique'],1)
            a.adsb_key('x');self.assertEqual(a.page,'observatory')
            o.draw()
            self.assertEqual(o.groups()[0][0],'B789')
            a.key('\n');self.assertEqual(o.detail,'B789')
            a.key('\x1b');self.assertEqual(a.page,'observatory')
            a.key('2');a.key('l');self.assertEqual(o.source,'manual')
        with patch('royal_sdr.time.time',return_value=T+2),patch('royal_sdr.time.monotonic',return_value=12):
            a.update_radar_history();o.refresh()
            self.assertEqual(len(o.sites),1);self.assertEqual(o.sites[0]['source'],'manual')
            o.draw()
            self.assertIn('ACTIVE MANUAL',' '.join(str(c.args[2]) for c in a.put.call_args_list))
            a.key('3');o.draw()
            self.assertTrue(o.stats['range'])
            a.key('\x1b');self.assertEqual(a.page,'adsb')
            self.assertTrue(a.radar_view)
        a.b.mode='';a.update_radar_history()
        self.assertEqual(o.location.source,'manual')
        a.page='home';a.update_radar_history()
        self.assertIsNone(o.location)
    def test_direct_table_shortcuts_and_manual_validation(self):
        a=self.a;o=a.observatory;a.radar_view=False
        a.prompt.return_value='43.68 -79.63'
        with patch('royal_sdr.time.time',return_value=T):
            a.adsb_key('l')
            self.assertEqual(a.page,'observatory')
            self.assertEqual(o.tab,'2')
            self.assertEqual((o.location.lat,o.location.lon),RX)
            a.prompt.return_value='not a coordinate'
            o.key('l')
            self.assertEqual((o.location.lat,o.location.lon),RX)
            self.assertIn('Invalid coordinates',o.status)
            a.key('1')
            a.prompt.return_value='43.7,-79.6'
            a.key('l')
            self.assertEqual(o.tab,'2')
            self.assertEqual((o.location.lat,o.location.lon),(43.7,-79.6))
        a.key('\x1b')
        self.assertEqual(a.page,'adsb')
        with patch.object(o,'start_gps') as start:
            a.adsb_key('g')
            start.assert_called_once()
        self.assertEqual(a.page,'observatory')
        self.assertEqual(o.tab,'2')

    def test_location_setup_without_decoder_data_and_pending_gps(self):
        a=self.a;o=a.observatory;a.page='observatory';o.tab='2'
        a.b.mode=None
        with patch('royal_sdr.time.time',return_value=T):
            o.manual(*RX)
            a.update_radar_history()
            o.draw()
            self.assertIsNotNone(o.location)
            self.assertTrue(any('location accepted. ADS-B decoder is stopped' in str(c.args[2]) for c in a.put.call_args_list))
            self.assertEqual(o.store.sites(),[])
            # GPS events must be applied even before the decoder produces JSON.
            o.clear_location();o.source='gps';o.gps_pending=True;o.gps_next=float('inf')
            o.gps_queue.put((o.gps_token,(*RX,T),None))
            a.update_radar_history()
            self.assertEqual(o.location.source,'gps')
            self.assertEqual(o.store.sites(),[])
            a.b.mode='adsb';a.b.aircraft.return_value={}
            o.gps_queue.put((o.gps_token,None,'GPSD not running'))
            a.update_radar_history()
            self.assertIsNone(o.location)
            self.assertIn('GPSD not running',o.status)
            self.assertEqual(o.store.sites(),[])

    def test_coverage_diagnostics_explain_ineligible_samples(self):
        a=self.a;o=a.observatory;o.tab='2'
        with patch('royal_sdr.time.time',return_value=T):
            o.manual(*RX,now=T-1)
            o.capture([plane(seen_pos=None),plane('abcdef',seen_pos=6)],T,T)
            self.assertEqual(o.diagnostics['positioned'],2)
            self.assertEqual(o.diagnostics['missing_age'],1)
            self.assertEqual(o.diagnostics['stale'],1)
            self.assertEqual(o.diagnostics['eligible'],0)
            o.refresh();o.draw()
            self.assertTrue(any('2 positioned, 0 eligible' in str(c.args[2]) for c in a.put.call_args_list))
            self.assertEqual(o.store.sites(),[])

    def test_gps_expiration_and_failed_fix(self):
        o=self.a.observatory;o.source='gps';o.location=obs.ReceiverLocation('gps',*RX,T-20,T-11)
        self.assertFalse(o.location.usable(T))
        with patch.object(o,'poll_gps'):
            o.capture([plane()],T,T)
        self.assertEqual(o.store.sites(),[])
        o.gps_pending=True;o.gps_next=float('inf')
        o.gps_queue.put((o.gps_token,None,'no fix'))
        o.poll_gps()
        self.assertIsNone(o.location)
        self.assertIn('GPS unavailable: no fix',o.status)
        o.tab='2';o.draw()
        self.assertTrue(any('GPS unavailable: no fix' in str(c.args[2]) for c in self.a.put.call_args_list))

if __name__=='__main__': unittest.main()
