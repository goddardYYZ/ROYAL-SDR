"""Receive-only satellite presets, cached orbital elements and capture helpers."""
import datetime as dt
import json
import math
import os
from pathlib import Path
import shutil
import tempfile
import time
from urllib.request import Request, urlopen
import wave

from release_info import VERSION, namespace

CACHE=Path(os.environ.get("XDG_CACHE_HOME",Path.home()/".cache"))/namespace()/"satellites"
CAPTURES=Path(os.environ.get("XDG_DATA_HOME",Path.home()/".local/share"))/namespace()/"satellite-captures"
REFRESH=21600
IQ_RATE=1024000
AUDIO_RATE=48000
MAX_SECONDS=1200
C_KM_S=299792.458
# Presets are nominal downlinks, not assertions of current transmission.
PRESETS=(
    ("ISS voice / SSTV",25544,145800000,"FM","SSTV events / scheduled voice"),
    ("ISS FM repeater",25544,437800000,"FM","Check ARISS status"),
    ("ISS packet / APRS",25544,145825000,"FM","1200-baud packet; external decoder"),
    ("SO-50 FM repeater",27607,436795000,"FM","Check AMSAT status"),
    ("Meteor M2-3 LRPT",57166,137100000,"LRPT","Try 137.1 / 137.9 / 137.9125 MHz"),
    ("Meteor M2-4 LRPT",59051,137912500,"LRPT","Verify active frequency and symbol rate"),
)
PIPELINES=("meteor_m2-x_lrpt","meteor_m2-x_lrpt_80k")


def available():
    try:
        from skyfield.api import EarthSatellite, load, wgs84
        from sgp4 import omm
        return True
    except ImportError:
        return False


