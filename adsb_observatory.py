"""Local ADS-B collection, receiver coverage and monitoring records.

Coverage requires explicit receiver coordinates, never a radar airport.
The archive stores bounded polar bins, not raw flight paths.
"""
import curses
import datetime as dt
import json
import math
import queue
import re
import socket
import sqlite3
import threading
import time
from collections import Counter
from contextlib import closing
from dataclasses import dataclass

import adsb_radar as radar
import aircraft_history as history
from aircraft_info import AIRLINES, clean

SECTOR_DEG=15
RING_KM=10
MAX_RANGE_KM=1000
GPS_MAX_AGE=10
POSITION_MAX_AGE=5
SITE_RADIUS_KM=.1
SCHEMA="""
CREATE TABLE IF NOT EXISTS coverage_sites (
 id INTEGER PRIMARY KEY, source TEXT NOT NULL CHECK(source IN ('manual','gps')),
 lat REAL NOT NULL, lon REAL NOT NULL, created REAL NOT NULL,
 last_seen REAL, max_range REAL, max_address TEXT, max_stamp REAL, max_bearing REAL,
 max_rx_lat REAL, max_rx_lon REAL, max_air_lat REAL, max_air_lon REAL
);
CREATE TABLE IF NOT EXISTS coverage_cells (
 site INTEGER NOT NULL REFERENCES coverage_sites(id) ON DELETE CASCADE,
 sector INTEGER NOT NULL, ring INTEGER NOT NULL,
 samples INTEGER NOT NULL, first_seen REAL NOT NULL, last_seen REAL NOT NULL,
 PRIMARY KEY(site,sector,ring)
);
CREATE INDEX IF NOT EXISTS observatory_sighting_day ON sighting_dates(day);
CREATE INDEX IF NOT EXISTS observatory_first_seen ON aircraft(first_seen);
CREATE TABLE IF NOT EXISTS observatory_records (
 name TEXT PRIMARY KEY, value REAL NOT NULL, stamp REAL NOT NULL
);
"""


@dataclass(frozen=True)
class ReceiverLocation:
    source: str
    lat: float
    lon: float
    since: float
    fix_time: float = None

    def usable(self,now):
        try:
            radar.position(self.lat,self.lon)
            if history.number(self.since) is None or self.since>now: return False
            if self.source=='manual': return True
            return (self.source=='gps' and history.number(self.fix_time) is not None
                    and -1<=now-self.fix_time<=GPS_MAX_AGE)
        except (TypeError,ValueError,OverflowError): return False


def gps_receiver_fix(timeout=5):
    """GPSD only, with a recent timestamped 2D/3D fix. No Wi-Fi fallback."""
    deadline=time.monotonic()+timeout
    with socket.create_connection(('127.0.0.1',2947),timeout=min(3,timeout)) as sock:
        sock.sendall(b'?WATCH={"enable":true,"json":true};\n')
        pending=b''
        while time.monotonic()<deadline:
            sock.settimeout(max(.01,deadline-time.monotonic()))
            chunk=sock.recv(8192)
            if not chunk: break
            pending+=chunk
            while b'\n' in pending:
                line,pending=pending.split(b'\n',1)
                try:
                    r=json.loads(line)
                    if r.get('class')!='TPV' or r.get('mode',0)<2: continue
                    lat,lon=radar.position(r['lat'],r['lon'])
                    t=dt.datetime.fromisoformat(r['time'].replace('Z','+00:00'))
                    if t.tzinfo is None: continue
                    stamp=t.timestamp()
                    if -1<=time.time()-stamp<=GPS_MAX_AGE: return lat,lon,stamp
                except (ValueError,TypeError,KeyError,AttributeError,OverflowError,OSError): continue
            if len(pending)>65536: pending=b''
    raise RuntimeError('No recent GPSD fix. Connect GPS or enter receiver coordinates.')


