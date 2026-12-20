"""Receive-only antenna profiling and offline, calibrated S11 analysis.

RTL power values are relative observations, not antenna gain, SWR or resonance.
Touchstone data must come from a separately calibrated network analyzer.
"""
import csv
import curses
import datetime as dt
import json
import math
import os
from pathlib import Path
import shutil
import statistics
import time
import uuid

from release_info import namespace

PRESETS = (
    ('FM broadcast', 88_000_000, 108_000_000, 100_000),
    ('Airband', 118_000_000, 137_000_000, 25_000),
    ('2m VHF', 144_000_000, 148_000_000, 25_000),
    ('Weather', 162_400_000, 162_550_000, 5_000),
    ('70cm UHF', 430_000_000, 450_000_000, 50_000),
    ('ADS-B vicinity', 1080_000_000, 1100_000_000, 100_000),
    ('Broad VHF/UHF', 24_000_000, 1200_000_000, 500_000),
)
PASSES = 3
MAX_POINTS = 30000


def scan_range(lo, hi, step):
    if not (24_000_000 <= lo < hi <= 1766_000_000 and 1000 <= step <= 1_000_000
            and 2 <= (hi-lo)/step <= MAX_POINTS):
        raise ValueError('Use 24–1766 MHz, 1–1000 kHz bins, 2–30,000 bins.')
    return lo, hi, step


def rtl_bins(path, lo, hi):
    """Read one rtl_power sweep; use median for overlapping bins."""
    bins = {}
    with open(path, newline='') as f:
        for row in csv.reader(f):
            try:
                low, high, step = map(float, row[2:5])
                if not all(map(math.isfinite, (low, high, step))) or step <= 0 or int(row[5]) <= 0:
                    continue
                for i, value in enumerate(row[6:]):
                    try:
                        hz, power = round(low+i*step), float(value)
                    except (ValueError, OverflowError):
                        continue
                    if lo <= hz < hi and hz < high and math.isfinite(power):
                        bins.setdefault(hz, []).append(power)
            except (ValueError, IndexError, OverflowError):
                continue
    return {hz: statistics.median(v) for hz, v in bins.items()}


def combine(sweeps):
    if len(sweeps) != PASSES or not all(sweeps):
        raise ValueError('Three valid sweeps are required.')
    common = set.intersection(*(set(s) for s in sweeps))
    if len(common) < 2 or len(common) < .9*max(map(len, sweeps)):
        raise ValueError('Sweep grids differ or contain too few valid bins. Retry.')
    return [[hz, statistics.median(s[hz] for s in sweeps)] for hz in sorted(common)]