def atomic_json(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w",dir=path.parent,delete=False) as f:
        temp=Path(f.name)
        try: json.dump(data,f)
        except Exception:
            temp.unlink()
            raise
    try: temp.replace(path)
    finally:
        if temp.exists(): temp.unlink()


def elements(norad,cache=CACHE,now=None,fetch=urlopen):
    """JSON GP/OMM, one attempted request per catalog ID per six hours."""
    norad=int(norad)
    if not 1<=norad<=999999999: raise ValueError("Invalid NORAD catalog number")
    now=time.time() if now is None else now
    cache=Path(cache); path=cache/(str(norad)+".json")
    try:
        saved=json.loads(path.read_text())
        if not isinstance(saved,dict): saved={}
    except (OSError,ValueError): saved={}
    data=saved.get("data")
    if now-float(saved.get("attempt",0))<REFRESH:
        if data: return data, float(saved.get("fetched",0)), saved.get("error","")
        raise RuntimeError(saved.get("error") or "Orbital download cooldown (6 hours)")
    saved["attempt"]=now
    atomic_json(path,saved)
    try:
        url="https://celestrak.org/NORAD/elements/gp.php?CATNR={}&FORMAT=JSON".format(norad)
        req=Request(url,headers={"User-Agent":"Royal-SDR/"+VERSION})
        with fetch(req,timeout=15) as response:
            raw=response.read(262145)
        if len(raw)>262144: raise ValueError("Oversize response")
        rows=json.loads(raw)
        if not isinstance(rows,list) or len(rows)!=1 or int(rows[0]["NORAD_CAT_ID"])!=norad:
            raise ValueError("No matching orbital elements")
        fields=rows[0]
        for key in ("EPOCH","MEAN_MOTION","ECCENTRICITY","INCLINATION","RA_OF_ASC_NODE",
                    "ARG_OF_PERICENTER","MEAN_ANOMALY","BSTAR","MEAN_MOTION_DOT",
                    "MEAN_MOTION_DDOT","EPHEMERIS_TYPE","ELEMENT_SET_NO","REV_AT_EPOCH",
                    "CLASSIFICATION_TYPE","OBJECT_ID","OBJECT_NAME"):
            if key not in fields: raise ValueError("Incomplete OMM")
        saved=dict(attempt=now,fetched=now,data=fields,error="")
        atomic_json(path,saved)
        return fields,now,""
    except (OSError,ValueError,TypeError,KeyError,IndexError) as exc:
        saved["error"]="CelesTrak download failed: "+type(exc).__name__
        if getattr(exc,"code",None): saved["error"]+=" HTTP "+str(exc.code)
        atomic_json(path,saved)
        if data: return data,float(saved.get("fetched",0)),saved["error"]
        raise RuntimeError(saved["error"]) from exc


class Orbit:
    def __init__(self,fields,location):
        from skyfield.api import EarthSatellite, load, wgs84
        self.ts=load.timescale(builtin=True)
        if hasattr(EarthSatellite,"from_omm"):
            self.sat=EarthSatellite.from_omm(self.ts,fields)
        else:
            from sgp4.api import Satrec
            from sgp4 import omm
            model=Satrec()
            omm.initialize(model,{k:str(v) for k,v in fields.items()})
            self.sat=EarthSatellite.from_satrec(model,self.ts)
        self.observer=wgs84.latlon(*location)
        self.relative=self.sat-self.observer

    def position(self,when=None):
        t=self.ts.now() if when is None else self.ts.from_datetime(when)
        top=self.relative.at(t)
        alt,az,distance=top.altaz()
        # Derivative of range; works on older Skyfield releases as well.
        p=top.position.km; v=top.velocity.km_per_s
        rate=float(sum(p*v)/distance.km)
        out=(float(az.degrees),float(alt.degrees),float(distance.km),rate)
        if not all(math.isfinite(x) for x in out): raise ValueError("Invalid orbital prediction")
        return out

    def passes(self,when=None,hours=48):
        when=when or dt.datetime.now(dt.timezone.utc)
        start=self.ts.from_datetime(when)
        end=self.ts.from_datetime(when+dt.timedelta(hours=hours))
        times,events=self.sat.find_events(self.observer,start,end,altitude_degrees=10)
        result=[]; rise=None; peak=None
        for t,event in zip(times,events):
            stamp=t.utc_datetime()
            if event==0: rise=stamp; peak=None
            elif event==1:
                elevation=float(self.relative.at(t).altaz()[0].degrees)
                if peak is None or elevation>peak[1]: peak=(stamp,elevation)
            elif event==2:
                if peak is not None:
                    result.append((rise,peak[0],stamp,peak[1]))
                rise=None; peak=None
        return result[:8]

    def epoch_age(self):
        return abs((dt.datetime.now(dt.timezone.utc)-self.sat.epoch.utc_datetime()).total_seconds())/86400


def doppler(hz,range_rate):
    return round(-hz*range_rate/C_KM_S)


def demo_position(elapsed):
    phase=(elapsed%600)/600
    return (phase*360,60*math.sin(phase*math.pi*2),900, -5*math.cos(phase*math.pi*2))


def capture_command(hz,kind,seconds,common,path):
    if not 24000000<=hz<=1766000000 or not 1<=seconds<=MAX_SECONDS:
        raise ValueError("Capture frequency or duration out of range")
    if kind=="LRPT":
        return ["rtl_sdr","-f",str(hz),"-s",str(IQ_RATE),"-n",str(IQ_RATE*seconds)]+list(common)+[str(path)]
    return ["rtl_fm","-f",str(hz),"-M","fm","-s",str(AUDIO_RATE)]+list(common)+[str(path)]


def capture_bytes(kind,seconds):
    return (IQ_RATE if kind=="LRPT" else AUDIO_RATE)*2*seconds


def capture_directory(root=CAPTURES):
    root=Path(root); root.mkdir(parents=True,exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ-"),dir=root))


def pcm_to_wav(raw,out):
    with Path(raw).open("rb") as source, wave.open(str(out),"wb") as target:
        target.setnchannels(1); target.setsampwidth(2); target.setframerate(AUDIO_RATE)
        while True:
            block=source.read(65536)
            if not block: break
            target.writeframesraw(block[:len(block)//2*2])
    return Path(out)


def decode_command(raw,out,pipeline,started):
    if pipeline not in PIPELINES: raise ValueError("Unknown LRPT pipeline")
    return ["satdump","pipeline",pipeline,"baseband",str(raw),str(out),
            "--samplerate",str(IQ_RATE),"--baseband_format","cu8","--start_timestamp",str(int(started))]


def sky_cell(azimuth,elevation,rx,ry):
    """North-up polar sky plot, zenith at center, horizon at edge."""
    if not (math.isfinite(azimuth) and math.isfinite(elevation) and 0<=elevation<=90):
        return None
    angle=math.radians(azimuth)
    radius=1-elevation/90
    return round(rx*radius*math.sin(angle)), -round(ry*radius*math.cos(angle))


def pass_window(item,now,lead=30,tail=15):
    """A one-shot capture window for a predicted pass, bounded to MAX_SECONDS."""
    rise,peak,end,elevation=item
    start=(rise-dt.timedelta(seconds=lead)) if rise else now
    stop=end+dt.timedelta(seconds=tail)
    if end<=now or stop<=start or (stop-max(start,now)).total_seconds()>MAX_SECONDS:
        raise ValueError("Pass is expired or exceeds the capture duration limit")
    return start,stop


def scheduled_seconds(window,now):
    start,stop=window
    if now<start: return None
    return max(0,min(MAX_SECONDS,math.ceil((stop-now).total_seconds())))


def image_gallery(root=CAPTURES,limit=500):
    """List local received images only; do not follow links outside captures."""
    root=Path(root)
    if not root.is_dir(): return []
    images=[]
    for parent,dirs,files in os.walk(root,followlinks=False):
        dirs[:]=[name for name in dirs if not (Path(parent)/name).is_symlink()]
        for name in files:
            path=Path(parent)/name
            if path.suffix.lower() not in (".png",".jpg",".jpeg",".bmp",".webp") or path.is_symlink(): continue
            try:
                if path.is_file(): images.append((path.stat().st_mtime,path))
            except OSError: continue
    images.sort(key=lambda item:(item[0],str(item[1])),reverse=True)
    return [path for _,path in images[:limit]]


def latest_capture(root=CAPTURES):
    root=Path(root)
    if not root.is_dir(): return None
    for directory in sorted(root.iterdir(),reverse=True):
        if directory.is_symlink() or not directory.is_dir(): continue
        try:
            info=json.loads((directory/"capture.json").read_text())
            kind=info["kind"]
            if kind not in ("FM","LRPT"): continue
            path=directory/("signal.cu8" if kind=="LRPT" else "audio.wav")
            if path.is_symlink() or not path.is_file(): continue
            return dict(kind=kind,path=path,dir=directory,started=float(info["started_utc"]),hz=int(info["frequency_hz"]))
        except (OSError,ValueError,KeyError,TypeError): continue
    return None