def coverage_samples(rows,stamp,location,now,diagnostics=None):
    """Only valid, fresh reported aircraft positions with an eligible receiver fix."""
    if not isinstance(location,ReceiverLocation) or not location.usable(now): return []
    if history.number(stamp) is None or not -1<=now-stamp<=POSITION_MAX_AGE: return []
    d=diagnostics if diagnostics is not None else {}
    result={}
    for a in rows:
        if not isinstance(a,dict): continue
        ident=history.text_field(a.get('hex'),12).lower()
        if not history.ADDRESS.fullmatch(ident): continue
        try: lat,lon=radar.position(a.get('lat'),a.get('lon'))
        except (ValueError,TypeError,OverflowError):
            d['unpositioned']=d.get('unpositioned',0)+1
            continue
        d['positioned']=d.get('positioned',0)+1
        # Derived positions (MLAT/TIS-B) are not direct coverage evidence.
        typ=str(a.get('type','')).lower()
        derived=typ.startswith(('mlat','tisb')) or any(isinstance(a.get(k),(tuple,list)) and any(v in a[k] for v in ('lat','lon')) for k in ('mlat','tisb'))
        if derived:
            d['derived']=d.get('derived',0)+1; continue
        pos_age=history.number(a.get('seen_pos')); age=history.number(a.get('seen'))
        if pos_age is None or age is None:
            d['missing_age']=d.get('missing_age',0)+1; continue
        if not (0<=pos_age<=POSITION_MAX_AGE and 0<=age<=10):
            d['stale']=d.get('stale',0)+1; continue
        heard=stamp-pos_age
        if heard<location.since or now-heard>POSITION_MAX_AGE:
            d['stale']=d.get('stale',0)+1; continue
        if location.source=='gps' and abs(heard-location.fix_time)>POSITION_MAX_AGE:
            d['stale']=d.get('stale',0)+1; continue
        distance,bearing=radar.relative((location.lat,location.lon),(lat,lon))
        if not 0<=distance<=MAX_RANGE_KM:
            d['outlier']=d.get('outlier',0)+1; continue
        old=result.get(ident)
        if old is None or heard>old['stamp']:
            result[ident]=dict(address=ident,lat=lat,lon=lon,stamp=heard,distance=distance,bearing=bearing,
                               sector=int(bearing//SECTOR_DEG),ring=min(MAX_RANGE_KM//RING_KM-1,int(distance//RING_KM)))
    return list(result.values())


class ObservatoryStore:
    def __init__(self,archive):
        self.archive=archive; self.conn=None
        self.site=None; self.last_positions={}
        self.last_snapshot=None; self.session_start=None

    def db(self):
        db=self.archive.open()
        if self.conn is not db:
            db.executescript(SCHEMA)
            self.conn=db
            self.site=None; self.last_positions={}
        return db

    def reset_session(self):
        self.last_snapshot=None; self.session_start=None
        self.site=None; self.last_positions={}

    def reset_location(self):
        self.site=None; self.last_positions={}

    def _site(self,db,location,stamp):
        limit=SITE_RADIUS_KM if location.source=='gps' else .002
        if self.site and self.site['source']==location.source:
            if radar.relative((self.site['lat'],self.site['lon']),(location.lat,location.lon))[0]<=limit:
                return self.site
        matches=[]
        for row in db.execute('SELECT id,source,lat,lon FROM coverage_sites WHERE source=?',(location.source,)):
            distance=radar.relative((row['lat'],row['lon']),(location.lat,location.lon))[0]
            if distance<=limit: matches.append((distance,row['id'],dict(row)))
        if matches: self.site=min(matches,key=lambda r:(r[0],r[1]))[2]
        else:
            cur=db.execute('INSERT INTO coverage_sites(source,lat,lon,created) VALUES(?,?,?,?)',
                           (location.source,location.lat,location.lon,stamp))
            self.site=dict(id=cur.lastrowid,source=location.source,lat=location.lat,lon=location.lon)
        self.last_positions={}
        return self.site

    def _record(self,db,name,value,stamp):
        db.execute("""INSERT INTO observatory_records(name,value,stamp) VALUES(?,?,?)
            ON CONFLICT(name) DO UPDATE SET value=excluded.value,stamp=excluded.stamp
            WHERE excluded.value>observatory_records.value""",(name,value,stamp))

    def capture(self,rows,stamp,location,now):
        """Count fresh aircraft without coordinates; spatial stats require location."""
        if history.number(stamp) is None or not -1<=now-stamp<=POSITION_MAX_AGE: return
        if stamp==self.last_snapshot: return
        if self.last_snapshot is None or not 0<stamp-self.last_snapshot<=10: self.session_start=stamp
        if self.session_start is None: self.session_start=stamp
        tracked=set()
        for raw in rows:
            if not isinstance(raw,dict): continue
            age=history.number(raw.get('seen')); ident=history.text_field(raw.get('hex'),12).lower()
            if history.ADDRESS.fullmatch(ident) and age is not None and 0<=age<10 and now-stamp+age<10: tracked.add(ident)
        diagnostics={'stamp':stamp,'tracked':len(tracked)}
        samples=coverage_samples(rows,stamp,location,now,diagnostics)
        diagnostics['eligible']=len(samples)
        db=self.db()
        try:
            with db:
                self._record(db,'peak_aircraft',len(tracked),stamp)
                self._record(db,'longest_session',max(0,stamp-self.session_start),stamp)
                if samples:
                    site=self._site(db,location,stamp); site_id=site['id']; fresh={}
                    for s in samples:
                        prev=self.last_positions.get(s['address'])
                        fresh[s['address']]=(s['stamp'],s['lat'],s['lon'])
                        if prev and s['stamp']<=prev[0]+.25 and (s['lat'],s['lon'])==prev[1:]: continue
                        db.execute("""INSERT INTO coverage_cells(site,sector,ring,samples,first_seen,last_seen)
                            VALUES(?,?,?,1,?,?) ON CONFLICT(site,sector,ring) DO UPDATE SET
                            samples=samples+1,first_seen=MIN(first_seen,excluded.first_seen),
                            last_seen=MAX(last_seen,excluded.last_seen)""",(site_id,s['sector'],s['ring'],s['stamp'],s['stamp']))
                        db.execute("""UPDATE coverage_sites SET last_seen=MAX(COALESCE(last_seen,?),?),
                            max_range=CASE WHEN max_range IS NULL OR ?>max_range THEN ? ELSE max_range END,
                            max_address=CASE WHEN max_range IS NULL OR ?>max_range THEN ? ELSE max_address END,
                            max_stamp=CASE WHEN max_range IS NULL OR ?>max_range THEN ? ELSE max_stamp END,
                            max_bearing=CASE WHEN max_range IS NULL OR ?>max_range THEN ? ELSE max_bearing END,
                            max_rx_lat=CASE WHEN max_range IS NULL OR ?>max_range THEN ? ELSE max_rx_lat END,
                            max_rx_lon=CASE WHEN max_range IS NULL OR ?>max_range THEN ? ELSE max_rx_lon END,
                            max_air_lat=CASE WHEN max_range IS NULL OR ?>max_range THEN ? ELSE max_air_lat END,
                            max_air_lon=CASE WHEN max_range IS NULL OR ?>max_range THEN ? ELSE max_air_lon END
                            WHERE id=?""",(s['stamp'],s['stamp'],s['distance'],s['distance'],
                            s['distance'],s['address'],s['distance'],s['stamp'],s['distance'],s['bearing'],
                            s['distance'],location.lat,s['distance'],location.lon,
                            s['distance'],s['lat'],s['distance'],s['lon'],site_id))
                    # Only retain currently reported positions; no unbounded in-memory history.
                    self.last_positions=fresh
        except BaseException:
            self.reset_location()
            raise
        self.last_snapshot=stamp
        return diagnostics

    def sites(self):
        return [dict(r) for r in self.db().execute('SELECT * FROM coverage_sites ORDER BY id DESC')]

    def cells(self,site):
        return [dict(r) for r in self.db().execute('SELECT * FROM coverage_cells WHERE site=?',(site,))]

    def records(self,now=None):
        db=self.db()
        now=time.time() if now is None else now
        midnight=dt.datetime.fromtimestamp(now,dt.timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)
        today=midnight.date().isoformat(); start=midnight.timestamp()
        result={r['name']:(r['value'],r['stamp']) for r in db.execute('SELECT * FROM observatory_records')}
        result['unique']=db.execute('SELECT COUNT(*) FROM aircraft').fetchone()[0]
        result['today']=db.execute('SELECT COUNT(*) FROM sighting_dates WHERE day=?',(today,)).fetchone()[0]
        result['new_today']=db.execute('SELECT COUNT(*) FROM aircraft WHERE first_seen>=? AND first_seen<?',(start,start+86400)).fetchone()[0]
        row=db.execute('SELECT day,COUNT(*) AS n FROM sighting_dates GROUP BY day ORDER BY n DESC,day DESC LIMIT 1').fetchone()
        result['best_day']=(row['day'],row['n']) if row else ('-',0)
        row=db.execute('SELECT * FROM coverage_sites WHERE max_range IS NOT NULL ORDER BY max_range DESC LIMIT 1').fetchone()
        result['range']=dict(row) if row else None
        return result

    def collection(self,catalog_path=None):
        """Enrich archive locally in bounded SQL batches; never query the network."""
        rows=[dict(r) for r in self.db().execute('SELECT address,callsign,registration,type_code,first_seen,encounters FROM aircraft')]
        catalog={}; airlines=dict(AIRLINES)
        if catalog_path is not None:
            try:
                if catalog_path.is_file():
                    with closing(sqlite3.connect(catalog_path.resolve().as_uri()+'?mode=ro',uri=True)) as c:
                        keys=[r['address'].upper() for r in rows if not r['address'].startswith('~')]
                        for start in range(0,len(keys),900):
                            part=keys[start:start+900]
                            for addr,reg,typ,model in c.execute('SELECT hex,registration,type_code,model FROM aircraft WHERE hex IN ('+','.join('?' for _ in part)+')',part):
                                catalog[addr]=(reg,typ,model)
                        for icao,name,iata in c.execute('SELECT icao,name,iata FROM airlines'):
                            airlines[icao]=(name,iata)
            except (OSError,sqlite3.Error): pass
        for r in rows:
            reg,typ,model=catalog.get(r['address'].upper(),('','',''))
            r['registration']=clean(r['registration'] or reg,16) or '-'
            r['type_code']=clean(r['type_code'] or typ,12) or 'Unknown'
            r['model']=clean(model,70)
            r['airline']=clean(airlines.get(r['callsign'][:3],('',''))[0],70) or 'Unknown'
        return rows


class ObservatoryPage:
    def __init__(self,app,archive):
        self.a=app; self.store=ObservatoryStore(archive)
        self.location=None; self.source=None; self.gps_queue=queue.Queue()
        self.gps_token=0; self.gps_pending=False; self.gps_next=0
        self.site_id=None; self.follow_site=True; self.sites=[]; self.cells=[]
        self.tab='1'; self.rows=[]; self.group='type_code'; self.detail=None
        self.query=''; self.selected=0; self.rare=False; self.stats={}
        self._items_key=None; self._items=[]; self.collection_totals=(0,0)
        self.status='Set receiver coordinates with L or GPS with G.'
        self.error=''; self.retry=0; self.last_refresh=0; self.diagnostics={}

    def clear_location(self,message='Coverage paused; set GPS or manual coordinates.'):
        self.gps_token+=1; self.gps_pending=False; self.source=None; self.location=None
        self.store.reset_location(); self.diagnostics={}; self.status=message

    def stop(self):
        if self.source is not None: self.clear_location('Left ADS-B; reselect receiver coordinates.')
        self.store.reset_session()

    def decoder_idle(self):
        # A stopped decoder pauses recording, not receiver-location setup.
        self.store.reset_session(); self.diagnostics={}

    def restart(self):
        self.store.reset_session(); self.diagnostics={}

    def manual(self,lat,lon,now=None):
        lat,lon=radar.position(lat,lon)
        now=time.time() if now is None else now
        self.clear_location()
        self.source='manual'; self.location=ReceiverLocation('manual',lat,lon,now)
        self.follow_site=True; self.status='Manual receiver coordinates set for this listening session.'

    def start_gps(self):
        self.clear_location()
        self.source='gps'; self.gps_next=0; self.follow_site=True
        self.status='Waiting for a recent GPSD fix.'
        self.poll_gps()

    def poll_gps(self):
        if self.source!='gps': return
        while True:
            try: token,fix,error=self.gps_queue.get_nowait()
            except queue.Empty: break
            if token!=self.gps_token: continue
            self.gps_pending=False
            if error:
                self.location=None; self.store.reset_location()
                self.status='GPS unavailable: '+error
            else:
                lat,lon,stamp=fix; now=time.time()
                nearby=(self.location is not None and self.location.usable(now) and
                        radar.relative((self.location.lat,self.location.lon),(lat,lon))[0]<=SITE_RADIUS_KM)
                since=self.location.since if nearby else now
                self.location=ReceiverLocation('gps',lat,lon,since,stamp)
                self.status='GPS verified; refreshing fixes automatically.'
        if self.gps_pending or time.monotonic()<self.gps_next: return
        self.gps_pending=True; self.gps_next=time.monotonic()+3; token=self.gps_token
        def worker():
            try:
                fix=(43.68,-79.63,time.time()) if self.a.demo else gps_receiver_fix()
                self.gps_queue.put((token,fix,None))
            except ConnectionRefusedError:
                self.gps_queue.put((token,None,'GPSD not running; connect a GPS receiver or use L.'))
            except TimeoutError:
                self.gps_queue.put((token,None,'GPSD timed out waiting for a recent fix.'))
            except (OSError,RuntimeError,ValueError) as exc:
                self.gps_queue.put((token,None,str(exc)))
        threading.Thread(target=worker,daemon=True).start()

    def capture(self,rows,stamp,now):
        self.poll_gps()
        if time.monotonic()<self.retry: return
        try:
            diagnostics=self.store.capture(rows,stamp,self.location,now)
            if diagnostics is not None: self.diagnostics=diagnostics
            self.error=''
        except (OSError,sqlite3.Error,ValueError,OverflowError) as exc:
            self.error='Observatory write failed: '+str(exc); self.retry=time.monotonic()+5

    def open(self,tab=None):
        if tab is not None: self.tab=tab
        self.detail=None; self.selected=0; self.query=''; self.refresh()

    def refresh(self):
        self.last_refresh=time.monotonic()
        try:
            if self.tab=='1':
                self.rows=self.store.collection(None if self.a.demo else self.a.air_info.local.path)
                self.collection_totals=(len({r['type_code'] for r in self.rows}-{'Unknown'}),
                                        len({r['airline'] for r in self.rows}-{'Unknown'}))
                self._items_key=None
                self.stats=self.store.records()
            elif self.tab=='2':
                self.sites=self.store.sites()
                if self.follow_site and self.store.site: self.site_id=self.store.site['id']
                ids=[s['id'] for s in self.sites]
                if self.site_id not in ids: self.site_id=ids[0] if ids else None
                self.cells=self.store.cells(self.site_id) if self.site_id is not None else []
            else: self.stats=self.store.records()
            self.error=''
        except (OSError,sqlite3.Error,ValueError) as exc: self.error='Observatory unavailable: '+str(exc)

    def groups(self):
        key=(self.group,self.detail,self.query,self.rare)
        if key==self._items_key: return self._items
        self._items=self._groups()
        self._items_key=key
        return self._items

    def _groups(self):
        if self.detail is not None:
            rows=[r for r in self.rows if r[self.group]==self.detail]
            return sorted(rows,key=lambda r:(r['first_seen'] is None,r['first_seen'] or 0,r['address']))
        counts=Counter(r[self.group] for r in self.rows)
        models={}
        if self.group=='type_code':
            for r in self.rows:
                if r['model'] and r['type_code'] not in models: models[r['type_code']]=r['model']
        items=[(k,v,models.get(k,'')) for k,v in counts.items()
               if self.query.lower() in (k+' '+models.get(k,'')).lower()]
        return sorted(items,key=lambda r:(r[0]=='Unknown',r[1] if self.rare else -r[1],r[0]))

    def back(self):
        if self.tab=='1' and self.detail is not None:
            self.detail=None;self.selected=0;return True
        return False

    def key(self,k):
        if k in ('1','2','3'):
            self.tab=k;self.detail=None;self.selected=0;self.query='';self.refresh();return
        if k=='r': self.refresh();return
        if k in ('l','g') and self.tab!='2': self.open('2')
        if self.tab=='2':
            if k=='l':
                default='' if not self.location else f'{self.location.lat:.6f},{self.location.lon:.6f}'
                value=self.a.prompt('Actual receiver latitude, longitude (e.g. 43.68,-79.63)',default)
                if value is not None:
                    try:
                        parts=re.split(r'[,\s]+',value.strip())
                        if len(parts)!=2: raise ValueError('Expected two coordinates')
                        self.manual(*parts);self.refresh()
                    except (ValueError,TypeError): self.status='Invalid coordinates. L: enter two decimal numbers, lat then lon.'
            elif k=='g': self.start_gps()
            elif k=='c': self.clear_location()
            elif k in ('[',']') and self.sites:
                ids=[s['id'] for s in self.sites]; i=ids.index(self.site_id) if self.site_id in ids else 0
                self.site_id=ids[(i+(1 if k==']' else -1))%len(ids)]
                self.follow_site=False;self.refresh()
            elif k=='a': self.follow_site=True;self.refresh()
        elif self.tab=='1':
            if k=='t': self.group='airline' if self.group=='type_code' else 'type_code';self.detail=None;self.selected=0;self.query=''
            elif k=='s': self.rare=not self.rare;self.selected=0
            elif k=='f' and self.detail is None:
                q=self.a.prompt('Search collected type/model or airline',self.query)
                if q is not None: self.query=q;self.selected=0
            elif k in (curses.KEY_UP,curses.KEY_DOWN,curses.KEY_PPAGE,curses.KEY_NPAGE):
                delta=-1 if k==curses.KEY_UP else 1 if k==curses.KEY_DOWN else -max(1,self.a.s.getmaxyx()[0]-15) if k==curses.KEY_PPAGE else max(1,self.a.s.getmaxyx()[0]-15)
                self.selected=max(0,min(max(0,len(self.groups())-1),self.selected+delta))
            elif k in ('\n','\r',curses.KEY_ENTER) and self.detail is None:
                groups=self.groups()
                if groups: self.detail=groups[min(self.selected,len(groups)-1)][0];self.selected=0

    def draw(self):
        a=self.a;h,w=a.s.getmaxyx()
        if self.tab!='1' and time.monotonic()-self.last_refresh>2: self.refresh()
        a.header('ADS-B OBSERVATORY','Local aircraft collection, coverage and receiver records')
        a.put(6,3,' 1 Collection     2 Coverage     3 Records ','gold',True)
        if self.tab=='1': self.draw_collection(h,w)
        elif self.tab=='2': self.draw_coverage(h,w)
        else: self.draw_records(h,w)
        status=self.status if self.tab=='2' else 'Local archive | Receiver continues collecting | R Refresh'
        if self.tab=='2' and self.source=='gps' and self.location is not None and not self.location.usable(time.time()):
            status='GPS fix expired; spatial recording paused. Waiting for a new fix.'
        a.put(h-5,3,self.error or status,'red' if self.error else 'muted')

    def draw_collection(self,h,w):
        a=self.a
        types,airlines=self.collection_totals
        a.put(7,3,f'{len(self.rows):,} collected | {types} identified types | {airlines} inferred airlines | +{self.stats.get("new_today",0)} today','gold')
        capacity=max(1,h-15)
        items=self.groups();self.selected=min(self.selected,max(0,len(items)-1))
        start,end=radar.sidebar_window(len(items),self.selected,capacity)
        if self.detail is None:
            a.put(8,3,('AIRCRAFT TYPES' if self.group=='type_code' else 'AIRLINES (latest callsign)')+' | '+('Rarest first' if self.rare else 'Most collected first')+' | '+(self.query or 'All'),'muted')
            a.put(9,3,'TYPE / AIRLINE'.ljust(36)+' UNIQUE AIRCRAFT','muted')
            for i,(name,n,model) in enumerate(items[start:end],start):
                label=name+(' '+model if model else '')
                a.put(10+i-start,3,f'{label[:36]:<36} {n:>8,}'+('  ONE AIRCRAFT' if n==1 else ''),'select' if i==self.selected else 'white')
            a.hint('↑↓ Select Enter Aircraft | T Types/Airlines | S Rarity | F Find | 2/3')
        else:
            a.put(8,3,f'{self.detail} | {len(items):,} collected aircraft','gold')
            a.put(9,3,f'{"ADDRESS":<7} {"CALLSIGN":<10} {"REGISTRATION":<15} {"TYPE":<9} FIRST SEEN','muted')
            for i,r in enumerate(items[start:end],start):
                a.put(10+i-start,3,f'{r["address"].upper():<7} {r["callsign"][:10]:<10} {r["registration"][:15]:<15} {r["type_code"][:9]:<9} {history.utc_date(r["first_seen"])}','select' if i==self.selected else 'white')
            a.hint('↑↓/PgUp/PgDn Scroll | Esc Groups | R Refresh | 2/3 Other tabs')
        if not items: a.put(11,3,'No matching aircraft yet.','muted')

    def draw_coverage(self,h,w):
        a=self.a;now=time.time()
        active=self.location is not None and self.location.usable(now)
        running=a.b.mode=='adsb'
        status=('ACTIVE '+self.location.source.upper() if active and running else
                'ARMED '+self.location.source.upper()+' (decoder stopped)' if active else 'PAUSED (no trusted coordinates)')
        a.put(7,3,'Coverage '+status+' | Airport center never used','green' if active and running else 'gold')
        if active: a.put(8,3,f'Receiver {self.location.lat:.5f}, {self.location.lon:.5f} | '+('GPS fix valid' if self.location.source=='gps' else 'Manual coordinates accepted'),'muted')
        else: a.put(8,3,'L Manual coordinates | G GPSD | C Pause | History remains available','muted')
        site=next((s for s in self.sites if s['id']==self.site_id),None)
        if not site:
            if not active:
                a.put(11,3,'No measured coverage yet. L Manual receiver coordinates | G GPSD','gold')
                a.put(13,3,'Airport and approximate locations are not used.','muted')
            elif not running:
                a.put(11,3,'Receiver location accepted. ADS-B decoder is stopped.','gold')
                a.put(13,3,'Esc returns to ADS-B; press R there to restart the decoder.','muted')
            else:
                d=self.diagnostics
                if not d or now-d.get('stamp',0)>POSITION_MAX_AGE:
                    a.put(11,3,'Receiver location accepted. Waiting for fresh decoder data.','gold')
                else:
                    a.put(11,3,f'Waiting for coverage: {d.get("positioned",0)} positioned, {d.get("eligible",0)} eligible','gold')
                    a.put(13,3,f'Stale/pre-fix: {d.get("stale",0)} | Missing age: {d.get("missing_age",0)} | Derived: {d.get("derived",0)} | Outlier: {d.get("outlier",0)}','muted')
                a.put(15,3,'Fresh, measured aircraft positions will populate the map.','muted')
        else:
            current=active and self.store.site is not None and self.store.site['id']==site['id']
            a.put(9,3,f'Site {site["id"]} {site["source"].upper()} {site["lat"]:.4f}, {site["lon"]:.4f} | {len(self.cells)} cells'+(' LIVE' if current else ' HIST'),'gold')
            peak=site['max_range'] or 0
            radius=max(50,math.ceil(max(peak,max(((r['ring']+1)*RING_KM for r in self.cells),default=0))/50)*50)
            rx=max(8,min((w-32)//2-3,(h-15)*2));ry=max(2,(h-17)//2)
            cx=4+rx;cy=11+ry
            for (x,y),mark in radar.ring_cells(rx,ry).items(): a.put(cy+y,cx+x,mark,'muted')
            pixel={}
            for c in self.cells:
                distance=(c['ring']+.5)*RING_KM;bearing=(c['sector']+.5)*SECTOR_DEG
                xy=radar.plot_cell(distance,bearing,radius,rx,ry)
                pixel[xy]=pixel.get(xy,0)+c['samples']
            for (x,y),n in pixel.items(): a.put(cy+y,cx+x,'█' if n>=20 else '▓' if n>=5 else '░','gold')
            a.put(cy,cx,'+','white',True);a.put(cy-ry,cx,'N','white',True)
            a.put(cy+ry,cx,'S','white',True);a.put(cy,cx-rx,'W','white',True);a.put(cy,cx+rx,'E','white',True)
            lx=min(w-26,cx+rx+4)
            a.put(11,lx,f'Range: {radius} km','gold')
            a.put(12,lx,f'Furthest: {peak:.1f} km','white')
            a.put(13,lx,f'Aircraft: {site["max_address"] or "-"}','white')
            a.put(14,lx,f'Bearing: {site["max_bearing"] or 0:.0f}°','white')
            a.put(15,lx,'░ 1-4  ▓ 5-19  █ 20+','muted')
            a.put(16,lx,'Position samples','muted')
        a.hint('L Manual G GPS C Pause | [ ] Site A Active | 1/3 Tabs | R Refresh')

    def draw_records(self,h,w):
        a=self.a;p=self.stats;peak=p.get('peak_aircraft',(0,None));session=p.get('longest_session',(0,None))
        day,count=p.get('best_day',('-',0));record=p.get('range')
        seconds=int(session[0]);duration=f'{seconds//3600}h {(seconds%3600)//60}m {seconds%60}s'
        a.put(7,3,'ALL-TIME LOCAL RECORDS','gold',True)
        metrics=[('Unique aircraft collected',f'{p.get("unique",0):,}'),
                 ('Aircraft spotted today (UTC)',f'{p.get("today",0):,}'),
                 ('New aircraft today (UTC)',f'{p.get("new_today",0):,}'),
                 ('Best day / unique aircraft',f'{count:,} on {day}'),
                 ('Peak fresh aircraft (<10s)',f'{int(peak[0]):,}'),
                 ('Longest continuous decoder session',duration),
                 ('Furthest recorded reception',f'{record["max_range"]:.1f} km' if record else 'No trusted coordinates / samples')]
        for i,(label,value) in enumerate(metrics): a.put(9+i,3,f'{label:<38}{value}','white',i==6)
        if record: a.put(16,3,f'Site {record["id"]} {record["source"].upper()} | {record["max_address"]} | {history.utc(record["max_stamp"],True)} UTC','muted')
        else: a.put(16,3,'Coverage and distance records require a GPS fix or manual receiver location.','muted')
        targets=[100,500,1000,5000,10000]
        n=p.get('unique',0);next_goal=next((x for x in targets if x>n),None)
        a.put(17,3,'Collection milestone: '+(f'{n:,}/{next_goal:,} aircraft' if next_goal else '10,000+ aircraft collected!'),'gold')
        if record:
            goal=next((km for km in (50,100,200,300,500) if km>record['max_range']),None)
            a.put(18,3,'Range milestone: '+(f'{record["max_range"]:.1f}/{goal} km' if goal else '500+ km recorded!'),'gold')
        a.hint('1 Collection | 2 Coverage | R Refresh | Esc Back')