def demo_sweep(lo, hi, step, pass_no, variant=0):
    # Bounded synthetic observations; labeled demo throughout UI.
    count = max(2, (hi-lo)//step)
    return {lo+i*step: -48+2*math.sin(i*.11)+
            23*math.exp(-((i-count*.33)/max(1,count*.025))**2)+
            13*math.exp(-((i-count*.74)/max(1,count*.018))**2)+
            .7*math.sin(i*.57+pass_no)+variant*math.sin(i*.03)
            for i in range(count) if lo+i*step < hi}


def read_s1p(path):
    """Touchstone 1.x, one-port S parameters, RI/MA/DB, positive real 50 Ω.
    Reject non-50-ohm files rather than silently misreporting match.
    """
    factors = {'hz': 1, 'khz': 1e3, 'mhz': 1e6, 'ghz': 1e9}
    path = Path(path)
    if path.suffix.lower() != '.s1p':
        raise ValueError('Choose a one-port Touchstone .s1p file.')
    if path.stat().st_size > 8_000_000:
        raise ValueError('Touchstone file exceeds 8 MB.')
    options = None
    points = []
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.split('!', 1)[0].strip().lower()
        if not line:
            continue
        if line.startswith('#'):
            tokens = line[1:].split()
            if options or len(tokens) != 5 or tokens[0] not in factors or tokens[1] != 's' or tokens[2] not in ('ri','ma','db') or tokens[3] != 'r' or float(tokens[4]) != 50:
                raise ValueError('Expected # <unit> S RI/MA/DB R 50.')
            options = tokens
            continue
        if not options or len(line.split()) != 3:
            raise ValueError('Expected Touchstone 1.x with one S11 point per line.')
        f, a, b = map(float, line.split())
        hz = round(f*factors[options[0]]) if math.isfinite(f) else 0
        if hz <= 0 or not all(map(math.isfinite, (a,b))) or (points and hz <= points[-1][0]):
            raise ValueError('Invalid or non-increasing S11 frequency/value.')
        if options[2] == 'ri':
            gamma = complex(a,b)
        else:
            if options[2] == 'ma' and a < 0:
                raise ValueError('Invalid S11 magnitude.')
            mag = 10**(a/20) if options[2] == 'db' else a
            phase = math.radians(b)
            gamma = mag*complex(math.cos(phase), math.sin(phase))
        mag = abs(gamma)
        # Values >=1 indicate an invalid/passive-limit measurement; don't invent finite SWR.
        if not math.isfinite(mag) or mag >= 1:
            raise ValueError('S11 magnitude must be below 1; check calibration and sweep.')
        impedance = 50*(1+gamma)/(1-gamma)
        points.append([hz, (1+mag)/(1-mag), -20*math.log10(max(mag,1e-15)), impedance.real, impedance.imag])
        if len(points)>MAX_POINTS:
            raise ValueError('Import at most 30,000 S11 points.')
    if len(points)<2:
        raise ValueError('At least two S11 points required.')
    return points


def demo_s11():
    points=[]
    for i in range(241):
        hz=130_000_000+i*125_000
        z=complex(58, (hz-145_250_000)/70_000)
        mag=abs((z-50)/(z+50))
        points.append([hz,(1+mag)/(1-mag),-20*math.log10(mag),z.real,z.imag])
    return points


def match_summary(points):
    idx = min(range(len(points)), key=lambda i: points[i][1])
    lo = hi = idx
    if points[idx][1] <= 2:
        while lo > 0 and points[lo-1][1] <= 2: lo -= 1
        while hi+1 < len(points) and points[hi+1][1] <= 2: hi += 1
        bandwidth = (points[lo][0], points[hi][0], lo==0, hi==len(points)-1)
    else:
        bandwidth = None
    # Reactance-zero crossings are candidate resonance frequencies, not SWR minima.
    resonances = []
    for left,right in zip(points,points[1:]):
        if left[4] == 0:
            resonances.append(left[0])
        elif left[4]*right[4] < 0:
            resonances.append(round(left[0] - left[4]*(right[0]-left[0])/(right[4]-left[4])))
    if points[-1][4] == 0: resonances.append(points[-1][0])
    return points[idx], bandwidth, resonances


def compatible(a,b):
    if not a or not b or a['kind'] != b['kind']:
        return False
    if a['kind'] == 'rx' and a['settings'] != b['settings']:
        return False
    return [p[0] for p in a['points']] == [p[0] for p in b['points']]


def profile(kind, points, settings, name='Unsaved'):
    return dict(schema=1, kind=kind, points=points, settings=settings, name=name,
                created=dt.datetime.now(dt.timezone.utc).isoformat())


def valid_profile(p):
    if not isinstance(p,dict) or p.get('schema') != 1 or p.get('kind') not in ('rx','s11'):
        return False
    pts = p.get('points')
    if not isinstance(pts,list) or not 2 <= len(pts) <= MAX_POINTS:
        return False
    if not isinstance(p.get('settings'),dict) or not isinstance(p.get('name'),str) or not isinstance(p.get('created'),str):
        return False
    size = 2 if p['kind']=='rx' else 5
    try:
        return all(isinstance(row,list) and len(row)==size and all(math.isfinite(v) for v in row)
                   and row[0]>0 and (p['kind']=='rx' or row[1]>=1) for row in pts) and all(
                   a[0]<b[0] for a,b in zip(pts,pts[1:]))
    except (TypeError, ValueError, OverflowError):
        return False


def storage():
    return Path(os.environ.get('XDG_DATA_HOME',Path.home()/'.local/share'))/namespace()/'antenna-lab'


def save_profile(p, root):
    root.mkdir(parents=True,exist_ok=True)
    path = root/(uuid.uuid4().hex+'.json')
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(p,allow_nan=False)+'\n')
    tmp.replace(path)
    return path


def load_profiles(root):
    profiles = []
    for path in sorted(root.glob('*.json'),key=lambda p:p.name):
        try:
            if path.stat().st_size > 8_000_000: continue
            p=json.loads(path.read_text())
            if valid_profile(p): profiles.append(p)
        except (OSError,ValueError): continue
    return sorted(profiles,key=lambda p:p['created'],reverse=True)


