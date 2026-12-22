#!/usr/bin/env python3
"""Royal SDR: a receive-only terminal front end for RTL-SDR tools."""
import argparse
import array
import csv
import curses
import datetime as dt
import json
import math
import os
import queue
import airband
import antenna_lab
import morse_decoder
import adsb_radar
import adsb_observatory
import aircraft_history
import aircraft_info
import aircraft_photo
import satellites
import sat_doppler
import sat_sstv
import fm_stereo
import fm_iq
from pathlib import Path
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time

from release_info import VERSION, namespace
CONFIG = Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config')) / namespace() / 'settings.json'
DEFAULTS = dict(device=0, gain='auto', ppm=0, hf='native', volume=60, fm=99_900_000, am=680_000, favorites=[], fm_stereo=True, fm_deemphasis=75, fm_blend=50, fm_iq=True, fm_width=200, fm_adaptive=True, radar_callsigns=False, radar_legend=True, radar_trails=False, radar_aircraft_list=False, satellite_location=None, satellite_auto_doppler=False)
BANDS = [ ('FM broadcast', 88_000_000,108_000_000,100_000,'FM'),
          ('Airband',118_000_000,137_000_000,25_000,'AM'),
          ('Weather radio',162_400_000,162_550_000,12_500,'NFM'),
          ('VHF amateur',144_000_000,148_000_000,12_500,'NFM'),
          ('UHF amateur',430_000_000,450_000_000,25_000,'NFM') ]
MENU = [('FM radio','88–108 MHz broadcast audio'),('AM radio','530–1700 kHz broadcast; airband tuning'),('ADS-B aircraft','Live 1090 MHz aircraft table and radar'),('Frequency scanner','Find active RF signals and tune in'),('Settings','Device, gain, PPM, HF reception'),('Diagnostics','Tool availability and receiver test'),('Airband','Airport lookup and nearby voice frequencies'),('Satellites','Pass predictions, radio and image capture'),('Antenna Lab','Reception profiles and imported S11 analysis'),('Morse Decoder','CW and audio tone to text')]


def frequency(value, unit='MHz'):
    s = str(value).strip().lower().replace(' ', '')
    for suffix, factor in [('mhz',1e6),('khz',1e3),('hz',1),('m',1e6),('k',1e3)]:
        if s.endswith(suffix):
            n = float(s[:-len(suffix)]) * factor
            break
    else:
        n = float(s) * {'MHz':1e6,'kHz':1e3,'Hz':1}[unit]
    if not math.isfinite(n) or not 100_000 <= n <= 1_766_000_000:
        raise ValueError('Frequency must be 100 kHz to 1766 MHz.')
    return round(n)


def fmt(hz):
    return f'{hz/1000:,.1f} kHz' if hz < 2_000_000 else f'{hz/1e6:.4f} MHz'


def load_config():
    d = DEFAULTS.copy(); d['favorites'] = []
    try:
        raw = json.loads(CONFIG.read_text())
        if not isinstance(raw, dict): return d
        for k in d:
            if k in raw: d[k] = raw[k]
        d['device'] = max(0,int(d['device'])); d['ppm'] = max(-200,min(200,int(d['ppm'])))
        d['volume'] = max(0,min(100,int(d['volume'])))
        d['gain'] = 'auto' if d['gain']=='auto' else str(max(0,min(50,float(d['gain']))))
        d['hf'] = d['hf'] if d['hf'] in ('native','direct') else 'native'
        d['fm_stereo'] = d['fm_stereo'] if isinstance(d['fm_stereo'],bool) else True
        d['fm_deemphasis'] = 50 if d['fm_deemphasis']==50 else 75
        d['fm_blend'] = d['fm_blend'] if d['fm_blend'] in (25,50,75,100) else 50
        d['fm_width'] = d['fm_width'] if d['fm_width'] in fm_iq.WIDTHS else 200
        for k in ('radar_callsigns','radar_legend','radar_trails','radar_aircraft_list','satellite_auto_doppler'):
            d[k] = d[k] if isinstance(d[k],bool) else DEFAULTS[k]
        try: d['satellite_location']=list(airband.coordinates(*d['satellite_location'])) if d['satellite_location'] is not None else None
        except (ValueError,TypeError,OverflowError): d['satellite_location']=None
        for k in ('fm_iq','fm_adaptive'): d[k] = d[k] if isinstance(d[k],bool) else True
        for k in ('fm','am'): d[k] = frequency(d[k],'Hz')
        d['favorites'] = [x for x in d['favorites'] if isinstance(x,dict) and x.get('mode') in ('FM','AM','NFM') and isinstance(x.get('hz'),int) and 100_000 <= x['hz'] <= 1_766_000_000 and isinstance(x.get('name'),str)]
        return d
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return dict(DEFAULTS, favorites=[])


def parse_sweep(path):
    bins = {}
    with open(path, newline='') as f:
        for row in csv.reader(f):
            try:
                low, high, step = map(float, row[2:5]); samples = int(row[5])
                if step <= 0 or samples <= 0: continue
                for i, value in enumerate(row[6:]):
                    hz, power = round(low+i*step), float(value)
                    if hz >= high or not math.isfinite(power): continue
                    bins[hz] = max(bins.get(hz, -math.inf), power)
            except (ValueError, IndexError, OverflowError): continue
    return sorted(bins.items())


def find_peaks(bins, threshold=8):
    if not bins: return 0, []
    floor = statistics.median(p for _,p in bins)
    candidates = []
    for i,(hz,p) in enumerate(bins):
        left = bins[i-1][1] if i else -math.inf
        right = bins[i+1][1] if i+1 < len(bins) else -math.inf
        if p >= floor+threshold and p > left and p >= right:
            candidates.append((hz,p,p-floor))
    return floor, sorted(candidates,key=lambda x:x[1],reverse=True)


def player(rate, channels=1):
    if shutil.which('paplay'):
        return ['paplay','--raw','--format=s16le',f'--rate={rate}',f'--channels={channels}']
    if shutil.which('aplay'):
        return ['aplay','-q','-t','raw','-f','S16_LE','-c',str(channels),'-r',str(rate)]
    if shutil.which('play'):
        return ['play','-q','-t','raw','-e','signed-integer','-b','16','-L','-c',str(channels),'-r',str(rate),'-']
    return None


