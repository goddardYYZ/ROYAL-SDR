import curses
import datetime as dt
import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import aircraft_history as history
from royal_sdr import App


STAMP=1700000000


class ArchiveTests(unittest.TestCase):
    def test_reopen_and_encounters(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'history'/'adsb-history.sqlite3'
            db=history.HistoryDB(path=path)
            raw=[dict(hex='C01234',flight='ACA123 ',seen=2,r='C-FABC',t='B789',
                      alt_baro=32000,gs=450,lat=43.6,lon=-79.7,seen_pos=4),
                 dict(hex='abc123',flight='UNPOS',seen=.5),
                 dict(hex='~ABCDEF',seen=5),
                 dict(hex='not-a-valid-address',seen=2),None]
            self.assertEqual(db.record(raw,STAMP),3)
            self.assertEqual(db.record(raw,STAMP),0)
            db.record([dict(raw[0],seen=12,seen_pos=14)],STAMP+10)  # old cached message
            total,_,rows=db.page()
            self.assertEqual(total,3)
            craft=next(r for r in rows if r['address']=='c01234')
            self.assertEqual(craft['first_seen'],STAMP-2)
            self.assertEqual(craft['last_seen'],STAMP-2)
            self.assertEqual(craft['encounters'],1)
            self.assertIn('~abcdef',{r['address'] for r in rows})
            self.assertIsNone(next(r for r in rows if r['address']=='abc123')['lat'])
            db.record([dict(hex='c01234',seen=1,flight='ACA456')],STAMP+60)
            db.close()
            self.assertTrue(path.is_file())
            db=history.HistoryDB(path=path)
            db.record([dict(hex='c01234',seen=1,flight='ACA789')],STAMP+360)
            craft,count,_,encounters=db.detail('c01234')
            self.assertEqual(count,2)
            self.assertEqual(craft['encounters'],2)
            self.assertEqual(craft['first_seen'],STAMP-2)
            self.assertEqual(craft['last_seen'],STAMP+359)
            self.assertEqual(craft['callsign'],'ACA789')
            self.assertEqual(craft['registration'],'C-FABC')
            self.assertEqual(craft['lat'],43.6)
            self.assertEqual(craft['pos_seen'],STAMP-4)
            self.assertEqual(encounters[0]['callsign'],'ACA789')
            self.assertEqual(encounters[1]['last_seen'],STAMP+59)
            db.close()

    def test_daily_sightings_across_midnight_and_restarts(self):
        midnight=dt.datetime(2026,12,20,tzinfo=dt.timezone.utc).timestamp()
        with tempfile.TemporaryDirectory() as tmp:
            dbpath=Path(tmp)/'archive.sqlite3'
            db=history.HistoryDB(path=dbpath)
            # Two decoded rows on different UTC dates in the same snapshot.
            db.record([dict(hex='ABC123',seen=2),dict(hex='abc123',seen=0)],midnight+1)
            db.record([dict(hex='abc123',seen=0)],midnight+20)
            db.record([dict(hex='abc123',seen=22)],midnight+21)
            db.record([dict(hex='abc123',seen=0)],midnight+30)
            craft,count,_,dates=db.detail('abc123',daily=True)
            self.assertEqual(count,2)
            self.assertEqual(craft['encounters'],1)
            self.assertEqual(craft['first_seen'],midnight-1)
            self.assertEqual(craft['last_seen'],midnight+30)
            self.assertEqual([(r['day'],r['first_seen'],r['last_seen']) for r in dates],
                             [('2026-12-20',midnight+1,midnight+30),
                              ('2026-12-19',midnight-1,midnight-1)])
            db.close()
            db=history.HistoryDB(path=dbpath)
            db.record([dict(hex='abc123',seen=0)],midnight+86400)
            self.assertEqual(db.first_seen_dates(['ABC123','ffff00','bad']),{'abc123':midnight-1})
            craft,count,_,dates=db.detail('abc123',daily=True)
            self.assertEqual(count,3)
            self.assertEqual(craft['encounters'],2)
            self.assertEqual([r['day'] for r in dates],['2026-12-21','2026-12-20','2026-12-19'])
            self.assertEqual(db.detail('abc123',offset=1,limit=1,daily=True)[3][0]['day'],'2026-12-20')
            self.assertEqual(db.detail('abc123')[1],2)
            db.close()

    def test_migrate_legacy_endpoints_without_inventing_missing_days(self):
        old=dt.datetime(2026,12,10,12,tzinfo=dt.timezone.utc).timestamp()
        far=old+5*86400; later=old+10*86400
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'old.sqlite3'
            conn=sqlite3.connect(path)
            conn.executescript(history.SCHEMA.split('CREATE TABLE IF NOT EXISTS sighting_dates')[0])
            conn.execute("""INSERT INTO aircraft(address,first_seen,last_seen,first_observed,last_observed,last_event,encounters)
                VALUES(?,?,?,?,?,?,?)""",('abcdef',old,later,old,later,later,2))
            for first,last in ((old,far),(later,later)):
                conn.execute("""INSERT INTO encounters(address,first_event,last_event,first_seen,last_seen,first_observed,last_observed)
                VALUES(?,?,?,?,?,?,?)""",('abcdef',first,last,first,last,first,last))
            conn.commit();conn.close()
            db=history.HistoryDB(path=path)
            self.assertEqual(db.first_seen_dates(['ABCDEF']),{'abcdef':old})
            craft,count,_,dates=db.detail('abcdef',daily=True)
            self.assertEqual(count,3)
            self.assertEqual([r['day'] for r in dates],['2026-12-20','2026-12-15','2026-12-10'])
            self.assertEqual(db.detail('abcdef')[1],2)
            self.assertEqual(craft['last_seen'],later)
            self.assertEqual(db.open().execute('PRAGMA user_version').fetchone()[0],1)
            db.close()
            # Reopening is idempotent and retains subsequent daily sightings.
            db=history.HistoryDB(path=path)
            db.record([dict(hex='abcdef',seen=0)],later+86400)
            self.assertEqual(db.detail('abcdef',daily=True)[1],4)
            self.assertEqual(db.first_seen_dates(['abcdef']),{'abcdef':old})
            db.close()

    def test_unknown_age_and_duplicate_rows(self):
        db=history.HistoryDB(demo=True)
        db.record([dict(hex='abcdef',seen=4,flight='OLD'),
                   dict(hex='ABCDEF',flight='UNKNOWN'),
                   dict(hex='abcdef',seen=1,flight='NEW'),
                   dict(hex='123456',seen='nan')],STAMP)
        _,_,rows=db.page()
        self.assertEqual(len(rows),2)
        craft,_,_,_=db.detail('abcdef')
        self.assertEqual(craft['last_seen'],STAMP-1)
        self.assertEqual(craft['callsign'],'NEW')
        self.assertEqual(craft['first_seen'],STAMP-4)
        craft,_,_,_=db.detail('123456')
        self.assertIsNone(craft['first_seen'])
        self.assertIsNone(craft['last_seen'])
        self.assertEqual(craft['first_observed'],STAMP)
        self.assertEqual(db.detail('123456',daily=True)[1],0)
        db.record([dict(hex='123456',seen=1)],STAMP+1)
        craft,_,_,_=db.detail('123456')
        self.assertEqual(craft['first_seen'],STAMP)
        db.close()

    def test_search_and_paging(self):
        db=history.HistoryDB(demo=True)
        db.record([dict(hex='111111',flight='ABC%1',seen=0,r='C-FABC',t='B789'),
                   dict(hex='222222',flight='ABC_2',seen=1),
                   dict(hex='333333',flight='ABCX3',seen=2)],STAMP)
        self.assertEqual(db.page('abc')[0],3)
        self.assertEqual(db.page('%')[0],1)
        self.assertEqual(db.page('_')[0],1)
        self.assertEqual(db.page('c-fabc')[0],1)
        self.assertEqual(db.page('b789')[0],1)
        self.assertEqual(db.page('222222')[0],1)
        total,offset,rows=db.page(offset=1,limit=1)
        self.assertEqual((total,offset,rows[0]['address']),(3,1,'222222'))
        self.assertEqual(db.page(offset=99,limit=1)[1],2)
        db.close()

    def test_demo_isolation_and_channel_path(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{
                'XDG_DATA_HOME':tmp,'ROYAL_SDR_CHANNEL':'kitty-testing'}):
            path=history.db_path()
            self.assertEqual(path,Path(tmp)/'royal-sdr-kitty-testing'/'adsb-history.sqlite3')
            db=history.HistoryDB(demo=True)
            db.record([dict(hex='123456',seen=0)],STAMP)
            self.assertEqual(db.page()[0],1)
            db.close()
            self.assertFalse(path.exists())
            self.assertFalse(path.parent.exists())
            with patch.dict(os.environ,{'ROYAL_SDR_CHANNEL':'kitty-main'}):
                self.assertNotEqual(history.db_path(),path)

    def test_stale_and_malformed_timestamps(self):
        self.assertEqual(history.snapshot_timestamp({'now':STAMP-2},STAMP-1,STAMP),STAMP-2)
        self.assertEqual(history.snapshot_timestamp({},STAMP-1,STAMP),STAMP-1)
        self.assertIsNone(history.snapshot_timestamp({'now':STAMP-61},STAMP,STAMP))
        self.assertIsNone(history.snapshot_timestamp({'now':STAMP},STAMP-61,STAMP))
        self.assertIsNone(history.snapshot_timestamp({'now':STAMP+6},STAMP,STAMP))
        self.assertIsNone(history.snapshot_timestamp({'now':STAMP},STAMP+6,STAMP))
        self.assertEqual(history.seen_at({'seen':1},STAMP),STAMP-1)
        for invalid in (None,-1,True,'nan','inf',STAMP+1):
            self.assertIsNone(history.seen_at({'seen':invalid},STAMP))
        self.assertEqual(history.utc(STAMP),'22:13:20')
        self.assertEqual(history.utc(STAMP,True),'2023-11-14 22:13:20')
        self.assertEqual(history.utc(None),'-')

    def test_utc_date_format(self):
        for month,abbr in enumerate(('JAN','FEB','MAR','APR','MAY','JUN','JUL','AUG','SEP','OCT','NOV','DEC'),1):
            stamp=dt.datetime(2026,month,3,23,59,59,tzinfo=dt.timezone.utc).timestamp()
            self.assertEqual(history.utc_date(stamp),f'03/{abbr}/2026')
        stamp=dt.datetime(2026,12,20,0,0,0,tzinfo=dt.timezone.utc).timestamp()
        self.assertEqual(history.utc_date(stamp),'20/DEC/2026')
        self.assertEqual(history.utc_date(stamp-1),'19/DEC/2026')
        for value in (None,'invalid',float('nan'),float('inf')):
            self.assertEqual(history.utc_date(value),'-')



class AppHistoryTests(unittest.TestCase):
    def setUp(self):
        self.app=App.__new__(App)
        self.app.demo=True
        self.app.b=Mock(mode='adsb')
        self.app.b.aircraft.return_value={'now':STAMP,'aircraft':[
            dict(hex='abcdef',seen=1,lat=0,lon=0),
            dict(hex='123456',seen=2),
            dict(hex='111111',seen=70)]}
        self.app.radar_history=Mock(tracks={})
        self.app.radar_sample_at=0
        self.app.radar_center=(0,0)
        self.app.air_history=history.HistoryPage(self.app)
        self.app.s=SimpleNamespace(getmaxyx=lambda:(24,78))
        self.app.put=Mock();self.app.hint=Mock();self.app.header=Mock()
        self.app.prompt=Mock(return_value='123456')
        self.app.gain_trial=False
        self.app.page='adsb'
        self.app.radar_view=True

    def tearDown(self):
        self.app.air_history.close()

    def test_capture_all_raw_rows_and_view_navigation(self):
        with patch('royal_sdr.time.time',return_value=STAMP),patch('royal_sdr.time.monotonic',return_value=10):
            self.app.update_radar_history()
            self.assertEqual(self.app.air_history.db.page()[0],3)
            rows=self.app.radar_snapshot()
            self.assertEqual({r['hex']:r['last_seen_at'] for r in rows},
                             {'abcdef':STAMP-1,'123456':STAMP-2})
        self.app.adsb_key('h')
        self.assertEqual(self.app.page,'airhistory')
        page=self.app.air_history
        self.assertEqual(page.total,3)
        page.draw()
        self.assertIn('AIRCRAFT HISTORY',self.app.header.call_args.args[0])
        self.app.key('f')
        self.assertEqual(page.total,1)
        self.app.key('\n')
        self.assertEqual(page.detail_address,'123456')
        page.draw()
        self.assertIn('ENCOUNTERS',self.app.header.call_args.args[0])
        self.app.key('d')
        self.assertTrue(page.show_dates)
        self.assertEqual(page.detail_total,1)
        page.draw()
        self.assertIn('DATES',self.app.header.call_args.args[0])
        self.assertTrue(any('14/NOV/2023' in call.args[2] for call in self.app.put.call_args_list))
        self.app.key('d')
        self.assertFalse(page.show_dates)
        self.assertEqual(page.detail_total,1)
        self.app.key('\x1b')
        self.assertIsNone(page.detail_address)
        self.app.key('\x1b')
        self.assertEqual(self.app.page,'adsb')
        self.assertTrue(self.app.radar_view)
        self.assertEqual(self.app.b.mode,'adsb')

    def test_live_snapshot_uses_decoder_clock_and_rejects_stale_data(self):
        self.app.demo=False
        with tempfile.TemporaryDirectory() as tmp:
            self.app.b.adsdir=Path(tmp)
            path=Path(tmp)/'aircraft.json'
            path.touch()
            os.utime(path,(STAMP,STAMP))
            with patch('royal_sdr.time.time',return_value=STAMP+5):
                self.assertEqual(self.app.radar_snapshot()[0]['last_seen_at'],STAMP-1)
            with patch('royal_sdr.time.time',return_value=STAMP+61):
                self.assertEqual(self.app.radar_snapshot(),[])
                self.app.update_radar_history()
                self.assertEqual(self.app.air_history.db.page()[0],0)

    def test_database_error_does_not_stop_receiver(self):
        page=self.app.air_history
        with patch.object(page.db,'record',side_effect=sqlite3.OperationalError('database locked')):
            page.capture([{'hex':'abcdef'}],STAMP)
        self.assertIn('database locked',page.error)
        self.assertEqual(self.app.b.mode,'adsb')

    def test_history_lookup_error_keeps_receiver_alive(self):
        page=self.app.air_history
        with patch.object(page.db,'first_seen_dates',side_effect=sqlite3.OperationalError('database locked')):
            self.assertEqual(page.first_seen_dates(['abcdef']),{})
        self.assertIn('History read failed',page.error)
        self.assertEqual(self.app.b.mode,'adsb')

    def test_list_does_not_overlap_footer(self):
        page=self.app.air_history
        page.db.record([dict(hex=f'{n:06x}',seen=0) for n in range(30)],STAMP)
        page.open()
        page.draw()
        self.assertEqual(len(page.rows),9)
        self.assertEqual([call.args[0] for call in self.app.put.call_args_list].count(19),1)
        page.key(curses.KEY_NPAGE)
        self.assertEqual(page.offset,9)
        page.key(curses.KEY_PPAGE)
        self.assertEqual(page.offset,0)


if __name__=='__main__':
    unittest.main()