def export_profile(p, root):
    root.mkdir(parents=True,exist_ok=True)
    path=root/(uuid.uuid4().hex+'.csv')
    with path.open('x',newline='') as f:
        out=csv.writer(f)
        out.writerow(['frequency_hz','relative_rtl_power_db'] if p['kind']=='rx' else
                     ['frequency_hz','swr','return_loss_db','resistance_ohm','reactance_ohm'])
        out.writerows(p['points'])
    return path


def plot_rows(a,b,width,height=5):
    """Plot comparable profiles on one frequency and value scale."""
    start, end = a['points'][0][0],a['points'][-1][0]
    spans=max(1,end-start)
    traces=[]
    for p in (a,b):
        if p is None: continue
        bins={}
        for hz,v,*_ in p['points']:
            col=min(width-1,int((hz-start)*(width-1)/spans))
            bins.setdefault(col,[]).append(v)
        # Preserve peaks for reception and dips for SWR.
        agg=max if p['kind']=='rx' else min
        traces.append({col:agg(v) for col,v in bins.items()})
    vals=[v for trace in traces for v in trace.values()]
    low,high=min(vals),max(vals)
    if high-low<.01: high=low+1
    rows=[[' ']*width for _ in range(height)]
    for i,trace in enumerate(traces):
        for x,v in trace.items():
            y=height-1-round((v-low)/(high-low)*(height-1))
            rows[y][x]='*' if rows[y][x]!=' ' else ('o' if i==0 else '+')
    return [''.join(r) for r in rows], low, high