class Backend:
    def __init__(self, config, demo):
        self.config, self.demo = config, demo
        self.tmp = tempfile.TemporaryDirectory(prefix='royal-sdr-')
        self.dir = Path(self.tmp.name)
        self.log = self.dir/'backend.log'
        self.jobs = []; self.thread = None; self.stop_event = None
        self.mode = None; self.level = 0; self.error = ''; self.started = 0
        self.volume = config['volume']; self.muted = False; self.scanfile = self.dir/'scan.csv'
        self.adsdir = self.dir/'adsb'; self.adsdir.mkdir()
        self.audio_error = ''
        self.fm_path=False; self.fm_note=''; self.rds={}; self.rds_note=''; self.fm_threads=[]; self.rds_job=None
        self.iq_active=False; self.metrics={}; self.metricsfile=self.dir/'fm-metrics.json'; self.metrics_read=0

    def common(self):
        args = ['-d',str(self.config['device']),'-p',str(self.config['ppm'])]
        if self.config['gain'] != 'auto': args += ['-g',str(self.config['gain'])]
        return args

    def spawn(self, args, **kwargs):
        with self.log.open('ab') as log:
            p = subprocess.Popen(args, stderr=log, stdin=kwargs.pop('stdin',subprocess.DEVNULL), stdout=kwargs.pop('stdout',subprocess.DEVNULL), **kwargs)
        self.jobs.append(p)
        return p

    def stop(self):
        if self.stop_event: self.stop_event.set()
        # Terminate all children before joining the pipe worker.
        for p in self.jobs:
            if p.poll() is None:
                try: p.terminate()
                except ProcessLookupError: pass
        for p in self.jobs:
            try: p.wait(timeout=0.6)
            except subprocess.TimeoutExpired:
                p.kill(); p.wait()
        if self.thread: self.thread.join(timeout=1)
        for thread in self.fm_threads: thread.join(timeout=1)
        self.fm_threads=[]; self.rds_job=None; self.fm_path=False; self.rds={}; self.rds_note=''; self.fm_note=''
        self.iq_active=False; self.metrics={}; self.metrics_read=0
        try: self.metricsfile.unlink()
        except FileNotFoundError: pass
        for p in self.jobs:
            for stream in (p.stdin,p.stdout):
                if stream and not stream.closed:
                    try: stream.close()
                    except OSError: pass
        self.jobs.clear(); self.thread = None; self.stop_event = None
        self.mode = None; self.level = 0

    def begin(self, mode):
        self.stop(); self.error = ''; self.audio_error = ''; self.mode = mode
        self.started = time.monotonic(); self.log.write_text('')

    def fail(self, message):
        self.stop(); self.error = message

    def tail(self):
        try:
            lines = self.log.read_text(errors='replace').splitlines()
            return ' | '.join(lines[-4:])
        except OSError: return ''

    def audio(self, mode, hz):
        self.begin('radio')
        if self.demo:
            if mode=='FM':
                self.fm_path=True; self.iq_active=self.config['fm_iq']; self.rds={'pi':'DEMO','ps':'ROYAL FM','radiotext':'Simulated broadcast text','title':'Demo track','artist':'Demo artist','prog_type':'Music','seen':time.monotonic()}
            return
        if mode=='FM' and 88_000_000<=hz<=108_000_000:
            if fm_stereo.tool('royal-fm-demux'):
                self.stereo_audio(hz); return
            self.fm_note='Stereo decoder missing: update/repair installer for stereo + RDS.'
        rate = 32000 if mode == 'FM' else 24000
        cmd = player(rate)
        if not shutil.which('rtl_fm') or not cmd:
            self.fail('Install rtl-sdr and pulseaudio-utils (or alsa-utils / sox).'); return
        args = ['rtl_fm','-f',str(hz),'-M',{'FM':'wbfm','AM':'am','NFM':'fm'}[mode]]
        if mode != 'FM': args += ['-s','24000']
        args += self.common()
        if hz < 24_000_000 and self.config['hf']=='direct': args += ['-E','direct2']
        try:
            rx = self.spawn(args+['-'],stdout=subprocess.PIPE,bufsize=0)
            out = self.spawn(cmd,stdin=subprocess.PIPE,bufsize=0)
            self.stop_event = threading.Event()
            self.thread = threading.Thread(target=self.pump,args=(rx,out,self.stop_event),daemon=True)
            self.thread.start()
        except OSError as e: self.fail(str(e))

    def pump(self, rx, out, stop, channels=1):
        carry = b''
        try:
            while not stop.is_set():
                chunk = rx.stdout.read(2048)
                if not chunk: break
                data = carry+chunk; frame=2*channels; end=len(data)//frame*frame; carry=data[end:]; data=data[:end]
                if not data: continue
                pcm = array.array('h'); pcm.frombytes(data)
                if channels==2 and sys.byteorder!='little': pcm.byteswap()
                if channels==2: fm_stereo.pcm_blend(pcm,self.blend())
                rms = math.sqrt(sum(x*x for x in pcm)/len(pcm))
                self.level = min(1,rms/12000)
                volume = 0 if self.muted else self.volume/100
                if volume != 1: pcm = array.array('h',(int(x*volume) for x in pcm))
                if sys.byteorder != 'little': pcm.byteswap()
                view = memoryview(pcm.tobytes())
                while view and not stop.is_set():
                    n = out.stdin.write(view)
                    if not n: raise BrokenPipeError('Audio output closed')
                    view = view[n:]
        except (OSError, ValueError) as e:
            if not stop.is_set(): self.audio_error = str(e)
        finally:
            try: out.stdin.close()
            except OSError: pass

    def blend(self):
        if not self.config['fm_stereo']: return 0
        limit=self.config['fm_blend']
        if self.config['fm_adaptive'] and self.iq_active:
            return min(limit,fm_iq.adaptive_blend(self.metrics.get('pilot')))
        return limit

    def update_metrics(self):
        if not self.iq_active: return
        if self.demo:
            self.metrics=dict(rms=-18.0,clip=0.0,span=108,pilot=22.0,rds=4.0,floor=-100.0,seen=time.monotonic(),spectrum=[-93+20*math.exp(-i/12)+25*math.exp(-((i-19)/1.1)**2)+13*math.exp(-((i-57)/2)**2) for i in range(80)])
            return
        now=time.monotonic()
        if now-self.metrics_read<.25: return
        self.metrics_read=now
        try:
            data=json.loads(self.metricsfile.read_text())
            self.metrics=data if now-data['seen']<2 else {}
        except (OSError,ValueError,KeyError): self.metrics={}

    def stereo_audio(self,hz):
        cmd=player(fm_stereo.AUDIO_RATE,2)
        if not cmd:
            self.fail('Install an audio player.'); return
        self.iq_active=self.config['fm_iq'] and fm_iq.available() and bool(shutil.which('rtl_sdr'))
        if not self.iq_active and not shutil.which('rtl_fm'):
            self.fail('Install rtl-sdr.'); return
        if self.config['fm_iq'] and not self.iq_active:
            self.fm_note='IQ DSP unavailable; using rtl_fm. Install NumPy/SciPy.'
        self.fm_path=True
        self.stop_event=threading.Event()
        stop=self.stop_event
        try:
            if self.iq_active:
                source=self.spawn(['rtl_sdr','-s',str(fm_iq.IQ_RATE),'-f',str(hz+fm_iq.OFFSET)]+self.common()+['-'],stdout=subprocess.PIPE,bufsize=0)
                rx=self.spawn([sys.executable,str(Path(__file__).with_name('fm_iq.py')),'--width',str(self.config['fm_width']),'--metrics',str(self.metricsfile)],stdin=source.stdout,stdout=subprocess.PIPE,bufsize=0)
                source.stdout.close()
            else:
                rx=self.spawn(['rtl_fm','-M','fm','-l','0','-A','std','-s',str(fm_stereo.MPX_RATE),'-F','9','-f',str(hz)]+self.common()+['-'],stdout=subprocess.PIPE,bufsize=0)
            demux=self.spawn([fm_stereo.tool('royal-fm-demux'),'-r',str(fm_stereo.MPX_RATE),'-R',str(fm_stereo.AUDIO_RATE),'-d',str(self.config['fm_deemphasis'])],stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0)
            out=self.spawn(cmd,stdin=subprocess.PIPE,bufsize=0)
            decoder=fm_stereo.tool('redsea')
            if decoder:
                try:
                    self.rds_job=self.spawn([decoder,'-i','mpx','-r',str(fm_stereo.MPX_RATE),'-p','-E']+(['-u'] if self.config['fm_deemphasis']==75 else []),stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0)
                except OSError:
                    self.rds_note='RDS decoder could not start; audio continues.'
            else:
                self.rds_note='RDS decoder missing: update/repair installer.'
            self.thread=threading.Thread(target=self.pump,args=(demux,out,stop,2),daemon=True)
            self.thread.start()
            rds_queue=queue.Queue(maxsize=32)
            if self.rds_job:
                for target,args in [(self.rds_write,(self.rds_job,rds_queue,stop)),(self.rds_read,(self.rds_job,stop))]:
                    thread=threading.Thread(target=target,args=args,daemon=True); self.fm_threads.append(thread); thread.start()
            thread=threading.Thread(target=self.mpx_feed,args=(rx,demux,rds_queue,stop),daemon=True)
            self.fm_threads.append(thread); thread.start()
        except (OSError,ValueError) as e:
            self.fail(str(e))

    def mpx_feed(self,rx,demux,rds_queue,stop):
        carry=b''
        try:
            while not stop.is_set():
                chunk=rx.stdout.read(16384)
                if not chunk: break
                data=carry+chunk; end=len(data)//2*2; carry=data[end:]; data=data[:end]
                if not data: continue
                fm_stereo.write_all(demux.stdin,data,stop)
                if self.rds_job and self.rds_job.poll() is None:
                    try: rds_queue.put_nowait(data)
                    except queue.Full: self.rds_note='RDS overloaded; audio continues.'
        except (OSError,ValueError) as e:
            if not stop.is_set(): self.audio_error=str(e)
        finally:
            try: demux.stdin.close()
            except OSError: pass

    def rds_write(self,job,items,stop):
        try:
            while not stop.is_set():
                try: data=items.get(timeout=.2)
                except queue.Empty: continue
                fm_stereo.write_all(job.stdin,data,stop)
        except (OSError,ValueError):
            if not stop.is_set(): self.rds_note='RDS input stopped; audio continues.'

    def rds_read(self,job,stop):
        try:
            for line in job.stdout:
                if stop.is_set(): break
                self.rds=fm_stereo.rds_update(self.rds,line.decode('utf-8','replace'))
                if self.rds: self.rds_note=''
        except (OSError,ValueError):
            if not stop.is_set(): self.rds_note='RDS output stopped; audio continues.'

    def adsb(self):
        self.begin('adsb')
        for f in self.adsdir.glob('*.json'): f.unlink()
        if self.demo: return
        decoder = next((x for x in ('dump1090-mutability','readsb','dump1090-fa','dump1090') if shutil.which(x)),None)
        if not decoder: self.fail('No ADS-B decoder. Install dump1090-mutability or RTL-enabled readsb.'); return
        if decoder == 'readsb':
            args = [decoder,'--device-type','rtlsdr','--device',str(self.config['device'])]
        else:
            args = [decoder,'--device-index',str(self.config['device'])]
        args += ['--ppm',str(self.config['ppm']),'--quiet','--write-json',str(self.adsdir)]
        if self.config['gain']!='auto': args += ['--gain',str(self.config['gain'])]
        # Decoder default gain is used for auto (often maximum, not AGC).
        try: self.spawn(args)
        except OSError as e: self.fail(str(e))

    def aircraft(self):
        if self.demo:
            aircraft=[dict(hex='DE0001',flight='DEMO101',t='B789',r='DEMO-1',alt_baro=32000,gs=410,track=82,lat=43.6,lon=-79.7,seen=0.4),dict(hex='DE0002',flight='DEMO202',t='C172',r='DEMO-2',alt_baro=5500,gs=180,track=270,lat=43.7,lon=-79.5,seen=2.0)]
            elapsed=max(0,time.monotonic()-self.started) if self.mode=='adsb' else 0
            for a in aircraft:
                a['lat'],a['lon']=adsb_radar.destination((a['lat'],a['lon']),a['track'],a['gs']*1.852*elapsed/3600)
                a['seen_pos']=a['seen']
            return dict(messages=12580+int(elapsed*20),aircraft=aircraft)
        try: return json.loads((self.adsdir/'aircraft.json').read_text())
        except (OSError,ValueError): return {}

    def scan(self, band):
        self.begin('scan'); self.scanfile.unlink(missing_ok=True)
        if self.demo: return
        if not shutil.which('rtl_power'): self.fail('Install rtl-sdr to use the scanner.'); return
        _,lo,hi,step,_ = band
        args = ['rtl_power','-f',f'{lo}:{hi}:{step}','-i','3','-1','-w','hamming']+self.common()
        if lo < 24_000_000 and self.config['hf']=='direct':
            self.fail('HF sweep needs native/auto HF drivers; explicit Q sampling is audio-only.'); return
        try: self.spawn(args+[str(self.scanfile)])
        except OSError as e: self.fail(str(e))

    def scan_result(self, band):
        if self.mode != 'scan': return None
        if self.demo:
            if time.monotonic()-self.started < 1.2: return None
            _,lo,hi,step,_=band
            count=min(4000,max(2,(hi-lo)//step)); bins=[]
            for i in range(count):
                p=-43+math.sin(i*1.4)*1.3
                for center in (count//5,count//2,4*count//5): p+=20*math.exp(-((i-center)/1.5)**2)
                bins.append((lo+i*step,p))
            return bins
        if self.jobs and self.jobs[0].poll() is not None:
            if self.jobs[0].returncode != 0: self.fail('Scan failed: '+self.tail()); return None
            try:
                bins=parse_sweep(self.scanfile)
                if not bins: self.fail('Scanner returned no usable bins.'); return None
                return bins
            except OSError as e: self.fail(str(e)); return None
        return None

    def check(self):
        if self.demo or self.mode not in ('radio','adsb'): return
        if self.rds_job and self.rds_job.poll() is not None:
            self.rds_note='RDS decoder stopped; audio continues.'
        if self.audio_error or any(p.poll() is not None for p in self.jobs if p is not self.rds_job):
            self.fail((self.audio_error+' '+self.tail()).strip() or 'Receiver stopped unexpectedly.')

    def close(self): self.stop(); self.tmp.cleanup()

class App:
    def __init__(self, screen, demo):
        self.s=screen; self.demo=demo; self.cfg=load_config(); self.b=Backend(self.cfg,demo)
        self.page='home'; self.sel=0; self.radio_mode='FM'; self.hz=self.cfg['fm']; self.band=BANDS[0]
        self.bins=[]; self.peaks=[]; self.floor=0; self.threshold=8; self.scan_sel=0; self.repeat=True; self.sweeps=0
        self.notice=''; self.notice_until=0; self.running=True; self.offset=0; self.next_tune=0; self.from_scan=False
        self.from_airband=False; self.air_rows=[]; self.air_sel=0; self.air_location=None
        self.air_radius=100; self.air_status='A: airport code / C: browse locations / G: automatic'; self.air_label=''; self.air_source=''; self.air_busy=False; self.air_queue=queue.Queue()
        self.air_wifi_allowed=False; self.air_position_source=''
        self.geo_airports={}; self.geo_labels={}; self.geo_path=[]; self.geo_options=[]; self.geo_sel=0; self.geo_filter=''; self.geo_error=''
        self.fm_analyzer=False; self.gain_trial=None
        self.geo_return='airband'; self.radar_view=False; self.radar_center=None; self.radar_label=''; self.radar_range=50; self.radar_selected=None; self.radar_pending=False; self.radar_token=0
        self.radar_history=adsb_radar.TrailHistory(); self.radar_sample_at=0
        self.sat_sel=0; self.sat_location=self.cfg['satellite_location']; self.sat_hz=satellites.PRESETS[0][2]
        self.sat_orbit=None; self.sat_passes=[]; self.sat_epoch=None; self.sat_status='Set observer location with L'; self.sat_busy=False; self.sat_token=0; self.sat_queue=queue.Queue()
        self.sat_position=None; self.sat_tick=0; self.sat_record=None; self.sat_last=None; self.sat_decode=None
        self.sat_schedule=None; self.sat_control=None; self.sat_decode_kind=''; self.sat_gallery=[]; self.sat_gallery_sel=0
        self.air_info=aircraft_info.Enrichment(); self.air_info_online=False; self.air_info_queue=queue.Queue(); self.air_info_db_busy=False; self.air_info_tick=0; self.air_info_current=None; self.air_info_live=False; self.radar_messages=None
        self.air_history=aircraft_history.HistoryPage(self)
        self.observatory=adsb_observatory.ObservatoryPage(self,self.air_history.db)
        self.photo_queue=queue.Queue(); self.photo_pending=False; self.photo_token=0; self.photo_backoff={}; self.photo_next=0
        self.photo_current=None; self.photo_result=None; self.photo_status=''; self.photo_frame=None; self.photo_painted=None
        self.photo_mode=aircraft_photo.terminal_mode(); self.photo_consent=False; self.photo_hex=False; self.photo_return='adsb'
        self.photo_preview_on=False; self.photo_target=None; self.photo_since=0; self.photo_attempted=False
        self.antenna=antenna_lab.Lab(self)
        self.morse=morse_decoder.MorsePage(self,frequency)
        self.colors={}; self.setup()

    def setup(self):
        try: curses.curs_set(0)
        except curses.error: pass
        self.s.keypad(True); self.s.timeout(100)
        if curses.has_colors():
            curses.start_color()
            try: curses.use_default_colors()
            except curses.error: pass
            palette=[('gold',220 if curses.COLORS>=256 else curses.COLOR_YELLOW),('muted', 245 if curses.COLORS>=256 else curses.COLOR_WHITE),('white',255 if curses.COLORS>=256 else curses.COLOR_WHITE),('green', 114 if curses.COLORS>=256 else curses.COLOR_GREEN),('red',203 if curses.COLORS>=256 else curses.COLOR_RED)]
            for i,(name,fg) in enumerate(palette,1):
                curses.init_pair(i,fg,curses.COLOR_BLACK); self.colors[name]=curses.color_pair(i)
            curses.init_pair(6,curses.COLOR_BLACK,220 if curses.COLORS>=256 else curses.COLOR_YELLOW); self.colors['select']=curses.color_pair(6)
            # Dedicated radar colors; fall back to the basic terminal palette.
            altitude_palette=[
                ('alt_ground', 245, curses.COLOR_WHITE),
                ('alt_low', 82, curses.COLOR_GREEN),
                ('alt_mid', 51, curses.COLOR_CYAN),
                ('alt_high', 75, curses.COLOR_BLUE),
                ('alt_cruise', 213, curses.COLOR_MAGENTA),
                ('alt_unknown', 255, curses.COLOR_YELLOW),
            ]
            for i,(name,fg,fallback) in enumerate(altitude_palette,7):
                if i<curses.COLOR_PAIRS:
                    curses.init_pair(i,fg if curses.COLORS>=256 else fallback,curses.COLOR_BLACK)
                    self.colors[name]=curses.color_pair(i)
            self.s.bkgd(' ',self.colors['white'])

    def put(self,y,x,text,color='white',bold=False,reverse=False):
        h,w=self.s.getmaxyx()
        if y<0 or y>=h or x<0 or x>=w-1: return
        a=self.colors.get(color,0)|(curses.A_BOLD if bold else 0)|(curses.A_REVERSE if reverse else 0)
        try: self.s.addnstr(y,x,str(text),max(0,w-x-1),a)
        except curses.error: pass

    def line(self,y):
        _,w=self.s.getmaxyx(); self.put(y,2,'─'*max(0,w-5),'muted')

    def header(self,title,sub):
        h,w=self.s.getmaxyx()
        self.put(1,3,'ROYAL / SDR', 'gold',True); self.put(1, max(3,w-25), 'DEMO / NO RF' if self.demo else 'RECEIVE ONLY', 'red' if self.demo else 'muted')
        self.line(2); self.put(3,3,title,'gold',True); self.put(4,3,sub,'muted'); self.line(5)
        self.line(h-4)
        if self.b.error: self.put(h-3,3,self.b.error,'red')
        elif self.notice and time.monotonic()<self.notice_until: self.put(h-3,3,self.notice,'green')
        else: self.put(h-3,3,'Device '+str(self.cfg['device'])+'  |  Gain '+str(self.cfg['gain'])+'  |  '+('ACTIVE' if self.b.mode else 'IDLE'),'muted')

    def hint(self,text): self.put(self.s.getmaxyx()[0]-2,3,text,'gold')
    def flash(self,text): self.notice=text; self.notice_until=time.monotonic()+4
    def save(self):
        if self.demo: return
        try:
            CONFIG.parent.mkdir(parents=True,exist_ok=True)
            tmp=CONFIG.with_suffix('.tmp'); tmp.write_text(json.dumps(self.cfg,indent=2)+'\n'); tmp.replace(CONFIG)
        except OSError as e: self.flash('Could not save settings: '+str(e))

    def prompt(self,label,default=''):
        if getattr(self,'photo_painted',None): self.photo_clear(); self.s.refresh()
        h,w=self.s.getmaxyx(); value=str(default); pos=len(value)
        collecting=self.b.mode=='adsb'
        self.s.timeout(100 if collecting else -1)
        try:
            curses.curs_set(1)
        except curses.error: pass
        try:
            while True:
                for y in (h-5,h-4,h-3,h-2):
                    self.put(y,1,' '*(w-2))
                self.put(h-5,3,label,'gold',True)
                width=max(1,w-8); start=max(0,pos-width+1)
                self.put(h-4,3,'> '+value[start:start+width]); self.put(h-2,3,'Enter confirm  |  Esc cancel','muted')
                try: self.s.move(h-4,min(w-2,5+pos-start))
                except curses.error: pass
                self.s.refresh()
                if collecting:
                    self.b.check(); self.update_radar_history()
                try: k=self.s.get_wch()
                except curses.error:
                    if collecting: continue
                    raise
                if k in ('\n','\r',curses.KEY_ENTER): return value.strip()
                if k=='\x1b': return None
                if k==curses.KEY_RESIZE: return None
                if k in (curses.KEY_BACKSPACE,'\x7f','\b') and pos: value=value[:pos-1]+value[pos:]; pos-=1
                elif k==curses.KEY_DC: value=value[:pos]+value[pos+1:]
                elif k==curses.KEY_LEFT: pos=max(0,pos-1)
                elif k==curses.KEY_RIGHT: pos=min(len(value),pos+1)
                elif k==curses.KEY_HOME: pos=0
                elif k==curses.KEY_END: pos=len(value)
                elif k=='\x15': value=''; pos=0
                elif isinstance(k,str) and k.isprintable() and len(value)<160: value=value[:pos]+k+value[pos:]; pos+=len(k)
        finally:
            self.s.timeout(100)
            try: curses.curs_set(0)
            except curses.error: pass

    def home(self):
        self.header('CONTROL CENTER','One receiver. Eight ways to explore the spectrum.')
        h,w=self.s.getmaxyx()
        for i,(title,sub) in enumerate(MENU):
            y=7+i*(2 if h>=30 else 1)
            self.put(y,3,f' {(i+1)%10}  {title:<21}', 'select' if self.sel==i else 'gold',True)
            self.put(y,min(30,w//2),sub,'white')
        self.hint('↑ ↓ Navigate   Enter Open   1–9, 0 Shortcut   Q Quit')

    def enter(self,index):
        self.b.stop(); self.b.error=''; self.offset=0; self.next_tune=0; self.from_scan=False; self.from_airband=False
        if index in (0,1): self.tune('FM' if index==0 else 'AM',self.cfg['fm' if index==0 else 'am'])
        elif index==2:
            self.page='adsb'; self.restart_adsb()
            if self.demo and self.radar_center is None:
                self.set_radar_airport(airband.demo_airports()[0]['CYYZ'])
        elif index==3: self.page='scan'; self.reset_scan()
        elif index==4: self.page='settings'; self.sel=0
        elif index==5: self.page='diag'; self.sel=0
        elif index==6:
            self.page='airband'
            if self.demo and self.air_location is None and not self.air_busy: self.air_lookup(use_gps=True)

        elif index==7:
            self.page='satellites'
            if not self.demo and self.sat_last is None: self.sat_last=satellites.latest_capture()
            if self.demo and self.sat_location is None: self.sat_location=(43.68,-79.63)
            self.sat_load()
        elif index==8: self.page='antenna'; self.antenna.open()
        elif index==9: self.page='morse'; self.morse.open()

    def go_home(self):
        if getattr(self,'observatory',None): self.observatory.stop()
        if self.page=='antenna': self.antenna.cancel()
        if self.page=='morse': self.morse.stop()
        if self.sat_record: self.sat_finish()
        self.sat_token+=1; self.sat_busy=False; self.sat_decode=None; self.sat_schedule=None; self.sat_control=None
        self.radar_token+=1; self.radar_pending=False
        self.radar_history.clear(); self.radar_sample_at=0
        self.b.stop(); self.b.error=''; self.next_tune=0; self.page='home'; self.sel=0; self.from_airband=False

    def tune(self,mode,hz):
        if self.from_airband and (mode!='AM' or not airband.LOW<=hz<airband.HIGH):
            self.flash('Airband uses AM from 118 to below 137 MHz.'); return
        self.page='radio'; self.radio_mode=mode; self.hz=hz; self.next_tune=0
        if mode!='FM': self.fm_analyzer=False
        if (mode=='FM' and 88_000_000<=hz<=108_000_000) or (mode=='AM' and 530_000<=hz<=1_700_000):
            self.cfg[mode.lower()]=hz; self.save()
        self.b.audio(mode,hz)
        if hz<24_000_000 and self.cfg['hf']=='native': self.flash('HF requires compatible hardware; see Settings.')

    def radio(self):
        if self.radio_mode=='FM' and self.fm_analyzer:
            self.fm_spectrum(); return
        name={'FM':'FM BROADCAST','AM':'AM RADIO','NFM':'NARROWBAND FM'}[self.radio_mode]
        if self.from_airband: name='VHF AIRBAND / AM'
        fm_mode=('STEREO OUTPUT' if self.cfg['fm_stereo'] else 'MONO OUTPUT') if self.b.fm_path else 'LEGACY MONO'
        self.header(name,'Live audio  /  '+(fm_mode if self.radio_mode=='FM' else self.radio_mode))
        self.put(7,4,fmt(self.hz),'gold',True)
        state='TUNING' if self.next_tune else ('MUTED' if self.b.muted and self.b.mode else 'LISTENING' if self.b.mode else 'STOPPED')
        self.put(8,4,state,'green' if self.b.mode else 'muted')
        if self.from_airband: self.put(9,4,self.air_label,'muted')
        h,w=self.s.getmaxyx(); width=min(38,w-20)
        level=(0.28+0.22*math.sin(time.monotonic()*4)) if self.demo and self.b.mode else self.b.level
        self.put(10,4,'Audio level  '+'█'*round(width*level)+'░'*(width-round(width*level)),'gold')
        self.put(12,4,f'Volume {self.b.volume:3d}%  '+'█'*round(width*self.b.volume/100)+'░'*(width-round(width*self.b.volume/100)),'white')
        if self.radio_mode=='FM':
            data=self.b.rds if self.b.fm_path and not self.next_tune else {}
            fresh=bool(data) and (self.demo or time.monotonic()-data.get('seen',0)<20)
            if not fresh: data={}
            station=data.get('ps') or ('~'+data['partial_ps'] if data.get('partial_ps') else data.get('pi'))
            status=self.b.rds_note or ('Waiting for RDS groups...' if self.b.fm_path else 'RDS unavailable')
            self.put(9,4,'Station: '+(station or status)+'  '+data.get('prog_type',''),'gold')
            text=data.get('radiotext') or ('~'+data['partial_radiotext'] if data.get('partial_radiotext') else '')
            self.put(11,4,'RDS: '+(text or self.b.rds_note or self.b.fm_note or 'No broadcast text yet'),'muted')
            track=' / '.join(x for x in (data.get('artist'),data.get('title')) if x)
            self.put(13,4,'Now playing: '+(track or 'Not provided by station'),'white')
            bler=data.get('bler'); groups=data.get('groups',0)
            quality=f'RDS groups: {groups}   BLER: '+(f'{bler:g}%' if bler is not None else '--')
            self.put(17,4,quality+'   Gain: '+str(self.cfg['gain']),'gold')
            self.put(18,4,f'T mono/stereo  B blend {self.b.blend()}%  G gain  P analyzer  D {self.cfg["fm_deemphasis"]}us','muted')
            self.put(19,4,'IQ DSP' if self.b.iq_active else 'rtl_fm fallback','muted')
        self.put(14,4,'Tuning: ← / →   Fine: [ / ]   F: enter frequency','white')
        self.put(15,4,'+ / - volume   M mute   S save station   L favorites','white')
        self.put(16,4,'Space stop/start   R retry   E logs   Esc '+('airband' if self.from_airband else 'scanner' if self.from_scan else 'home'),'muted')
        if self.radio_mode=='AM' and self.hz<24_000_000: self.put(18,4,'HF mode: '+self.cfg['hf']+'  (change in Settings)','muted')
        self.hint('← → Tune   F Direct tune   + - Volume   Esc Back   Q Quit')

    def fm_spectrum(self):
        self.header('FM MULTIPLEX ANALYZER',fmt(self.hz)+' | '+('IQ DSP' if self.b.iq_active else 'rtl_fm fallback'))
        m=self.b.metrics
        h,w=self.s.getmaxyx()
        if m:
            self.put(7,3,f'ADC RMS {m["rms"]:.1f} dBFS | span {m["span"]}/255 | rail hits {m["clip"]:.3f}%','gold')
            self.put(8,3,f'Pilot contrast {m["pilot"]:.1f} dB | RDS band contrast {m["rds"]:.1f} dB','white')
            bins=m['spectrum']; n=min(80,w-8); low=max(-160,max(bins)-65); high=max(low+1,max(bins))
            for x in range(n):
                i=x*80//n; j=max(i+1,(x+1)*80//n); value=max(bins[i:j])
                height=max(0,min(6,round((value-low)/(high-low)*6)))
                for y in range(height): self.put(15-y,4+x,'█','green' if i<=19<j or i<=57<j else 'gold')
            for f,label in [(0,'0'),(19,'19k'),(38,'38k'),(57,'57k'),(79,'80k')]:
                self.put(16,min(w-5,4+f*n//80),label,'muted')
        else: self.put(8,3,'Waiting for IQ measurements...' if self.b.iq_active else 'IQ DSP unavailable or stopped. X selects receiver.','muted')
        self.put(17,3,f'RF width {self.cfg["fm_width"]} kHz | Blend {self.b.blend()}% | '+('adaptive' if self.cfg['fm_adaptive'] else 'manual'),'gold')
        trial=self.gain_trial
        self.put(18,3,('Optimizing gain: '+str(self.cfg['gain'])+' | C cancel') if trial else 'W bandwidth  A adaptive  O optimize gain  X receiver','white')
        self.put(19,3,'Relative diagnostics only; not calibrated RF SNR or pilot lock.','muted')
        self.hint('P radio   G gain   B blend   T mono   Esc back   Q quit')

    def start_gain_trial(self):
        if not self.b.iq_active or not self.b.mode:
            self.flash('Start IQ FM reception first.'); return
        self.next_tune=0
        self.gain_trial=dict(old=self.cfg['gain'],choices=['auto','20','30','40','49.6'],index=0,results=[],samples=[],seen=0,deadline=0,muted=self.b.muted)
        self.fm_analyzer=True; self.b.muted=True
        self.next_gain_trial()

    def next_gain_trial(self):
        t=self.gain_trial
        self.cfg['gain']=t['choices'][t['index']]
        self.b.audio('FM',self.hz)
        t['samples']=[]; t['seen']=0; t['deadline']=time.monotonic()+3.5

    def finish_gain_trial(self,cancel=False):
        t=self.gain_trial
        if not t: return
        self.gain_trial=None
        self.cfg['gain']=t['old'] if cancel or not t['results'] else max(t['results'],key=lambda x:x[0])[1]
        self.b.muted=t['muted']; self.b.audio('FM',self.hz)
        if not cancel and t['results']: self.save()
        self.flash('Gain restored.' if cancel or not t['results'] else 'Optimized gain: '+str(self.cfg['gain']))

    def gain_update(self):
        t=self.gain_trial
        if not t: return
        m=self.b.metrics
        if m and m.get('seen',0)!=t['seen']:
            t['seen']=m.get('seen',0); t['samples'].append(fm_iq.gain_score(m))
        if time.monotonic()<t['deadline']: return
        if t['samples']: t['results'].append((statistics.median(t['samples']),self.cfg['gain']))
        t['index']+=1
        if t['index']>=len(t['choices']): self.finish_gain_trial()
        else: self.next_gain_trial()

    def radio_key(self,k):
        if self.radio_mode=='FM':
            if self.gain_trial:
                if k=='c': self.finish_gain_trial(True)
                return
            if k=='p': self.fm_analyzer=not self.fm_analyzer; return
            if k=='o': self.start_gain_trial(); return
            if k=='a':
                self.cfg['fm_adaptive']=not self.cfg['fm_adaptive']; self.save(); return
            if k=='w':
                widths=fm_iq.WIDTHS
                self.cfg['fm_width']=widths[(widths.index(self.cfg['fm_width'])+1)%len(widths)]
                self.save()
                if self.b.mode: self.tune('FM',self.hz)
                return
            if k=='x':
                self.cfg['fm_iq']=not self.cfg['fm_iq']; self.save()
                if self.b.mode: self.tune('FM',self.hz)
                return
        if k in (curses.KEY_LEFT,curses.KEY_RIGHT,'[',']'):
            if self.radio_mode=='FM': step=200_000 if k in (curses.KEY_LEFT,curses.KEY_RIGHT) else 50_000
            elif self.radio_mode=='AM': step=(10_000 if self.hz<2_000_000 else 25_000) if k in (curses.KEY_LEFT,curses.KEY_RIGHT) else 1_000
            else: step=12_500 if k in (curses.KEY_LEFT,curses.KEY_RIGHT) else 2_500
            lo,hi=(airband.LOW,airband.HIGH-1) if self.from_airband else (100_000,1_766_000_000)
            target=self.hz+step*(-1 if k in (curses.KEY_LEFT,'[') else 1)
            if lo<=target<=hi: self.hz=target
            if self.from_airband: self.air_label='Manual tuning'
            self.next_tune=time.monotonic()+0.30
        elif k=='f':
            unit='kHz' if self.radio_mode=='AM' and self.hz<2_000_000 else 'MHz'
            v=self.prompt(f'Frequency ({unit} default; suffix MHz/kHz accepted)',self.hz/(1000 if unit=='kHz' else 1e6))
            if v is not None:
                try:
                    hz=frequency(v,unit)
                    if self.from_airband and airband.LOW<=hz<airband.HIGH: self.air_label='Manual tuning'
                    self.tune(self.radio_mode,hz)
                except ValueError as e: self.flash(str(e))
        elif k in ('+','=','-','_'):
            self.b.volume=max(0,min(100,self.b.volume+(5 if k in ('+','=') else -5))); self.cfg['volume']=self.b.volume; self.save()
        elif k=='t' and self.radio_mode=='FM':
            self.cfg['fm_stereo']=not self.cfg['fm_stereo']; self.save()
            self.flash('Stereo output' if self.cfg['fm_stereo'] else 'Mono output (less hiss on weak stations)')
        elif k=='b' and self.radio_mode=='FM':
            choices=(25,50,75,100); self.cfg['fm_blend']=choices[(choices.index(self.cfg['fm_blend'])+1)%len(choices)]; self.cfg['fm_stereo']=True; self.save()
            self.flash(f'Stereo separation: {self.cfg["fm_blend"]}%')
        elif k=='g' and self.radio_mode=='FM':
            value=self.prompt('Tuner gain: auto or dB (0-50)',self.cfg['gain'])
            if value is not None:
                try:
                    value=value.lower()
                    if value!='auto' and not 0<=float(value)<=50: raise ValueError
                    self.cfg['gain']=value if value=='auto' else str(float(value)); self.save()
                    if self.b.mode: self.tune(self.radio_mode,self.hz)
                except ValueError: self.flash('Use auto or a gain between 0 and 50 dB.')
        elif k=='d' and self.radio_mode=='FM':
            self.cfg['fm_deemphasis']=50 if self.cfg['fm_deemphasis']==75 else 75; self.save()
            if self.b.mode: self.tune(self.radio_mode,self.hz)
        elif k=='m': self.b.muted=not self.b.muted
        elif k=='s':
            name=self.prompt('Name this station',fmt(self.hz))
            if name:
                self.cfg['favorites']=[x for x in self.cfg['favorites'] if (x['mode'],x['hz'])!=(self.radio_mode,self.hz)]
                self.cfg['favorites'].append(dict(name=name,mode=self.radio_mode,hz=self.hz)); self.save(); self.flash('Station saved.')
        elif k=='l': self.page='favorites'; self.sel=0
        elif k==' ':
            if self.b.mode: self.b.stop(); self.next_tune=0
            else: self.tune(self.radio_mode,self.hz)
        elif k=='r': self.tune(self.radio_mode,self.hz)

    def air_wifi_consent(self):
        if self.demo or self.air_wifi_allowed: return True
        value=self.prompt('Allow Wi-Fi AP IDs to be sent to beaconDB this session? (y/N)','n')
        self.air_wifi_allowed=value is not None and value.lower() in ('y','yes')
        return self.air_wifi_allowed

    def air_lookup(self, use_gps=False, location=None, refresh=False,
                   wifi_only=False, allow_wifi=False, position_source=None, airport_code=None):
        if self.air_busy:
            self.flash('A location lookup is already running.'); return
        if not (use_gps or wifi_only or airport_code) and location is None:
            self.flash('Set a location with A, C, G, W or L first.'); return
        self.air_busy=True
        self.air_status='Finding airport '+airport_code+'...' if airport_code else 'Getting GPS fix...' if use_gps else 'Scanning Wi-Fi...' if wifi_only else 'Looking up nearby frequencies...'
        radius=self.air_radius
        prior_source=self.air_position_source
        def worker():
            loc=location
            pos_source=position_source or prior_source
            try:
                directory=None
                if airport_code:
                    if self.demo: airports,_=airband.demo_airports()
                    else: directory,updated,airports=airband.load_directory(refresh,include_airports=True)
                    airport=airband.airport_by_code(airports,airport_code)
                    loc=(airport['lat'],airport['lon']); pos_source=('DEMO airport ' if self.demo else 'Airport ')+airport['code']+(' / '+airport['iata'] if airport.get('iata') else '')
                if use_gps or wifi_only:
                    if self.demo:
                        loc=(0.0,0.0); pos_source='DEMO Wi-Fi (~150 m)' if wifi_only else 'DEMO GPS'
                    else:
                        loc,pos_source=airband.automatic_fix(
                            allow_wifi=allow_wifi, wifi_only=wifi_only,
                            progress=lambda message: self.air_queue.put((message,)))
                self.air_queue.put(('Looking up nearby frequencies...',))
                if self.demo:
                    rows=airband.demo_channels(*loc,radius); source='SIMULATED DATA'
                else:
                    if directory is None: directory,updated=airband.load_directory(refresh)
                    rows=airband.nearby(directory,*loc,radius)
                    source='OurAirports / cache '+time.strftime('%Y-%m-%d',time.localtime(updated))
                self.air_queue.put((loc,rows,source,pos_source,None))
            except Exception as exc:
                self.air_queue.put((loc,None,'',pos_source,str(exc)))
        threading.Thread(target=worker,daemon=True).start()

    def air_update(self):
        while True:
            try: event=self.air_queue.get_nowait()
            except queue.Empty: return
            if len(event)==4 and event[0]=='radar_center':
                _,token,airport,error=event; self.air_busy=False
                if token==self.radar_token:
                    self.radar_pending=False
                    if error: self.flash('Airport lookup failed: '+error)
                    else: self.set_radar_airport(airport)
                continue
            if len(event)==4 and event[0]=='geography':
                _,airports,labels,error=event; self.air_busy=False
                self.geo_error=error or ''
                if not error:
                    self.geo_airports=airports; self.geo_labels=labels; self.geo_rebuild()
                else: self.air_status='Location browser failed: '+error
                continue
            if len(event)==1:
                self.air_status=event[0]
                continue
            loc,rows,source,pos_source,error=event
            self.air_busy=False
            if error:
                if loc is not None and loc != self.air_location:
                    self.air_rows=[]; self.air_sel=0; self.air_source=''
                if loc is not None:
                    self.air_location=loc; self.air_position_source=pos_source
                self.air_status='Lookup failed: '+error
            else:
                self.air_location=loc; self.air_rows=rows; self.air_source=source; self.air_sel=0
                self.air_position_source=pos_source
                self.air_status=f'{len(rows)} channels / {len(set(c["code"] for c in rows))} airports' if rows else 'No listed channels. Try a larger radius or update the database.'

    def air_page(self):
        self.header('CIVIL VHF AIRBAND','118-137 MHz AM / select a nearby airport channel or tune manually')
        location='Not set' if self.air_location is None else f'{self.air_location[0]:.4f}, {self.air_location[1]:.4f}'
        self.put(7,3,f'{self.air_position_source or "Location"}: {location}   Radius: {self.air_radius} km','gold')
        self.put(8,3,self.air_status,'muted')
        self.put(9,3,self.air_source or 'Airport code / geography / GPS / Wi-Fi / manual coordinates.','muted')
        self.put(10,3,'AIRPORT    DISTANCE  TYPE       FREQUENCY    NAME','muted')
        h,w=self.s.getmaxyx()
        count=max(1,h-17); start=max(0,self.air_sel-count+1)
        for i,c in enumerate(self.air_rows[start:start+count],start):
            self.put(11+i-start,3,f' {c["code"][:8]:8} {c["distance"]:6.1f} km  {c["kind"][:8]:8} {c["hz"]/1e6:9.5f} MHz  {c["name"]}', 'select' if i==self.air_sel else 'white')
        if self.air_rows:
            c=self.air_rows[self.air_sel]
            self.put(h-6,3,f'{c["code"]} / {c["description"]}','gold')
        self.put(h-5,3,'A Airport  C Browse  G Auto  W Wi-Fi  L Manual  R Radius','muted')
        self.hint('↑↓ Select   Enter Listen   U Update   F Tune   Esc Home   Q Quit')

    def geo_open(self,refresh=False,return_page=None):
        if self.air_busy:
            self.flash('A location lookup is already running.'); return
        if return_page is not None: self.geo_return=return_page
        self.page='airgeo'; self.geo_path=[]; self.geo_filter=''; self.geo_error=''
        if self.geo_airports and not refresh:
            self.geo_rebuild(); return
        self.geo_options=[]; self.geo_sel=0; self.air_busy=True
        def worker():
            try:
                if self.demo: airports,labels=airband.demo_airports()
                else: _,_,airports,labels=airband.load_directory(refresh,include_geography=True)
                self.air_queue.put(('geography',airports,labels,None))
            except Exception as exc: self.air_queue.put(('geography',{}, {},str(exc)))
        threading.Thread(target=worker,daemon=True).start()

    def geo_rebuild(self):
        options=airband.geography_options(self.geo_airports,self.geo_labels,self.geo_path)
        self.geo_options=airband.filter_options(options,self.geo_filter); self.geo_sel=0

    def geo_page(self):
        levels=('COUNTRY','STATE / PROVINCE / REGION','CITY / MUNICIPALITY','AIRPORT')
        level=len(self.geo_path)
        self.header(('ADS-B' if self.geo_return=='adsb' else 'AIRBAND')+' / LOCATION BROWSER','Choose '+levels[level]+' / '+('SIMULATED DATA' if self.demo else 'OurAirports'))
        labels=[self.geo_labels.get('countries',{}).get(x,x) if i==0 else self.geo_labels.get('regions',{}).get(x,x) if i==1 else x for i,x in enumerate(self.geo_path)]
        self.put(7,3,' > '.join(x or 'Not listed' for x in labels) or 'Worldwide','gold')
        if self.air_busy: self.put(8,3,'Loading airport geography (first use downloads data)...','muted')
        elif self.geo_error: self.put(8,3,'Lookup failed: '+self.geo_error,'red')
        else: self.put(8,3,f'{len(self.geo_options)} matches'+(' | Filter: '+self.geo_filter if self.geo_filter else ''),'muted')
        h,w=self.s.getmaxyx(); count=max(1,h-15)
        start=max(0,self.geo_sel-count+1)
        for i,(_,label) in enumerate(self.geo_options[start:start+count],start):
            self.put(10+i-start,3,' '+label,'select' if i==self.geo_sel else 'white')
        if level==3:
            self.put(h-5,3,'Select an airport to center the radar.' if self.geo_return=='adsb' else 'Select an airport to use its coordinates and find nearby channels.','muted')
        else: self.put(h-5,3,'Counts are indexed airports; city names are served municipalities.','muted')
        self.hint('↑↓ Select  Enter Open  S Search  C Clear  U Refresh  Esc Back')

    def geo_key(self,k):
        if self.air_busy: return
        if k=='u': self.geo_open(refresh=True); return
        if k=='s':
            query=self.prompt('Filter current list by name or code',self.geo_filter)
            if query is not None: self.geo_filter=query; self.geo_rebuild()
            return
        if k=='c': self.geo_filter=''; self.geo_rebuild(); return
        n=len(self.geo_options)
        if k in (curses.KEY_UP,curses.KEY_DOWN,curses.KEY_PPAGE,curses.KEY_NPAGE):
            count=max(1,self.s.getmaxyx()[0]-15)
            step={curses.KEY_UP:-1,curses.KEY_DOWN:1,curses.KEY_PPAGE:-count,curses.KEY_NPAGE:count}[k]
            self.geo_sel=max(0,min(n-1,self.geo_sel+step)); return
        if k in ('\n','\r',curses.KEY_ENTER) and n:
            key,_=self.geo_options[self.geo_sel]
            if len(self.geo_path)<3:
                self.geo_path.append(key); self.geo_filter=''; self.geo_rebuild()
            else:
                airport=self.geo_airports[key]
                if self.geo_return=='adsb':
                    self.page='adsb'; self.set_radar_airport(airport); return
                self.page='airband'
                label=('DEMO airport ' if self.demo else 'Airport ')+airport['code']+(' / '+airport['iata'] if airport.get('iata') else '')
                self.air_lookup(location=(airport['lat'],airport['lon']),position_source=label)

    def air_listen(self,hz,label):
        self.from_airband=True; self.air_label=label; self.tune('AM',hz)

    def air_key(self,k):
        if k==curses.KEY_UP: self.air_sel=max(0,self.air_sel-1)
        elif k==curses.KEY_DOWN: self.air_sel=min(max(0,len(self.air_rows)-1),self.air_sel+1)
        elif k in ('\n','\r',curses.KEY_ENTER) and self.air_rows:
            c=self.air_rows[self.air_sel]; self.air_listen(c['hz'],c['code']+' / '+c['description'])
        elif k=='f':
            value=self.prompt('VHF airband frequency (MHz)', '118.000')
            if value is not None:
                try:
                    hz=frequency(value)
                    if not airband.LOW<=hz<airband.HIGH: raise ValueError('Use 118 to below 137 MHz.')
                    self.air_listen(hz,'Manual tuning')
                except ValueError as exc: self.flash(str(exc))
        elif k in ('a','c','g','w','l','r','u'):
            if self.air_busy: self.flash('A location lookup is already running.'); return
            if k=='a':
                value=self.prompt('Airport IATA / ICAO code (e.g. YYZ or CYYZ)','')
                if value is not None:
                    try: self.air_lookup(airport_code=airband.normalize_airport_code(value))
                    except ValueError as exc: self.flash(str(exc))
            elif k=='c': self.geo_open(return_page='airband')
            elif k=='g':
                self.air_lookup(use_gps=True,allow_wifi=self.air_wifi_consent())
            elif k=='w':
                if self.air_wifi_consent(): self.air_lookup(wifi_only=True,allow_wifi=True)
                else: self.flash('Wi-Fi positioning declined. Use G or L.')
            elif k=='u':
                self.geo_airports={}; self.geo_labels={}
                self.air_lookup(location=self.air_location,refresh=True)
            elif k=='l':
                default='' if self.air_location is None else ', '.join(map(str,self.air_location))
                value=self.prompt('Latitude, longitude (decimal degrees)',default)
                if value is not None:
                    try:
                        lat,lon=value.split(','); self.air_lookup(location=airband.coordinates(lat,lon),position_source='Manual')
                    except ValueError: self.flash('Enter valid latitude, longitude (e.g. 43.6, -79.6).')
            else:
                value=self.prompt('Search radius in km (1-500)',self.air_radius)
                if value is not None:
                    try:
                        radius=int(value)
                        if not 1<=radius<=500: raise ValueError
                        self.air_radius=radius
                        if self.air_location is not None:
                            self.air_rows=[]; self.air_sel=0; self.air_lookup(location=self.air_location)
                    except ValueError: self.flash('Use a radius from 1 to 500 km.')

    def favorites(self):
        self.header('SAVED STATIONS','Enter to listen, D to delete. Esc returns to radio.')
        h,_=self.s.getmaxyx(); items=self.cfg['favorites']; n=max(1,h-12); start=max(0,self.sel-n+1)
        if not items: self.put(8,4,'No saved stations yet. Press S while listening.','muted')
        for i,x in enumerate(items[start:start+n],start):
            self.put(7+i-start,4,f" {x['name']:<24} {fmt(x['hz']):>15}  {x['mode']}",'select' if i==self.sel else 'white')
        self.hint('↑ ↓ Select   Enter Listen   D Delete   Esc Back')

    def adsb(self):
        if self.radar_view: self.radar_page(); return
        self.header('AIR TRAFFIC / ADS-B','1090 MHz | Local messages / database enrichment | First seen UTC')
        aircraft=self.radar_snapshot()
        index=adsb_radar.selected_index(aircraft,self.radar_selected)
        self.radar_selected=aircraft[index]['hex'] if aircraft else None
        messages=self.radar_messages
        self.put(6,3,f'Aircraft: {len(aircraft)} | Messages: '+(f'{messages:,}' if messages is not None else '-')+' | Auto refresh','gold',True)
        self.put(7,3,(f'Sort: <10s by distance from {self.radar_label or "airport"}' if self.radar_center is not None else 'Sort: <10s by altitude')+' | Older by age','muted')
        self.put(8,3,self.air_info.status,'muted')
        h,w=self.s.getmaxyx()
        columns=adsb_radar.table_columns(w,self.radar_center is not None)
        first=9+len(columns)+1
        region=self.photo_region(False)
        count=max(1,((region[0] if region else h-5)-first)//len(columns))
        start,end=adsb_radar.sidebar_window(len(aircraft),index,count)
        for j,group in enumerate(columns):
            self.put(9+j,3,adsb_radar.table_line(group),'muted')
        self.line(first-1)
        visible_rows=aircraft[start:end]
        history=getattr(self,'air_history',None)
        first_dates=history.first_seen_dates([a['hex'] for a in visible_rows]) if history else {}
        for i,a in enumerate(visible_rows,start):
            values=adsb_radar.table_values(dict(a,first_seen_at=first_dates.get(a['hex'].strip().lower())),
                                         self.air_info.details(a),self.radar_center)
            for j,group in enumerate(columns):
                self.put(first+(i-start)*len(columns)+j,3,adsb_radar.table_line(group,values),
                         adsb_radar.altitude_color(a),False,a['hex']==self.radar_selected)
        if not aircraft: self.put(first,3,'Waiting for aircraft... check antenna, placement and decoder status.','muted')
        history_error=getattr(getattr(self,'air_history',None),'error','') or getattr(getattr(self,'observatory',None),'error','')
        self.put(h-5,3,history_error or 'Routes are database estimates | N online U database | Times UTC','red' if history_error else 'muted')
        self.photo_preview(region,aircraft[index] if aircraft else None)
        preview='B Preview '+('ON' if region else 'ON (hidden)' if getattr(self,'photo_preview_on',False) else 'OFF')
        self.hint('X Observatory L Receiver G GPS H History M Radar I Info '+preview+' F Photo O Link ↑↓ A Code C Browse R Restart')

    def air_info_toggle(self):
        if self.demo:
            self.flash('Demo mode: no external aircraft lookups.'); return
        if self.air_info_online:
            self.air_info_online=False; self.air_info.status='Online lookups off'; return
        if os.environ.get('HEXDB_API_KEY'):
            prompt='HexDB sends hex/callsign only. Type YES to enable for this session'
            expected='YES'
        else:
            prompt='HexDB private hobby use only (hexdb.io/terms). Type PRIVATE to enable'
            expected='PRIVATE'
        value=self.prompt(prompt,'')
        if value is not None and value.upper()==expected:
            self.air_info_online=True; self.air_info.status='HexDB online / cached'

    def air_info_download(self):
        if self.demo or self.air_info_db_busy: return
        answer=self.prompt('Download/update local aircraft + airline databases? Type YES','')
        if answer is None or answer.upper()!='YES': return
        self.air_info_db_busy=True
        def worker():
            try:
                count=aircraft_info.build_database()
                self.air_info_queue.put(('db',count,None))
            except Exception as exc:
                self.air_info_queue.put(('db',0,type(exc).__name__))
        threading.Thread(target=worker,daemon=True).start()

    def air_info_update(self):
        while True:
            try: event=self.air_info_queue.get_nowait()
            except queue.Empty: break
            if event[0]=='db':
                _,count,error=event; self.air_info_db_busy=False
                self.air_info.local.close()
                self.flash('Aircraft database update failed: '+error if error else f'Aircraft database: {count:,} records')
                continue
            _,kind,ident,data,error,code=event
            self.air_info.pending=None
            if error:
                self.air_info.store(kind,ident,{},ttl=300)
                self.air_info.next_request=time.monotonic()+(86400 if code==403 else 60 if code==429 else 15)
                if self.air_info_online: self.air_info.status='HexDB '+(f'HTTP {code}' if code else error)+' / backing off'
            else:
                self.air_info.store(kind,ident,data)
                self.air_info.next_request=time.monotonic()+1.5
                if self.air_info_online: self.air_info.status='HexDB online / cached'
        if self.page not in ('adsb','airinfo') or self.b.mode!='adsb': return
        tick=time.monotonic()
        if tick-self.air_info_tick<1: return
        self.air_info_tick=tick
        rows=self.radar_snapshot()
        if self.page=='airinfo' and self.air_info_current:
            live=next((a for a in rows if a['hex']==self.air_info_current['hex']),None)
            self.air_info_live=live is not None
            if live: self.air_info_current=live
        if not self.air_info_online or self.demo: return
        # Prioritize the selected live aircraft, then the visible receiver list.
        if self.page=='airinfo' and self.air_info_current:
            rows=[self.air_info_current] if self.air_info_live else []
        elif self.radar_view and not self.cfg['radar_aircraft_list']:
            rows=[a for a in rows if a['hex']==self.radar_selected]
        else:
            rows=sorted(rows,key=lambda a:a['hex']!=self.radar_selected)
        candidate=self.air_info.candidate(rows)
        if self.page=='airinfo' and rows and not self.air_info.pending and tick>=self.air_info.next_request:
            ident=aircraft_info.hex_id(rows[0].get('hex'))
            if ident and self.air_info.get('aircraft',ident) is None: candidate=('aircraft',ident)
        if candidate is None: return
        kind,ident=candidate
        self.air_info.pending=candidate
        self.air_info.next_request=tick+1.5
        key=os.environ.get('HEXDB_API_KEY')
        def worker():
            try: self.air_info_queue.put(('api',kind,ident,aircraft_info.api_lookup(kind,ident,key=key),None,None))
            except Exception as exc:
                self.air_info_queue.put(('api',kind,ident,{},type(exc).__name__,getattr(exc,'code',None)))
        threading.Thread(target=worker,daemon=True).start()

    def air_info_open(self):
        rows=adsb_radar.priority_aircraft(self.radar_rows(),self.radar_center) if self.radar_view and not self.cfg['radar_aircraft_list'] else self.radar_snapshot()
        if not rows: self.flash('No aircraft selected.'); return
        index=adsb_radar.selected_index(rows,self.radar_selected)
        self.air_info_current=rows[index]; self.air_info_live=True
        self.radar_selected=rows[index]['hex']; self.page='airinfo'; self.air_info_tick=0

    def air_info_page(self):
        self.header('AIRCRAFT INFORMATION','Local telemetry | Aircraft database / estimated route')
        a=self.air_info_current or {}; d=self.air_info.details(a)
        def val(key): return str(d.get(key) or '-')
        def rf(*keys):
            return next((str(a[k]) for k in keys if a.get(k) is not None),'-')
        h,w=self.s.getmaxyx()
        self.put(6,3,f'{val("flight_number")} | Callsign {adsb_radar.callsign(a)} | ICAO {rf("hex")}','gold',True)
        self.put(7,3,'Airline (callsign): '+val('airline')+' | Reg: '+val('registration'),'white')
        self.put(8,3,'Type: '+val('type_code')+' | '+val('model'),'white')
        self.put(9,3,'Manufacturer: '+val('manufacturer')+' | Year: '+val('year'),'white')
        self.put(10,3,'Registered owner/operator: '+val('owner'),'white')
        self.put(11,3,'Database: '+val('source')+' | '+self.air_info.status,'muted')
        self.put(12,3,'ROUTE (unverified): '+val('route')+' | '+val('updated'),'gold',True)
        self.put(13,3,'From '+val('origin')+' / To '+val('destination'),'muted')
        self.put(14,3,'RECEIVER TELEMETRY / '+('LIVE' if self.air_info_live else 'LAST SNAPSHOT - NOT LIVE'),'gold',True)
        self.put(15,3,f'Alt {rf("alt_baro","altitude")} ft | Speed {rf("gs","speed")} kt | Track {rf("track")}° | V/S {rf("baro_rate","geom_rate")} ft/min','white')
        self.put(16,3,f'Lat {rf("lat")} | Lon {rf("lon")} | Squawk {rf("squawk")} | RSSI {rf("rssi")} dBFS','white')
        self.put(17,3,f'Messages {rf("messages")} | Signal age {rf("seen")}s | Pos age {rf("seen_pos")}s','white')
        if self.radar_center:
            try:
                distance,bearing=adsb_radar.relative(self.radar_center,(a.get('lat'),a.get('lon')))
                self.put(18,3,f'From center: {distance:.1f} km / {bearing:.0f}° | Category {rf("category")}','muted')
            except (ValueError,TypeError,OverflowError): pass
        self.put(h-5,3,'~ inferred flight ID | '+('O Photo / '+(d.get('photographer') or 'credit on provider page') if d.get('photo') else 'Photo unavailable')+(' | DB updating' if self.air_info_db_busy else ''),'muted')
        self.hint('B Native photo  N Online  U Database  O Link  R Refresh  Esc Back')

    def air_info_key(self,k):
        if k=='b': self.photo_open()
        elif k=='n': self.air_info_toggle()
        elif k=='u': self.air_info_download()
        elif k=='r': self.air_info_tick=0
        elif k=='o':
            d=self.air_info.details(self.air_info_current or {})
            photo=d.get('photo')
            if not photo or not shutil.which('xdg-open'): self.flash('No photo link or desktop browser available.'); return
            try: subprocess.Popen(['xdg-open',photo],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            except OSError as exc: self.flash(str(exc))

    def photo_region(self,radar):
        if not getattr(self,'photo_preview_on',False) or self.photo_mode!='kitty': return None
        h,w=self.s.getmaxyx()
        return aircraft_photo.preview_region(h,w,radar,self.cfg['radar_legend'],self.cfg['radar_aircraft_list'])

    def photo_select(self,a):
        ident=aircraft_info.hex_id((a or {}).get('hex'))
        if ident==aircraft_info.hex_id((self.photo_current or {}).get('hex')): return
        self.photo_token+=1; self.photo_current=dict(a) if ident else None
        self.photo_result=None; self.photo_attempted=False; self.photo_since=time.monotonic()
        self.photo_status='Waiting for selection...' if ident else 'No aircraft selected'

    def photo_preview_toggle(self):
        if self.photo_preview_on:
            self.photo_preview_on=False; self.photo_clear()
            self.photo_token+=1; self.photo_current=None; self.photo_result=None; self.photo_attempted=False
            self.flash('Aircraft preview OFF'); return
        if self.photo_mode!='kitty':
            self.flash('Embedded preview requires Kitty graphics. F opens the full photo viewer.'); return
        if not self.demo and not self.photo_consent and not self.photo_choose_provider(): return
        self.photo_preview_on=True
        self.flash('Aircraft preview ON (auto hides in small terminals)')

    def photo_preview(self,region,a):
        if not getattr(self,'photo_preview_on',False): return
        if not region:
            return
        self.photo_select(a)
        if not self.photo_current: self.photo_status='No aircraft selected'
        elif self.demo: self.photo_status='Demo: no external photo requests'
        elif self.photo_current and not self.photo_attempted and not self.photo_pending:
            now=time.monotonic()
            if now>=self.photo_next and now-self.photo_since>=0.6: self.photo_fetch()
        top,x,cols,rows=region
        def line(y,text,color='muted'):
            self.put(y,x,str(text)[:cols],color)
        line(top,'PHOTO / '+adsb_radar.callsign(a or {}),'gold')
        if self.photo_result:
            line(top+1,self.photo_result['source'],'gold')
            line(top+2,'© '+self.photo_result['credit'])
            self.photo_target=(self.photo_result,top+3,x,cols,rows)
        else:
            line(top+1,self.photo_status or 'Waiting for selection...')
            line(top+2,'F Full photo | O Original')
    
    def photo_original(self):
        # Never open a previous aircraft's image after selection changes.
        if self.page=='adsb' and aircraft_info.hex_id(self.radar_selected)!=aircraft_info.hex_id((self.photo_current or {}).get('hex')):
            self.flash('No photo for the selected aircraft yet.'); return
        if not self.photo_result or not shutil.which('xdg-open'):
            self.flash('No original link or desktop browser available'); return
        try: subprocess.Popen(['xdg-open',self.photo_result['link']],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        except OSError as exc: self.flash('Cannot open photo: '+str(exc))

    def photo_preview_before_refresh(self):
        target=self.photo_target
        signature=None
        if target:
            result,y,x,cols,rows=target
            signature=('preview',id(result),y,x,cols,rows,self.s.getmaxyx())
        if signature==self.photo_frame: return None
        if self.photo_painted: self.photo_clear()
        self.photo_frame=signature
        return target

    def photo_preview_after_refresh(self,target):
        if not target: return
        result,y,x,cols,rows=target
        try:
            payload=aircraft_photo.render(result['image'],'kitty',cols,rows,aircraft_photo.cell_pixels())
            aircraft_photo.write(aircraft_photo.position_bytes(payload,y,x,self.s.getyx()))
            self.photo_painted='kitty'
        except (OSError,ValueError,ImportError) as exc:
            self.photo_result=None; self.photo_status='Preview rendering failed: '+type(exc).__name__
            self.photo_frame=None

    def photo_choose_provider(self):
        key=os.environ.get('HEXDB_API_KEY')
        if self.air_info_online:
            self.photo_consent=True; self.photo_hex=True; return True
        label=('Photo: YES=both with HexDB key, PLANES=Planespotters only' if key else
               'Photo: PRIVATE=both (HexDB hobby), PLANES=Planespotters only')
        answer=self.prompt(label,'')
        if answer is None: return False
        answer=answer.upper()
        if answer not in ('PLANES','YES' if key else 'PRIVATE'):
            self.flash('Photo lookup not enabled.'); return False
        self.photo_consent=True; self.photo_hex=answer!='PLANES'; return True

    def photo_open(self):
        if self.page=='airinfo':
            a=self.air_info_current
        else:
            rows=self.radar_snapshot()
            if self.radar_view and not self.cfg['radar_aircraft_list']:
                rows=adsb_radar.priority_aircraft(self.radar_rows(rows),self.radar_center)
            a=rows[adsb_radar.selected_index(rows,self.radar_selected)] if rows else None
        if not a or not aircraft_info.hex_id(a.get('hex')):
            self.flash('No aircraft with a valid ICAO hex selected.'); return
        if not self.demo and not self.photo_consent and not self.photo_choose_provider(): return
        self.photo_return=self.page; self.photo_select(a)
        self.photo_clear(); self.page='airphoto'
        if self.demo:
            self.photo_status='Demo: no external aircraft photos fetched'; return
        if not self.photo_attempted: self.photo_fetch()

    def photo_fetch(self):
        if self.demo: return
        if not aircraft_photo.available():
            self.photo_status='Install python3-pil using installer update/repair'; self.photo_attempted=True; return
        if self.photo_pending:
            self.photo_status='Previous photo request finishing; R retries'; return
        tick=time.monotonic()
        if tick<self.photo_next:
            self.photo_status='Photo request cooldown; R retries after 3 seconds'; return
        self.photo_token+=1; token=self.photo_token
        ident=aircraft_info.hex_id((self.photo_current or {}).get('hex'))
        if not ident: return
        self.photo_pending=True; self.photo_attempted=True; self.photo_next=tick+3
        self.photo_status='Looking up Planespotters photo / optional HexDB fallback...'
        self.photo_result=None
        allow_hex=self.photo_hex
        key=os.environ.get('HEXDB_API_KEY')
        skip_planes=tick<self.photo_backoff.get('Planespotters',0)
        skip_hex=tick<max(self.photo_backoff.get('HexDB',0),self.air_info.next_request if not self.air_info.pending else tick+1)
        def worker():
            try:
                result,status,backoff=aircraft_photo.lookup(ident,allow_hex,key,skip_planes=skip_planes,skip_hex=skip_hex)
            except Exception as exc:
                result,status,backoff=None,'Photo lookup failed: '+type(exc).__name__,{}
            self.photo_queue.put((token,result,status,backoff))
        threading.Thread(target=worker,daemon=True).start()

    def photo_update(self):
        while True:
            try: token,result,status,backoff=self.photo_queue.get_nowait()
            except queue.Empty: return
            self.photo_pending=False
            tick=time.monotonic()
            for provider,seconds in backoff.items():
                self.photo_backoff[provider]=max(self.photo_backoff.get(provider,0),tick+seconds)
                if provider=='HexDB': self.air_info.next_request=max(self.air_info.next_request,tick+seconds)
            if token==self.photo_token:
                self.photo_result=result; self.photo_status=status

    def photo_clear(self):
        if self.photo_painted:
            if self.photo_painted=='kitty': aircraft_photo.write(aircraft_photo.delete_kitty())
            else: aircraft_photo.write(b'\x1b[2J')
            self.photo_painted=None
            self.s.clearok(True)
        self.photo_frame=None

    def photo_close(self):
        self.photo_clear()
        self.page=self.photo_return
        if not self.photo_preview_on:
            self.photo_token+=1; self.photo_result=None; self.photo_current=None; self.photo_attempted=False

    def photo_page(self):
        h,w=self.s.getmaxyx()
        a=self.photo_current or {}; result=self.photo_result
        signature=(h,w,self.photo_status,id(result),self.photo_mode,self.b.error,self.b.mode)
        if not self.photo_attempted and not self.demo and self.photo_current and not self.photo_pending and time.monotonic()>=self.photo_next:
            self.photo_fetch()
            signature=(h,w,self.photo_status,id(self.photo_result),self.photo_mode,self.b.error,self.b.mode)
            result=self.photo_result
        if signature==self.photo_frame: return
        self.photo_clear()
        self.s.erase(); self.s.clearok(True)
        self.header('AIRCRAFT / PHOTO','Native terminal pixels | Selected aircraft only')
        self.put(6,3,f'{adsb_radar.callsign(a)} | ICAO {a.get("hex","-")} | '+(self.photo_mode or 'No native protocol detected'),'gold',True)
        self.put(7,3,self.photo_status,'muted')
        if result:
            self.put(8,3,result['source']+' | © '+result['credit']+' | O Original','gold')
        else:
            self.put(10,3,'No photo to display.','muted')
        if not self.photo_mode:
            self.put(10,3,'Native graphics not detected. Y selects Kitty/Sixel; O opens the original.','muted')
        self.put(h-5,3,'HexDB fallback '+('ON' if self.photo_hex else 'OFF')+' | Images are not saved to disk','muted')
        self.hint('O Original photo  Y Protocol  N Fallback  R Retry  B/Esc Back')
        self.s.refresh()
        self.photo_frame=signature
        if result and self.photo_mode:
            try:
                cell=aircraft_photo.cell_pixels()
                cols=max(1,min(w-6,100)); rows=max(1,h-15)
                payload=aircraft_photo.render(result['image'],self.photo_mode,cols,rows,cell)
                cursor=self.s.getyx()
                aircraft_photo.write(aircraft_photo.position_bytes(payload,9,3,cursor))
                self.photo_painted=self.photo_mode
            except (OSError,ValueError,ImportError) as exc:
                self.photo_status='Native rendering failed: '+type(exc).__name__
                self.photo_result=None; self.photo_frame=None

    def photo_key(self,k):
        if k=='b': self.photo_close()
        elif k=='r':
            self.photo_clear(); self.photo_attempted=False; self.photo_fetch()
        elif k=='n':
            if self.photo_hex:
                self.photo_hex=False
            elif self.air_info_online: self.photo_hex=True
            else:
                self.photo_clear()
                key=os.environ.get('HEXDB_API_KEY')
                value=self.prompt('HexDB fallback: type YES with key' if key else 'HexDB private hobby use only: type PRIVATE','')
                if value is not None and value.upper()==('YES' if key else 'PRIVATE'): self.photo_hex=True
            self.photo_frame=None
            if self.photo_hex and self.photo_result is None:
                self.photo_attempted=False; self.photo_fetch()
        elif k=='y':
            self.photo_clear()
            value=self.prompt('Native protocol: auto, kitty, sixel, off (only force if supported)','auto')
            if value is not None:
                value=value.lower()
                if value=='auto': self.photo_mode=aircraft_photo.terminal_mode()
                elif value in ('kitty','sixel'): self.photo_mode=value
                elif value=='off': self.photo_mode=None
            self.photo_frame=None
        elif k=='o': self.photo_original()

    def sat_load(self):
        self.sat_token+=1; token=self.sat_token
        self.sat_orbit=None; self.sat_position=None; self.sat_passes=[]; self.sat_busy=False; self.sat_epoch=None; self.sat_tick=0
        if self.sat_location is None:
            self.sat_status='L: set observer coordinates / H: reuse Airband location'; return
        if self.demo:
            self.sat_status='SIMULATED motion only; no real pass prediction'; return
        if not satellites.available():
            self.sat_status='Install python3-skyfield (installer update/repair) for tracking'; return
        self.sat_busy=True; self.sat_status='Loading cached orbital elements and calculating passes...'
        norad=satellites.PRESETS[self.sat_sel][1]; location=tuple(self.sat_location)
        def worker():
            try:
                fields,_,warning=satellites.elements(norad)
                orbit=satellites.Orbit(fields,location)
                self.sat_queue.put((token,orbit,orbit.passes(),orbit.epoch_age(),warning))
            except Exception as exc:
                self.sat_queue.put((token,None,[],None,str(exc)))
        threading.Thread(target=worker,daemon=True).start()

    def sat_set_location(self,loc):
        self.sat_location=list(airband.coordinates(*loc))
        self.b.stop(); self.sat_control=None
        self.cfg['satellite_location']=self.sat_location; self.save(); self.sat_load()

    def sat_update(self):
        while True:
            try: token,orbit,passes,epoch,error=self.sat_queue.get_nowait()
            except queue.Empty: break
            if token!=self.sat_token: continue
            self.sat_busy=False; self.sat_orbit=orbit; self.sat_passes=passes; self.sat_epoch=epoch
            self.sat_status=(error or 'CelesTrak orbital data / predicted, not live RF') if orbit else 'Tracking failed: '+error
            self.sat_tick=0
        tick=time.monotonic()
        if (self.page in ('satellites','satgallery') or self.sat_schedule or self.sat_control) and tick-self.sat_tick>=1:
            self.sat_tick=tick
            try:
                if self.demo: self.sat_position=satellites.demo_position(tick)
                elif self.sat_orbit: self.sat_position=self.sat_orbit.position()
            except Exception as exc:
                self.sat_position=None; self.sat_status='Prediction failed: '+str(exc)
            if self.sat_control:
                if self.b.mode not in ('satlisten','satcapture'):
                    self.sat_control=None
                elif self.sat_position is not None and self.sat_orbit is not None and self.sat_orbit.epoch_age()<=7:
                    try: self.sat_write_shift(self.sat_control)
                    except OSError as exc: self.sat_status='Doppler control failed: '+str(exc)
                else: self.sat_status='Auto Doppler prediction unavailable; holding last correction'
            if self.sat_schedule:
                now=dt.datetime.now(dt.timezone.utc)
                seconds=satellites.scheduled_seconds(self.sat_schedule,now)
                if seconds is not None:
                    self.sat_schedule=None
                    if seconds>0 and self.sat_orbit and self.sat_orbit.epoch_age()<=7: self.sat_start_capture(seconds)
                    else: self.sat_status='Scheduled pass missed or orbital data stale; arm again'
        if self.b.mode=='satlisten' and any(job.poll() is not None for job in self.b.jobs):
            self.b.fail('Satellite audio pipeline stopped; E shows logs')
            self.sat_control=None
        if self.sat_record:
            job=self.sat_record['job']
            if job.poll() is not None or tick>=self.sat_record['deadline']:
                self.sat_finish()
        if self.sat_decode and self.sat_decode.poll() is not None:
            code=self.sat_decode.returncode; self.sat_decode=None; self.b.stop()
            if self.sat_decode_kind=='SSTV':
                self.sat_status='SSTV decoded; G opens image gallery' if code==0 else ('No complete supported SSTV frame found' if code==2 else 'SSTV decode failed; E logs')
            else: self.sat_status='SatDump finished; G opens image gallery' if code==0 else 'SatDump failed; E shows logs'

    def sat_write_shift(self,path):
        shift=satellites.doppler(self.sat_hz,self.sat_position[3]) if self.sat_position else 0
        temp=path.with_suffix('.tmp'); temp.write_text(str(shift)); temp.replace(path)

    def sat_can_correct(self):
        return self.sat_orbit is not None and self.sat_position is not None and self.sat_orbit.epoch_age()<=7 and sat_doppler.available()

    def sat_corrected_pipeline(self,kind,seconds=None,path=None):
        if not self.sat_can_correct(): raise ValueError('Auto Doppler needs fresh orbital data and NumPy/SciPy')
        if not shutil.which('rtl_sdr'): raise ValueError('Install rtl-sdr')
        rate=satellites.IQ_RATE if kind=='LRPT' else sat_doppler.FM_RATE
        center=self.sat_hz+sat_doppler.OFFSET
        if center>1766000000: raise ValueError('Offset tune exceeds receiver range')
        control=self.b.dir/'sat_shift.txt'; self.sat_write_shift(control)
        args=['rtl_sdr','-f',str(center),'-s',str(rate)]+self.b.common()
        if seconds is not None: args+=['-n',str(rate*seconds)]
        source=self.b.spawn(args+['-'],stdout=subprocess.PIPE,bufsize=0)
        worker=[sys.executable,str(Path(__file__).resolve().with_name('sat_doppler.py')),str(rate),kind,str(control)]
        if path is not None:
            with path.open('wb') as output:
                job=self.b.spawn(worker,stdin=source.stdout,stdout=output)
        else:
            command=player(satellites.AUDIO_RATE)
            if not command: raise ValueError('No supported audio player')
            job=self.b.spawn(worker,stdin=source.stdout,stdout=subprocess.PIPE,bufsize=0)
            self.b.spawn(command,stdin=job.stdout)
            job.stdout.close()
        source.stdout.close()
        self.sat_control=control
        return job

    def sat_arm(self):
        if self.sat_schedule:
            self.sat_schedule=None; self.sat_status='Scheduled recording cancelled'; return
        if self.demo or not self.sat_orbit or self.sat_orbit.epoch_age()>7:
            self.flash('Scheduling needs fresh real orbital data.'); return
        now=dt.datetime.now(dt.timezone.utc)
        passes=[p for p in self.sat_passes if p[2]>now]
        if not passes: self.flash('No future pass; U recalculates'); return
        value=self.prompt(f'Arm pass number 1-{len(passes)} (1 = next pass)', '1')
        if value is None: return
        try:
            index=int(value)-1
            if not 0<=index<len(passes): raise ValueError('Invalid pass number')
            window=satellites.pass_window(passes[index],dt.datetime.now(dt.timezone.utc))
            if self.cfg['satellite_auto_doppler'] and not self.sat_can_correct():
                raise ValueError('Auto Doppler needs fresh tracking and NumPy/SciPy')
            answer=self.prompt('Arm '+window[0].strftime('%d %H:%M UTC')+'? Keep app open. Type YES','')
            if answer is None or answer.upper()!='YES': return
            self.b.stop(); self.sat_control=None; self.sat_schedule=window
            self.sat_status='Armed one pass; S cancels. Leave Satellites open.'
        except (ValueError,OverflowError) as exc: self.flash(str(exc))

    def sat_capture(self):
        if self.sat_record:
            self.sat_finish(); return
        if self.sat_decode or self.sat_schedule: self.flash('Stop decode or cancel schedule first.'); return
        if self.demo: self.flash('Demo mode does not record RF.'); return
        kind=satellites.PRESETS[self.sat_sel][3]
        value=self.prompt('Record duration in seconds (1-1200)', '600')
        if value is None: return
        try:
            seconds=int(value)
            if not 1<=seconds<=satellites.MAX_SECONDS: raise ValueError('Choose 1-1200 seconds')
            need=satellites.capture_bytes(kind,seconds)
            answer=self.prompt(f'Record {need/1e6:.0f} MB at {self.sat_hz/1e6:.5f} MHz? Type YES','')
            if answer is None or answer.upper()!='YES': return
            self.sat_start_capture(seconds)
        except (ValueError,OSError) as exc: self.sat_status='Capture failed: '+str(exc)

    def sat_start_capture(self,seconds):
        kind=satellites.PRESETS[self.sat_sel][3]
        try:
            if not 1<=seconds<=satellites.MAX_SECONDS: raise ValueError('Invalid duration')
            root=satellites.CAPTURES; root.mkdir(parents=True,exist_ok=True)
            need=satellites.capture_bytes(kind,seconds)
            # PCM and WAV coexist briefly while finalizing.
            if shutil.disk_usage(root).free<need*(2 if kind!='LRPT' else 1)+100_000_000:
                raise ValueError('Insufficient disk space')
            corrected=self.cfg['satellite_auto_doppler']
            if corrected and not self.sat_can_correct(): raise ValueError('Auto Doppler needs fresh tracking and NumPy/SciPy')
            directory=satellites.capture_directory()
            path=directory/('signal.cu8' if kind=='LRPT' else 'audio.pcm')
            args=satellites.capture_command(self.sat_hz,kind,seconds,self.b.common(),path)
            if not corrected and not shutil.which(args[0]): raise ValueError('Install rtl-sdr')
            self.b.begin('satcapture'); self.sat_control=None
            job=self.sat_corrected_pipeline(kind,seconds,path) if corrected else self.b.spawn(args)
            self.sat_record=dict(job=job,kind=kind,path=path,dir=directory,started=time.time(),
                                 deadline=time.monotonic()+seconds,hz=self.sat_hz,corrected=corrected)
            self.sat_status='Recording; R stops and saves. Do not unplug receiver.'
        except (ValueError,OSError) as exc:
            self.b.stop(); self.sat_control=None; self.sat_status='Capture failed: '+str(exc)

    def sat_finish(self):
        record=self.sat_record
        if not record: return
        self.sat_record=None; self.sat_control=None
        code=record['job'].poll()
        self.b.stop()
        try:
            raw=record['path']
            if not raw.exists() or raw.stat().st_size<2:
                raise ValueError('No received samples; see E logs')
            if record['kind']!='LRPT':
                out=satellites.pcm_to_wav(raw,record['dir']/'audio.wav')
                raw.unlink(); record['path']=out
            info=dict(frequency_hz=record['hz'],kind=record['kind'],started_utc=record['started'],
                      sample_rate=satellites.IQ_RATE if record['kind']=='LRPT' else satellites.AUDIO_RATE,
                      format='cu8' if record['kind']=='LRPT' else 'WAV PCM16 mono',
                      decoder_exit=code, doppler_corrected=record.get('corrected',False))
            satellites.atomic_json(record['dir']/'capture.json',info)
            self.sat_last=record
            self.sat_status=('Partial capture saved: ' if code not in (0,None) else 'Capture saved: ')+str(record['dir'])
        except (ValueError,OSError) as exc: self.sat_status='Capture failed: '+str(exc)

    def sat_decode_last(self):
        if self.sat_record or self.sat_decode or self.sat_schedule: return
        if not self.sat_last:
            self.flash('Record a satellite pass first.'); return
        record=self.sat_last
        if record['kind']=='LRPT':
            if not shutil.which('satdump'):
                self.flash('Install SatDump; IQ file is retained.'); return
            rate=self.prompt('LRPT symbol rate: 72 or 80 (verify broadcast)','72')
            if rate not in ('72','80'): return
            output=record['dir']/('decoded-'+rate)
            command=satellites.decode_command(record['path'],output,satellites.PIPELINES[rate=='80'],record['started'])
            kind='LRPT'
        else:
            if not sat_sstv.available():
                self.flash('Native SSTV needs NumPy/SciPy.'); return
            output=record['dir']/'sstv'
            command=[sys.executable,str(Path(__file__).resolve().with_name('sat_sstv.py')),str(record['path']),str(output)]
            kind='SSTV'
        if output.exists():
            self.flash('Output folder already exists. Move it before decoding again.'); return
        try:
            self.b.begin('satdecode'); self.sat_control=None
            self.sat_decode_kind=kind; self.sat_decode=self.b.spawn(command)
            self.sat_status='Decoding '+kind+'; E shows logs'
        except OSError as exc:
            self.b.stop(); self.sat_status='Decode failed: '+str(exc)

    def sat_gallery_open(self):
        self.sat_gallery=[] if self.demo else satellites.image_gallery()
        self.sat_gallery_sel=0; self.page='satgallery'

    def sat_gallery_page(self):
        self.header('SATELLITES / IMAGE GALLERY','Local received images | newest first | Enter opens desktop viewer')
        h,w=self.s.getmaxyx()
        self.put(6,3,f'{len(self.sat_gallery)} images (up to 500)','gold')
        count=max(1,h-14); start=max(0,self.sat_gallery_sel-count+1)
        for i,p in enumerate(self.sat_gallery[start:start+count],start):
            try: label=str(p.relative_to(satellites.CAPTURES))
            except ValueError: label=p.name
            self.put(8+i-start,3,' '+label,'select' if i==self.sat_gallery_sel else 'white')
        if not self.sat_gallery: self.put(9,3,'No received images. Record and decode a pass first.','muted')
        self.hint('↑↓ Select  Enter Open image  U Refresh  Esc Satellites')

    def sat_gallery_key(self,k):
        if k=='u': self.sat_gallery_open(); return
        if k in (curses.KEY_UP,curses.KEY_DOWN):
            self.sat_gallery_sel=max(0,min(len(self.sat_gallery)-1,self.sat_gallery_sel+(-1 if k==curses.KEY_UP else 1)))
        elif k in ('\n','\r',curses.KEY_ENTER) and self.sat_gallery:
            path=self.sat_gallery[self.sat_gallery_sel]
            if not shutil.which('xdg-open'): self.flash('Install xdg-utils or open file manually.'); return
            try:
                if path.is_symlink() or not path.is_file() or satellites.CAPTURES.resolve() not in path.resolve().parents:
                    raise OSError('Image no longer available')
                subprocess.Popen(['xdg-open',str(path.resolve())],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            except OSError as exc: self.flash(str(exc))

    def sat_page(self):
        self.header('SATELLITES / RECEIVE','Pass predictions | FM voice / packet / SSTV | Meteor LRPT')
        h,w=self.s.getmaxyx(); name,norad,_,kind,note=satellites.PRESETS[self.sat_sel]
        location='not set' if self.sat_location is None else '{:.4f}, {:.4f}'.format(*self.sat_location)
        self.put(6,3,'Observer: '+location+' | L edit / H Airband','muted')
        self.put(7,3,f'{self.sat_sel+1}/{len(satellites.PRESETS)} {name}  [NORAD {norad}]','gold',True)
        self.put(8,3,f'{self.sat_hz/1e6:.5f} MHz | {kind} | {note}','white')
        p=self.sat_position
        if p:
            az,el,dist,rate=p; shift=satellites.doppler(self.sat_hz,rate)
            self.put(9,3,f'Az {az:5.1f}°  El {el:+5.1f}°  Range {dist:.0f} km  '+('ABOVE HORIZON' if el>=0 else 'BELOW HORIZON'),'green' if el>=0 else 'muted')
            self.put(10,3,f'Doppler {shift:+d} Hz | Suggested tune {(self.sat_hz+shift)/1e6:.6f} MHz | '+('AUTO' if self.cfg['satellite_auto_doppler'] else 'MANUAL'),'gold')
        else: self.put(9,3,'No orbital prediction yet. Tracking is optional.','muted')
        if self.sat_epoch is not None:
            self.put(11,3,f'Element age: {self.sat_epoch:.1f} days'+(' | STALE > 7 days' if self.sat_epoch>7 else ''),'red' if self.sat_epoch>7 else 'muted')
        self.put(12,3,'UPCOMING PASSES (UTC, above 10°) / next 48 h','gold',True)
        passes=[p for p in self.sat_passes if p[2]>dt.datetime.now(dt.timezone.utc)]
        for i,(rise,peak,end,el) in enumerate(passes[:max(0,h-20)]):
            start=rise.strftime('%d %H:%M') if rise else 'in progress'
            self.put(13+i,3,f'{i+1} {start:>11}  peak {peak:%H:%M} end {end:%H:%M} max {el:.0f}°','white')
        if not passes: self.put(13,3,'No predicted passes loaded' if not self.sat_orbit else 'No remaining passes; U recalculates','muted')
        # Optional compact sky view; never crowd the text in narrow terminals.
        if w>=110 and h>=28 and p:
            rx,ry=12,6; cx=w-17; cy=13
            for (x,y),mark in adsb_radar.ring_cells(rx,ry).items():
                self.put(cy+y,cx+x,mark,'muted')
            for x,y,mark in ((0,-ry,'N'),(0,ry,'S'),(-rx,0,'W'),(rx,0,'E'),(0,0,'+')):
                self.put(cy+y,cx+x,mark,'gold')
            cell=satellites.sky_cell(p[0],p[1],rx,ry)
            if cell is not None:
                self.put(cy+cell[1],cx+cell[0],'●','green',True)
            self.put(cy+ry+1,cx-rx,'Horizon / zenith +','muted')
        status=self.sat_status
        if self.sat_schedule:
            status='ARMED '+self.sat_schedule[0].strftime('%d %H:%M UTC')+' | S cancel'
        if self.sat_record:
            seconds=max(0,int(self.sat_record['deadline']-time.monotonic()))
            status=f'RECORDING | {seconds}s remaining | R stop/save'+(' | AUTO DOPPLER' if self.sat_control else '')
        self.put(h-7,3,status,'gold')
        self.put(h-6,3,'Last: '+str(self.sat_last['dir']) if self.sat_last else 'Recordings are saved locally; F changes nominal frequency.','muted')
        self.put(h-5,3,'L Location H Airband F Freq U Refresh A Auto Doppler X Tune E Logs','muted')
        self.hint('↑↓ Preset Enter Listen R Record S Arm D Decode G Gallery Space Stop')

    def sat_key(self,k):
        if self.sat_record:
            if k in ('r',' '): self.sat_finish()
            return
        if self.sat_decode:
            if k==' ': self.b.stop(); self.sat_decode=None; self.sat_status='Decode stopped; partial output retained'
            return
        if self.sat_schedule:
            if k in ('s',' '): self.sat_schedule=None; self.sat_status='Scheduled recording cancelled'
            return
        if self.sat_busy and k in (curses.KEY_UP,curses.KEY_DOWN,'l','h','u'):
            self.flash('Orbital lookup in progress.'); return
        if k in (curses.KEY_UP,curses.KEY_DOWN):
            self.b.stop(); self.sat_control=None
            self.sat_sel=(self.sat_sel+(-1 if k==curses.KEY_UP else 1))%len(satellites.PRESETS)
            self.sat_hz=satellites.PRESETS[self.sat_sel][2]; self.sat_load()
        elif k=='l':
            default=','.join(map(str,self.sat_location)) if self.sat_location else ''
            value=self.prompt('Observer latitude,longitude (saved locally)',default)
            if value is not None:
                try: self.sat_set_location(value.split(','))
                except (ValueError,TypeError,OverflowError): self.flash('Enter valid decimal latitude,longitude')
        elif k=='h':
            if self.air_location is None: self.flash('Set a location in Airband first.')
            else: self.sat_set_location(self.air_location)
        elif k=='u':
            self.b.stop(); self.sat_control=None; self.sat_load()
        elif k=='s': self.sat_arm()
        elif k=='g': self.sat_gallery_open()
        elif k=='a':
            self.b.stop(); self.sat_control=None
            self.cfg['satellite_auto_doppler']=not self.cfg['satellite_auto_doppler']; self.save()
            self.sat_status='Auto Doppler '+('ON; Enter listen / R record' if self.cfg['satellite_auto_doppler'] else 'OFF')
        elif k=='f':
            value=self.prompt('Nominal downlink in MHz',self.sat_hz/1e6)
            if value is not None:
                try:
                    hz=frequency(value)
                    if hz<24_000_000: raise ValueError('Use a VHF/UHF downlink')
                    self.b.stop(); self.sat_control=None; self.sat_hz=hz
                except (ValueError,OverflowError) as exc: self.flash(str(exc))
        elif k in ('\n','\r',curses.KEY_ENTER,'x'):
            if satellites.PRESETS[self.sat_sel][3]=='LRPT':
                self.flash('Digital LRPT: use R to record IQ, then D to decode.'); return
            if k=='x' and self.sat_position is None:
                self.flash('No Doppler prediction.'); return
            hz=self.sat_hz+(satellites.doppler(self.sat_hz,self.sat_position[3]) if k=='x' else 0)
            if self.cfg['satellite_auto_doppler'] and k!='x' and not self.demo:
                try:
                    self.b.begin('satlisten'); self.sat_control=None; self.sat_corrected_pipeline('FM')
                    self.sat_status='Listening with continuous predicted Doppler correction'
                except (ValueError,OSError) as exc:
                    self.b.stop(); self.sat_control=None; self.sat_status=str(exc)
            else:
                self.sat_control=None; self.b.audio('NFM',hz); self.sat_status=f'Listening {hz/1e6:.6f} MHz | X retunes for current Doppler'
        elif k=='r': self.sat_capture()
        elif k=='d': self.sat_decode_last()
        elif k==' ': self.b.stop(); self.sat_control=None; self.sat_status='Receiver stopped'

    def set_radar_airport(self,airport):
        self.radar_center=adsb_radar.position(airport['lat'],airport['lon'])
        self.radar_label=airport['code']+(' / '+airport['iata'] if airport.get('iata') else '')
        self.radar_selected=None; self.radar_view=True

    def radar_lookup(self,code):
        if self.air_busy:
            self.flash('A location lookup is already running.'); return
        self.air_busy=True; self.radar_pending=True; self.radar_token+=1
        token=self.radar_token
        def worker():
            try:
                if self.demo: airports,_=airband.demo_airports()
                else: _,_,airports=airband.load_directory(include_airports=True)
                airport=airband.airport_by_code(airports,code)
                self.air_queue.put(('radar_center',token,airport,None))
            except Exception as exc:
                self.air_queue.put(('radar_center',token,None,str(exc)))
        threading.Thread(target=worker,daemon=True).start()

    def restart_adsb(self):
        if getattr(self,'observatory',None): self.observatory.restart()
        self.radar_history.clear(); self.radar_sample_at=0
        self.b.adsb()

    def update_radar_history(self):
        observatory=getattr(self,'observatory',None)
        if observatory:
            adsb_context=(self.b.mode=='adsb' or getattr(self,'page',None) in ('adsb','observatory','airinfo','airhistory','airphoto')
                          or (getattr(self,'page',None)=='airgeo' and getattr(self,'geo_return',None)=='adsb'))
            if adsb_context:
                # GPS configuration/status must work even without valid decoder JSON.
                observatory.poll_gps()
                if self.b.mode!='adsb': observatory.decoder_idle()
            else: observatory.stop()
        if self.b.mode!='adsb':
            if self.radar_history.tracks: self.radar_history.clear()
            self.radar_sample_at=0
            return
        tick=time.monotonic()
        if tick-self.radar_sample_at<1: return
        self.radar_sample_at=tick
        self.radar_history.prune(tick)
        data=self.b.aircraft()
        if not isinstance(data,dict): return
        now=time.time()
        stamp=now
        age=0
        if not self.demo:
            try: modified=(self.b.adsdir/'aircraft.json').stat().st_mtime
            except OSError: return
            stamp=aircraft_history.snapshot_timestamp(data,modified,now)
            if stamp is None: return
            age=max(0,now-min(stamp,modified))
        aircraft=data.get('aircraft')
        if isinstance(aircraft,list):
            # Record every decoded address, not only recent or plotted aircraft.
            self.air_history.capture(aircraft,stamp)
            if getattr(self,'observatory',None): self.observatory.capture(aircraft,stamp,now)
            self.radar_history.update(aircraft,tick,age)

    def radar_snapshot(self):
        self.radar_messages=None
        if self.b.mode!='adsb': return []
        data=self.b.aircraft()
        if not isinstance(data,dict): return []
        now=time.time()
        stamp=now
        # Do not plot or timestamp a stale decoder snapshot.
        if not self.demo:
            try: modified=(self.b.adsdir/'aircraft.json').stat().st_mtime
            except OSError: return []
            stamp=aircraft_history.snapshot_timestamp(data,modified,now)
            if stamp is None: return []
        messages=data.get('messages')
        if isinstance(messages,int) and not isinstance(messages,bool) and messages>=0: self.radar_messages=messages
        aircraft=data.get('aircraft')
        if not isinstance(aircraft,list): return []
        rows=adsb_radar.recent_aircraft(aircraft)
        for row in rows:
            row['last_seen_at']=aircraft_history.seen_at(row,stamp)
        return adsb_radar.priority_aircraft(rows,self.radar_center)

    def radar_rows(self,aircraft=None):
        if self.radar_center is None: return []
        if aircraft is None: aircraft=self.radar_snapshot()
        return adsb_radar.visible(aircraft,self.radar_center,self.radar_range)

    def radar_page(self):
        self.header('AIR TRAFFIC / RADAR','1090 MHz | North up | Local reported positions only')
        if self.radar_pending: self.put(6,3,'Looking up airport...', 'gold')
        if self.radar_center is None:
            self.put(8,3,'No radar center selected. Press A for an airport code or C to browse.','gold')
            self.put(10,3,'Example: YYZ or CYYZ. The receiver continues collecting locally.','muted')
            self.hint('X Observatory H History A Airport C Browse M Table R Restart Esc')
            return
        aircraft=self.radar_snapshot()
        rows=self.radar_rows(aircraft)
        show_list=self.cfg['radar_aircraft_list']
        choices=aircraft if show_list else adsb_radar.priority_aircraft(rows,self.radar_center)
        index=adsb_radar.selected_index(choices,self.radar_selected)
        active=choices[index] if choices else None
        self.radar_selected=active['hex'] if active else None
        plotted={a['hex']:a for a in rows}
        selected=plotted.get(self.radar_selected)
        h,w=self.s.getmaxyx()
        self.put(7,3,f'{self.radar_label} | Radius {self.radar_range} km | {len(rows)} positioned aircraft','gold',True)
        # The legend occupies a sidebar, preserving map height on small terminals.
        legend=self.cfg['radar_legend']
        labels=self.cfg['radar_callsigns']
        map_left,map_right=adsb_radar.map_bounds(w,show_list,legend)
        region=self.photo_region(True)
        if region: map_right=min(map_right,region[1]-3)
        map_top=9; map_bottom=h-8
        ry=max(2,min((map_bottom-map_top)//2,(map_right-map_left)//4)); rx=2*ry
        cx=(map_left+map_right)//2; cy=(map_top+map_bottom)//2
        cells=adsb_radar.ring_cells(rx,ry)
        for (x,y),mark in cells.items(): self.put(cy+y,cx+x,mark,'muted')
        if self.cfg['radar_trails'] and selected:
            # Keep history for all aircraft, but draw only the highlighted one.
            points=self.radar_history.points(selected['hex'])
            for (x,y),color in adsb_radar.trail_cells(points,self.radar_center,self.radar_range,rx,ry).items():
                self.put(cy+y,cx+x,'•',color,True)
        compass=[(cx,cy-ry,'N'),(cx,cy+ry,'S'),(cx-rx,cy,'W'),(cx+rx,cy,'E'),(cx,cy,'+')]
        for x,y,mark in compass: self.put(y,x,mark,'gold',True)
        # Closest wins when symbols overlap; selected aircraft always wins.
        markers={}
        for a in reversed(rows):
            x,y=adsb_radar.plot_cell(a['distance'],a['bearing'],self.radar_range,rx,ry)
            if (x,y)==(0,0): continue
            markers[cx+x,cy+y]=a
        if selected:
            x,y=adsb_radar.plot_cell(selected['distance'],selected['bearing'],self.radar_range,rx,ry)
            markers[cx+x,cy+y]=selected
        priority=sorted(markers.items(),key=lambda item:(item[1]['hex']!=self.radar_selected,item[1]['distance']))
        label_points=[]
        for (x,y),a in priority:
            color=adsb_radar.altitude_color(a)
            self.put(y,x,adsb_radar.heading_symbol(a.get('track')),color,True,a['hex']==self.radar_selected)
            label_points.append((x,y,adsb_radar.callsign(a),color))
        shown=0
        if labels:
            reserved=set(markers)|{(x,y) for x,y,_ in compass}
            placed=adsb_radar.label_positions(label_points,reserved,(map_left,8,map_right,map_bottom))
            for x,y,label,color in placed: self.put(y,x,label,color)
            shown=len(placed)
        if show_list:
            divider=map_left-2; airline_width=divider-13
            for y in range(8,map_bottom+1): self.put(y,divider,'│','muted')
            self.put(8,3,f'TRACKED {len(aircraft)} / NEAR','gold',True)
            self.put(9,3,'FLIGHT    TYPE   AGE','muted')
            capacity=max(1,(map_bottom-10)//2)
            start,end=adsb_radar.sidebar_window(len(aircraft),index,capacity)
            for i,a in enumerate(aircraft[start:end],start):
                age=a['signal_age']; d=self.air_info.details(a)
                age_text=f'{age:.1f}s' if age is not None else '?'
                mark='+' if a['hex'] in plotted else '-'
                flight=d.get('flight_number') or adsb_radar.callsign(a)
                first=f'{flight[:8]:8} {(d.get("type_code") or "-")[:4]:4} {age_text:>5} {mark}'
                second=f'{(d.get("airline") or "-")[:airline_width]:<{airline_width}} {(d.get("route") or "-")[:9]:9}'
                y=10+2*(i-start); color=adsb_radar.altitude_color(a); chosen=a['hex']==self.radar_selected
                self.put(y,3,first,color,False,chosen)
                self.put(y+1,3,second,'muted',False,chosen)
            if not aircraft: self.put(10,3,'Waiting for signals','muted')
            self.put(map_bottom,3,f'{start+1}-{end}/{len(aircraft)} +map -off' if aircraft else '+ map / - not plotted','muted')
        if legend:
            lx=region[1] if region else w-24
            for y in range(8,map_bottom+1): self.put(y,lx-2,'│','muted')
            self.put(8,lx,'ALTITUDE (ft)','gold',True)
            for i,(color,label) in enumerate(adsb_radar.ALTITUDE_LEGEND,9):
                self.put(i,lx,'■ '+label,color,True)
            self.put(15,lx,'↑ Track / o Unknown','white')
            self.put(16,lx,'+ Center / Inverse sel','gold')
            if map_bottom>=17: self.put(17,lx,'• Selected trail','muted')
            if not all(color in self.colors for color,_ in adsb_radar.ALTITUDE_LEGEND):
                self.put(8,lx,'ALTITUDE (no colors)','muted',True)
        if region and not legend:
            for y in range(8,map_bottom+1): self.put(y,region[1]-2,'│','muted')
        self.photo_preview(region,active)
        label_status=f'Callsigns ON {shown}/{len(rows)}' if labels else 'Callsigns OFF'
        trail_status='Trail ON (10 min)' if self.cfg['radar_trails'] else 'Trail OFF'
        self.put(6,3,label_status+' | '+trail_status+' | List '+('ON' if show_list else 'OFF')+' | Net '+('ON' if getattr(self,'air_info_online',False) else 'OFF'),'muted')
        if self.radar_pending: self.put(6,3,'Looking up airport...','gold')
        if selected:
            a=selected
            call=adsb_radar.callsign(a)
            self.put(h-7,3,f'{index+1}/{len(choices)} {call} [{a["hex"]}]  {a["distance"]:.1f} km / {a["bearing"]:.0f} deg','gold')
            alt=a.get('alt_baro',a.get('altitude','-')); speed=a.get('gs',a.get('speed','-'))
            self.put(h-6,3,f'Alt {alt} ft | Speed {speed} kt | Track {a.get("track","-")} | Pos age {a["position_age"]:.0f}s','white')
        elif active:
            age=active['signal_age']
            self.put(h-7,3,f'{index+1}/{len(choices)} {adsb_radar.callsign(active)} [{active["hex"]}] | Not plotted','gold')
            alt=active.get('alt_baro',active.get('altitude','-')); speed=active.get('gs',active.get('speed','-'))
            self.put(h-6,3,f'Alt {alt} ft | Speed {speed} kt | Signal age '+(f'{age:.1f}s' if age is not None else '?')+' | No recent in-range position','white')
        else:
            self.put(h-7,3,'No recent aircraft positions within this range.','muted')
            self.put(h-6,3,'Try a larger radius or check the table for unpositioned aircraft.','muted')
        history_error=getattr(getattr(self,'air_history',None),'error','') or getattr(getattr(self,'observatory',None),'error','')
        self.put(h-5,3,history_error or f'Rings {self.radar_range/2:g}/{self.radar_range} km | T List | L Callsigns | V Legend | P Trail | E Logs','red' if history_error else 'muted')
        preview='B Preview '+('ON' if region else 'ON (hidden)' if getattr(self,'photo_preview_on',False) else 'OFF')
        self.hint('X Observatory H History M Table I Info '+preview+' F Photo O Link A Code C Browse +/- Zoom ↑↓')

    def adsb_key(self,k):
        if k=='m': self.radar_view=not self.radar_view
        elif k=='h': self.air_history.open(); self.page='airhistory'
        elif k=='x': self.observatory.open(); self.page='observatory'
        elif k in ('l','g') and not self.radar_view:
            self.observatory.open('2'); self.page='observatory'; self.observatory.key(k)
        elif k=='i': self.air_info_open()
        elif k=='b': self.photo_preview_toggle()
        elif k=='f': self.photo_open()
        elif k=='o': self.photo_original()
        elif k=='n': self.air_info_toggle()
        elif k=='u': self.air_info_download()
        elif k=='a':
            if self.air_busy: self.flash('A location lookup is already running.'); return
            code=self.prompt('Radar center: IATA / ICAO airport code (YYZ or CYYZ)','')
            if code is not None:
                try: self.radar_lookup(airband.normalize_airport_code(code))
                except ValueError as exc: self.flash(str(exc))
        elif k=='c': self.geo_open(return_page='adsb')
        elif k=='r': self.restart_adsb()
        elif k=='t' and self.radar_view:
            self.cfg['radar_aircraft_list']=not self.cfg['radar_aircraft_list']; self.save()
        elif k=='p' and self.radar_view:
            self.cfg['radar_trails']=not self.cfg['radar_trails']; self.save()
        elif k=='l' and self.radar_view:
            self.cfg['radar_callsigns']=not self.cfg['radar_callsigns']; self.save()
        elif k=='v' and self.radar_view:
            self.cfg['radar_legend']=not self.cfg['radar_legend']; self.save()
        elif k=='z' and self.radar_view: self.radar_range=50
        elif k in ('+','=','-','_') and self.radar_view:
            ranges=adsb_radar.RANGES; index=ranges.index(self.radar_range)
            self.radar_range=ranges[max(0,min(len(ranges)-1,index+(-1 if k in ('+','=') else 1)))]
        elif k in (curses.KEY_UP,curses.KEY_DOWN):
            step=-1 if k==curses.KEY_UP else 1
            if self.radar_view:
                rows=self.radar_snapshot() if self.cfg['radar_aircraft_list'] else adsb_radar.priority_aircraft(self.radar_rows(),self.radar_center)
                if rows:
                    index=adsb_radar.selected_index(rows,self.radar_selected)
                    self.radar_selected=rows[(index+step)%len(rows)]['hex']
            else:
                rows=self.radar_snapshot()
                if rows:
                    index=adsb_radar.selected_index(rows,self.radar_selected)
                    self.radar_selected=rows[(index+step)%len(rows)]['hex']

    def reset_scan(self):
        self.bins=[]; self.peaks=[]; self.scan_sel=0; self.sweeps=0; self.repeat=True; self.b.scan(self.band)

    def scan_update(self):
        result=self.b.scan_result(self.band)
        if result is not None:
            self.bins=[x for x in result if self.band[1]<=x[0]<self.band[2]]
            selected=self.peaks[self.scan_sel][0] if self.peaks else None
            self.floor,self.peaks=find_peaks(self.bins,self.threshold); self.sweeps+=1
            self.scan_sel=next((i for i,p in enumerate(self.peaks) if p[0]==selected),0)
            if self.repeat: self.b.scan(self.band)
            else: self.b.stop()

    def scan_page(self):
        _,lo,hi,step,mode=self.band
        self.header('SPECTRUM SCANNER',f'{self.band[0]}  |  {fmt(lo)} to {fmt(hi)}  |  requested bin {step/1000:g} kHz')
        self.put(7,3,f"Sweeps: {self.sweeps}   Peaks: {len(self.peaks)}   Threshold: +{self.threshold} dB   {'SWEEPING' if self.b.mode else 'PAUSED'}",'gold',True)
        h,w=self.s.getmaxyx(); width=min(w-8,90)
        if self.bins:
            levels=[]; n=len(self.bins)
            for i in range(width):
                group=self.bins[i*n//width:max(i*n//width+1,(i+1)*n//width)]; levels.append(max(p for _,p in group))
            top=max(self.floor+18,max(levels)); span=max(1,top-self.floor)
            for r in range(4):
                threshold=self.floor+span*(4-r)/4
                self.put(9+r,3,''.join('█' if p>=threshold else ' ' for p in levels),'gold')
            self.put(13,3,'─'*width,'muted')
        else: self.put(10,3,'Waiting for the first sweep. Broad ranges may take longer.','muted')
        self.put(14,3,'FREQUENCY           ABOVE FLOOR     RELATIVE POWER','muted')
        count=max(1,h-20); start=max(0,self.scan_sel-count+1)
        for i,(hz,p,delta) in enumerate(self.peaks[start:start+count],start):
            self.put(15+i-start,3,f' {fmt(hz):<19} +{delta:5.1f} dB       '+'█'*min(22,max(1,round(delta/2))), 'select' if i==self.scan_sel else 'white')
        if self.bins and not self.peaks: self.put(15,3,'No peaks above threshold. Try lowering it with - or changing bands.','muted')
        self.hint('B Bands  C Custom  ↑↓ Select  Enter Listen  +/- dB  Space Pause  Esc')

    def scan_key(self,k):
        if k=='b': self.page='bands'; self.sel=0
        elif k=='c':
            try:
                lo=self.prompt('Start frequency (MHz)',self.band[1]/1e6)
                if lo is None: return
                hi=self.prompt('End frequency (MHz)',self.band[2]/1e6)
                if hi is None: return
                step=self.prompt('Requested bin width (kHz)',self.band[3]/1000)
                if step is None: return
                a,b,c=frequency(lo),frequency(hi),round(float(step)*1000)
                if not 1000<=c<=1_000_000 or b<=a or (b-a)/c>30000 or b-a<c: raise ValueError('Invalid range/bin. Use 1–1000 kHz bins, max 30,000 bins.')
                if a<24_000_000<=b and self.cfg['hf']=='direct': raise ValueError('Split HF and VHF scans when direct sampling is selected.')
                m=self.prompt('Listen mode: FM, AM or NFM','NFM')
                if m is None: return
                if m.upper() not in ('FM','AM','NFM'): raise ValueError('Choose FM, AM or NFM.')
                self.band=('Custom',a,b,c,m.upper()); self.reset_scan()
            except (ValueError,OverflowError) as e: self.flash(str(e))
        elif k==curses.KEY_UP: self.scan_sel=max(0,self.scan_sel-1)
        elif k==curses.KEY_DOWN: self.scan_sel=min(max(0,len(self.peaks)-1),self.scan_sel+1)
        elif k in ('+','=','-','_'):
            self.threshold=max(2,min(40,self.threshold+(1 if k in ('+','=') else -1))); self.floor,self.peaks=find_peaks(self.bins,self.threshold); self.scan_sel=0
        elif k==' ':
            if self.b.mode: self.repeat=False; self.b.stop()
            else: self.repeat=True; self.b.scan(self.band)
        elif k=='r': self.reset_scan()
        elif k in ('\n','\r',curses.KEY_ENTER) and self.peaks:
            self.from_scan=True; self.tune(self.band[4],self.peaks[self.scan_sel][0])

    def settings(self):
        self.header('RECEIVER SETTINGS','Defaults work for most devices. Select a setting to change it.')
        rows=[('Device index',self.cfg['device']),('Tuner gain',self.cfg['gain']),('PPM correction',self.cfg['ppm']),('HF reception',self.cfg['hf']),('Restore defaults','Keep saved stations')]
        for i,(a,b) in enumerate(rows): self.put(7+i*2,3,f' {a:<20} {b}', 'select' if i==self.sel else 'white')
        self.put(18,3,'Native: HF-capable drivers. Direct: Q-branch audio on compatible V3.','muted')
        self.put(19,3,'HF sweeps need native/auto HF support. Ordinary sticks may lack HF.','muted')
        self.hint('↑ ↓ Select   Enter Change   Esc Home')

    def settings_key(self):
        try:
            if self.sel==0:
                x=self.prompt('RTL-SDR device index',self.cfg['device'])
                if x is None: return
                if int(x)<0: raise ValueError('Use a nonnegative device index.')
                self.cfg['device']=int(x)
            elif self.sel==1:
                x=self.prompt('Gain: auto or dB (0–50)',self.cfg['gain'])
                if x is None: return
                if x.lower()!='auto' and not 0<=float(x)<=50: raise ValueError('Gain must be auto or 0–50 dB.')
                self.cfg['gain']=x.lower() if x.lower()=='auto' else str(float(x))
            elif self.sel==2:
                x=self.prompt('Frequency correction PPM (-200 to 200)',self.cfg['ppm'])
                if x is None: return
                if not -200<=int(x)<=200: raise ValueError('PPM out of range.')
                self.cfg['ppm']=int(x)
            elif self.sel==3: self.cfg['hf']='direct' if self.cfg['hf']=='native' else 'native'
            else:
                favorites=self.cfg['favorites']; self.cfg.update(DEFAULTS); self.cfg['favorites']=favorites; self.b.volume=self.cfg['volume']
            self.save(); self.flash('Settings updated.')
        except ValueError as e: self.flash(str(e))

    def diagnostics(self):
        self.header('DIAGNOSTICS','Software availability and receiver troubleshooting.')
        tools=[('FM / AM','rtl_fm'),('Scanner','rtl_power'),('Receiver test','rtl_test'),('Audio','paplay / aplay / play'),('ADS-B','dump1090-mutability / readsb / dump1090-fa / dump1090')]
        for i,(label,names) in enumerate(tools):
            found=next((n for n in names.split(' / ') if shutil.which(n)),None)
            self.put(7+i*2,3,f'{label:<16} '+(found or 'NOT INSTALLED'),'green' if found else 'red')
        self.put(17,3,'FM stereo: '+('available' if fm_stereo.tool('royal-fm-demux') else 'not installed')+' | RDS: '+('available' if fm_stereo.tool('redsea') else 'not installed'),'muted')
        self.put(18,3,'Run T for a short USB receiver test (no RF mode running).','muted')
        self.hint('T Test receiver   Esc Home')

    def test(self):
        if self.demo: self.flash('Demo: no hardware accessed.'); return
        if not shutil.which('rtl_test'): self.flash('Install rtl-sdr first.'); return
        self.s.timeout(100); self.flash('Testing USB receiver for 3 seconds...'); self.draw()
        try:
            p=subprocess.Popen(['rtl_test','-d',str(self.cfg['device'])],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
            try: out,_=p.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                p.terminate()
                try: out,_=p.communicate(timeout=2)
                except subprocess.TimeoutExpired: p.kill(); out,_=p.communicate()
            msg=out.decode(errors='replace'); self.b.log.write_text(msg); self.page='logs'; self.offset=0
        except OSError as e: self.flash(str(e))

    def logs(self):
        self.header('BACKEND DETAILS','Scroll to inspect receiver messages.')
        try: lines=self.b.log.read_text(errors='replace').splitlines()
        except OSError: lines=[]
        h,w=self.s.getmaxyx(); count=max(1,h-12); wrapped=[]
        for line in lines:
            wrapped.extend(line[i:i+max(1,w-7)] for i in range(0,max(1,len(line)),max(1,w-7)))
        self.offset=max(0,min(self.offset,max(0,len(wrapped)-count)))
        for i,line in enumerate(wrapped[self.offset:self.offset+count]): self.put(7+i,3,line)
        if not wrapped: self.put(7,3,'No backend messages.','muted')
        self.hint('↑ ↓ Scroll   Esc Back')

    def draw(self):
        h,w=self.s.getmaxyx()
        if self.page=='airphoto' and h>=24 and w>=78:
            self.photo_page(); return
        self.photo_target=None
        if self.photo_painted and (self.page!='adsb' or h<24 or w<78): self.photo_clear()
        self.s.erase()
        if h<24 or w<78:
            self.put(1,1,'Resize terminal to at least 78 × 24.','gold'); self.put(3,1,'Q quit'); self.s.refresh(); return
        if self.page=='bands':
            self.header('SCAN BANDS','Select a ready-to-use frequency range.')
            for i,(name,lo,hi,step,mode) in enumerate(BANDS): self.put(7+i*2,3,f' {name:<18} {fmt(lo):>14} to {fmt(hi):<14} {mode}', 'select' if i==self.sel else 'white')
            self.hint('↑ ↓ Select   Enter Start scan   Esc Back')
        else: {'home':self.home,'antenna':self.antenna.draw,'morse':self.morse.draw,'airband':self.air_page,'satellites':self.sat_page,'satgallery':self.sat_gallery_page,'airgeo':self.geo_page,'radio':self.radio,'favorites':self.favorites,'adsb':self.adsb,'airinfo':self.air_info_page,'airhistory':self.air_history.draw,'observatory':self.observatory.draw,'scan':self.scan_page,'settings':self.settings,'diag':self.diagnostics,'logs':self.logs}[self.page]()
        target=self.photo_preview_before_refresh()
        self.s.refresh()
        self.photo_preview_after_refresh(target)

    def key(self,k):
        if isinstance(k,str): k=k.lower()
        if k=='q' or k=='\x03': self.running=False; return
        if k==curses.KEY_RESIZE:
            if self.photo_painted: self.photo_clear()
            if self.page=='airhistory': self.air_history.refresh()
            return
        if self.gain_trial:
            if k in ('c','\x1b'): self.finish_gain_trial(True)
            return
        if k=='\x1b':
            if self.page=='radio' and self.fm_analyzer: self.fm_analyzer=False; return
            if self.page=='home': self.running=False
            elif self.page=='airgeo':
                if self.geo_path and not self.air_busy:
                    self.geo_path.pop(); self.geo_filter=''; self.geo_rebuild()
                else: self.page=self.geo_return
            elif self.page=='airphoto': self.photo_close()
            elif self.page=='airhistory':
                if not self.air_history.back(): self.page='adsb'
            elif self.page=='observatory':
                if not self.observatory.back(): self.page='adsb'
            elif self.page=='airinfo': self.page='adsb'
            elif self.page=='adsb' and self.radar_view:
                self.radar_view=False
            elif self.page=='satgallery': self.page='satellites'
            elif self.page=='favorites': self.page='radio'
            elif self.page=='bands': self.page='scan'
            elif self.page=='radio' and self.from_airband:
                self.from_airband=False; self.next_tune=0; self.page='airband'; self.b.stop(); self.b.error=''
            elif self.page=='radio' and self.from_scan:
                self.from_scan=False; self.next_tune=0; self.page='scan'; self.repeat=False; self.b.stop(); self.b.error=''
            elif self.page=='logs': self.page=getattr(self,'log_return','diag'); self.offset=0
            else: self.go_home()
            return
        if k=='e' and self.page in ('radio','adsb','scan','diag','satellites'):
            self.log_return=self.page; self.page='logs'; self.offset=0; return
        enter=k in ('\n','\r',curses.KEY_ENTER)
        if self.page in ('home','settings','bands','favorites'):
            n={'home':len(MENU),'settings':5,'bands':len(BANDS),'favorites':len(self.cfg['favorites'])}[self.page]
            if k==curses.KEY_UP: self.sel=max(0,self.sel-1)
            elif k==curses.KEY_DOWN: self.sel=min(max(0,n-1),self.sel+1)
            elif self.page=='home' and isinstance(k,str) and k in '1234567890': self.enter(9 if k=='0' else int(k)-1)
            elif enter and n:
                if self.page=='home': self.enter(self.sel)
                elif self.page=='settings': self.settings_key()
                elif self.page=='bands': self.band=BANDS[self.sel]; self.page='scan'; self.reset_scan()
                else:
                    x=self.cfg['favorites'][self.sel]
                    if self.from_airband and (x['mode']!='AM' or not airband.LOW<=x['hz']<airband.HIGH): self.from_airband=False
                    self.air_label=x['name']; self.tune(x['mode'],x['hz'])
            elif self.page=='favorites' and k=='d' and n:
                del self.cfg['favorites'][self.sel]; self.sel=max(0,min(self.sel,n-2)); self.save(); self.flash('Station deleted.')
        elif self.page=='antenna': self.antenna.key(k)
        elif self.page=='morse': self.morse.key(k)
        elif self.page=='satellites': self.sat_key(k)
        elif self.page=='satgallery': self.sat_gallery_key(k)
        elif self.page=='airband': self.air_key(k)
        elif self.page=='airgeo': self.geo_key(k)
        elif self.page=='radio': self.radio_key(k)
        elif self.page=='scan': self.scan_key(k)
        elif self.page=='adsb': self.adsb_key(k)
        elif self.page=='airhistory': self.air_history.key(k)
        elif self.page=='observatory': self.observatory.key(k)
        elif self.page=='airinfo': self.air_info_key(k)
        elif self.page=='airphoto': self.photo_key(k)
        elif self.page=='diag' and k=='t': self.log_return='diag'; self.test()
        elif self.page=='logs':
            if k==curses.KEY_UP: self.offset=max(0,self.offset-1)
            elif k==curses.KEY_DOWN: self.offset+=1

    def run(self):
        try:
            while self.running:
                self.b.check()
                self.b.update_metrics(); self.gain_update()
                self.update_radar_history(); self.sat_update(); self.air_info_update(); self.photo_update()
                self.air_update()
                if self.next_tune and time.monotonic()>=self.next_tune: self.tune(self.radio_mode,self.hz)
                if self.b.mode=='scan': self.scan_update()
                if self.page=='antenna': self.antenna.update()
                if self.page=='morse': self.morse.update()
                self.draw()
                try: k=self.s.get_wch()
                except curses.error: continue
                if self.s.getmaxyx()[0]<24 or self.s.getmaxyx()[1]<78:
                    if k in ('q','Q','\x1b'): break
                    continue
                self.key(k)
        finally:
            try:
                if self.sat_record: self.sat_finish()
            finally:
                try: self.photo_clear()
                finally: self.air_history.close(); self.air_info.local.close(); self.b.close()


def main():
    p=argparse.ArgumentParser(description='Royal SDR | terminal radio receiver'); p.add_argument('--demo',action='store_true',help='Run with simulated data and no SDR or audio tools'); p.add_argument('--version',action='version',version=VERSION); args=p.parse_args()
    if not sys.stdin.isatty() or not sys.stdout.isatty(): p.error('Run this program inside an interactive terminal.')
    def terminate(signum, frame): raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,terminate)
    signal.signal(signal.SIGHUP,terminate)
    try: curses.wrapper(lambda s: App(s,args.demo).run())
    except KeyboardInterrupt: pass
    except curses.error as e: print(f'Terminal error: {e}. Try a larger terminal and a valid TERM setting.',file=sys.stderr); return 1
    return 0

if __name__=='__main__': sys.exit(main())