class Lab:
    def __init__(self, app):
        self.a=app
        self.band=0
        self.custom=None
        self.gain=20.0
        self.current=None
        self.reference=None
        self.sweeps=[]
        self.busy=False
        self.job=None
        self.settings=None
        self.status='Connect an antenna. S starts a reception profile.'
        self.picker=None
        self.choices=[]
        self.selected=0
        self.demo_profiles=[]
        self.demo_variant=0
        self.marker=None

    def range(self):
        return self.custom or PRESETS[self.band]

    def settings_now(self):
        _,lo,hi,step=self.range()
        return dict(lo=lo,hi=hi,step=step,gain=self.gain,device=self.a.cfg['device'],
                    ppm=self.a.cfg['ppm'],passes=PASSES,interval=3,window='hamming')

    def start(self):
        b=self.a.b
        if not self.a.demo and not shutil.which('rtl_power'):
            self.status='Install rtl-sdr (rtl_power missing).'; return
        self.settings=self.settings_now()
        self.sweeps=[]; self.busy=True; self.picker=None
        self.status='Capturing three sweeps with fixed manual gain. Space cancels.'
        b.begin('antenna')
        self.next_pass()

    def next_pass(self):
        b=self.a.b
        self.started=time.monotonic()
        self.job=None
        if self.a.demo: return
        s=self.settings
        self.file=b.dir/'antenna.csv'
        try:
            self.file.unlink(missing_ok=True)
            self.job=b.spawn(['rtl_power','-f',f"{s['lo']}:{s['hi']}:{s['step']}",
                              '-i','3','-1','-w','hamming','-g',str(s['gain']),
                              '-d',str(s['device']),'-p',str(s['ppm']),str(self.file)])
        except OSError as exc:
            self.cancel(str(exc))

    def cancel(self, message='Scan cancelled. Previous result kept.'):
        if self.busy: self.a.b.stop()
        self.busy=False; self.job=None; self.status=message

    def update(self):
        if not self.busy: return
        s=self.settings
        if time.monotonic()-self.started>180:
            self.cancel('Sweep timed out. Try a narrower range.'); return
        try:
            if self.a.demo:
                if time.monotonic()-self.started<.6: return
                bins=demo_sweep(s['lo'],s['hi'],s['step'],len(self.sweeps),self.demo_variant)
            else:
                if self.job is None or self.job.poll() is None: return
                if self.job.returncode: raise ValueError('Receiver failed: '+self.a.b.tail())
                bins=rtl_bins(self.file,s['lo'],s['hi'])
            if not bins: raise ValueError('No usable RF bins. Check dongle and range.')
            self.sweeps.append(bins)
            if len(self.sweeps)<PASSES:
                self.next_pass(); return
            points=combine(self.sweeps)
            self.current=profile('rx',points,s,'DEMO profile' if self.a.demo else 'Unsaved reception')
            self.demo_variant+=1
            if not compatible(self.current,self.reference): self.reference=None
            self.marker=None
            self.cancel('Reception profile complete. N saves; C compares; E exports.')
        except (OSError,ValueError) as exc:
            self.cancel(str(exc))

    def open(self):
        self.picker=None
        self.busy=False

    def choose(self,mode):
        self.choices=self.demo_profiles[:] if self.a.demo else load_profiles(storage())
        if mode=='compare':
            self.choices=[p for p in self.choices if compatible(self.current,p)]
        if not self.choices:
            self.status='No compatible saved profiles.' if mode=='compare' else 'No saved profiles.'
            return
        self.picker=mode; self.selected=0

    def draw(self):
        a=self.a; h,w=a.s.getmaxyx()
        a.header('ANTENNA LAB','Reception profile / imported calibrated S11')
        if self.picker:
            a.put(7,3,'Select a saved profile'+(' to compare' if self.picker=='compare' else ''),'gold',True)
            n=max(1,h-13); start=max(0,self.selected-n+1)
            for i,p in enumerate(self.choices[start:start+n],start):
                a.put(9+i-start,3,f"{p['name'][:28]:28} {p['kind'].upper():4} {p['created'][:16]}",
                      'select' if i==self.selected else 'white')
            a.hint('Up/Down Select | Enter Open | Backspace Cancel | Esc Home')
            return
        title,lo,hi,step=self.range()
        a.put(7,3,f'Next scan: {title} | {lo/1e6:g}–{hi/1e6:g} MHz | {step/1000:g} kHz | {self.gain:g} dB','gold',True)
        if self.busy:
            a.put(9,3,f'Sweep {len(self.sweeps)+1}/{PASSES}  |  {time.monotonic()-self.started:.1f} s','gold',True)
            a.put(11,3,'Keep the antenna and receiver unchanged during capture.','muted')
            a.hint('Space Cancel | Esc Home'); return
        p=self.current
        if not p:
            a.put(9,3,'No result yet. RTL reception does NOT measure tuning or SWR.','muted')
            a.put(11,3,'S: run three receive-only scans. I: import calibrated 50-ohm S11.')
        else:
            points=p['points']; match=p['kind']=='s11'
            if match:
                best,bw,zeros=match_summary(points)
                a.put(8,3,f"{p['name']} | S11: best match {best[0]/1e6:.4f} MHz, SWR {best[1]:.2f}:1",'gold',True)
                a.put(9,3,f'Return loss {best[2]:.1f} dB | Z {best[3]:.1f} {best[4]:+.1f}j ohm')
                desc='No measured SWR <= 2' if bw is None else f'SWR <= 2: {bw[0]/1e6:.3f}–{bw[1]/1e6:.3f} MHz'+(' (edge limited)' if bw[2] or bw[3] else '')
                a.put(10,3,desc,'muted')
                a.put(11,3,'Reactance-zero candidates: '+(', '.join(f'{z/1e6:.3f}' for z in zeros[:4])+' MHz' if zeros else 'none in sweep'),'muted')
            else:
                hz,power=max(points,key=lambda x:x[1])
                a.put(8,3,f"{p['name']} | Strongest observed bin {hz/1e6:.4f} MHz ({power:.1f} rel. dB)",'gold',True)
                a.put(9,3,f"Median {statistics.median(x[1] for x in points):.1f} rel. dB | {len(points)} bins | gain {p['settings']['gain']:g} dB")
                a.put(10,3,'Ambient signals + receiver response; NOT antenna resonance, gain or SWR.','muted')
                if self.reference:
                    delta=statistics.median(x[1]-y[1] for x,y in zip(points,self.reference['points']))
                    a.put(11,3,f'vs {self.reference["name"]}: median observed change {delta:+.1f} dB','green')
            width=min(w-19,100)
            rows,low,high=plot_rows(p,self.reference,width,4)
            for i,row in enumerate(rows):
                label=f'{high-(high-low)*i/3:7.1f}'
                a.put(12+i,3,label+' |'+row,'gold' if i==0 else 'white')
            a.put(16,3,f'{points[0][0]/1e6:g} MHz ... {points[-1][0]/1e6:g} MHz | o current + reference * overlap','muted')
            if self.marker is not None:
                i=min(range(len(points)),key=lambda i:abs(points[i][0]-self.marker))
                hz,v,*_=points[i]
                value=f'{v:.2f}:1 SWR' if match else f'{v:.1f} rel. dB'
                ref=''
                if self.reference:
                    other=self.reference['points'][i][1]
                    ref=f' | ref {other:.2f}:1' if match else f' | change {v-other:+.1f} dB'
                a.put(17,3,f'Marker {hz/1e6:.4f} MHz: {value}'+ref,'green')
            elif match and self.reference:
                a.put(17,3,'Reference: '+self.reference['name'],'green')
        a.put(h-6,3,self.status,'green')
        a.put(h-5,3,'S Scan | B Band | R Range | G Gain | I Import S1P | N Save | L Load','gold')
        a.hint('C Compare  F Marker  X Clear ref  E Export CSV  Esc Home')

    def key(self,k):
        a=self.a
        if self.busy:
            if k==' ': self.cancel()
            return
        if self.picker:
            if k==curses.KEY_UP: self.selected=max(0,self.selected-1)
            elif k==curses.KEY_DOWN: self.selected=min(len(self.choices)-1,self.selected+1)
            elif k in (curses.KEY_BACKSPACE,'\x7f','\b'): self.picker=None
            elif k in ('\n','\r',curses.KEY_ENTER):
                p=self.choices[self.selected]
                if self.picker=='compare': self.reference=p
                else: self.current=p; self.reference=None; self.marker=None
                self.picker=None; self.status='Saved profile selected.'
            return
        try:
            if k=='s': self.start()
            elif k=='b':
                self.band=(self.band+1)%len(PRESETS); self.custom=None
            elif k=='r':
                _,lo,hi,step=self.range()
                values=[]
                for label,default in [('Start MHz',lo/1e6),('End MHz',hi/1e6),('Bin width kHz',step/1000)]:
                    value=a.prompt(label,default)
                    if value is None: return
                    values.append(float(value))
                self.custom=('Custom',*scan_range(round(values[0]*1e6),round(values[1]*1e6),round(values[2]*1000)))
            elif k=='g':
                value=a.prompt('Fixed tuner gain (0–49.6 dB)',self.gain)
                if value is None: return
                gain=float(value)
                if not 0<=gain<=49.6: raise ValueError('Gain must be 0–49.6 dB.')
                self.gain=gain
            elif k=='i':
                if a.demo:
                    self.current=profile('s11',demo_s11(),{'reference_ohm':50},'DEMO S11')
                    self.reference=None; self.marker=None
                    self.status='Synthetic S11 demo (no VNA or file accessed).'; return
                value=a.prompt('Calibrated 50-ohm Touchstone .s1p path','')
                if value is None: return
                path=Path(value).expanduser()
                self.current=profile('s11',read_s1p(path),{'reference_ohm':50},path.stem)
                self.reference=None; self.marker=None; self.status='Imported S11. Calibration and installation are user supplied.'
            elif k=='n' and self.current:
                name=a.prompt('Antenna / test position name',self.current['name'])
                if not name: return
                p=dict(self.current,name=name)
                if a.demo: self.demo_profiles.append(p); self.status='Saved in demo session only.'
                else: self.status='Saved locally: '+save_profile(p,storage()).name
                self.current=p
            elif k=='l': self.choose('load')
            elif k=='c' and self.current: self.choose('compare')
            elif k=='f' and self.current:
                pts=self.current['points']
                value=a.prompt('Marker frequency (MHz; nearest measured bin)',(self.marker or pts[len(pts)//2][0])/1e6)
                if value is None: return
                hz=round(float(value)*1e6)
                if not pts[0][0]<=hz<=pts[-1][0]:
                    raise ValueError('Marker must be inside the measured frequency span.')
                self.marker=hz
            elif k=='x': self.reference=None; self.marker=None; self.status='Comparison and marker cleared.'
            elif k=='e' and self.current:
                if a.demo: self.status='Demo export disabled (no files written).'
                else: self.status='CSV saved: '+export_profile(self.current,storage()).name
        except (OSError,ValueError,OverflowError) as exc:
            self.status=str(exc)
