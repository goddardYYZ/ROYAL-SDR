"""Offline-first aircraft identification and opt-in HexDB enrichment."""
import csv
import gzip
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import time
from collections import OrderedDict
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from release_info import VERSION, namespace

ROOT=Path(os.environ.get("XDG_CACHE_HOME",Path.home()/".cache"))/namespace()/"aircraft"
DB=ROOT/"aircraft.sqlite3"
AIRCRAFT_URL="https://raw.githubusercontent.com/wiedehopf/tar1090-db/csv/aircraft.csv.gz"
AIRLINE_URL="https://raw.githubusercontent.com/jpatokal/openflights/master/data/airlines.dat"
API="https://hexdb.io/api/v2"
TTL=86400
MAX_CACHE=4096
# Small offline fallback, ICAO designator -> (airline, IATA designator).
AIRLINES={"ACA":("Air Canada","AC"),"WJA":("WestJet","WS"),"POE":("Porter","PD"),
          "JZA":("Jazz Aviation",""),"UAL":("United","UA"),"AAL":("American","AA"),
          "DAL":("Delta","DL"),"JBU":("JetBlue","B6"),"BAW":("British Airways","BA"),
          "AFR":("Air France","AF"),"DLH":("Lufthansa","LH"),"KLM":("KLM","KL"),
          "FDX":("FedEx","FX"),"UPS":("UPS Airlines","5X"),"SWA":("Southwest","WN"),
          "FFT":("Frontier","F9"),"TSC":("Air Transat","TS"),"FLE":("Flair","F8"),
          "ROU":("Air Canada Rouge",""),"SIA":("Singapore Airlines","SQ")}


def clean(value,limit=120):
    if not isinstance(value,str): return ""
    return "".join(c if 32<=ord(c)<127 else " " for c in value).strip()[:limit]


def hex_id(value):
    value=clean(value).upper()
    return value if re.fullmatch(r"[0-9A-F]{6}",value) else ""


def flight_id(value):
    value=clean(value).upper()
    return value if re.fullmatch(r"[A-Z0-9]{2,8}",value) else ""


def download(url,limit,fetch=urlopen):
    req=Request(url,headers={"User-Agent":"Royal-SDR/"+VERSION})
    with fetch(req,timeout=60) as response:
        data=response.read(limit+1)
    if len(data)>limit: raise ValueError("Aircraft data download exceeds limit")
    return data


def build_database(path=DB,fetch=urlopen):
    """Atomic local index of published bulk datasets, no observed aircraft sent."""
    import io
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    raw=download(AIRCRAFT_URL,32*1024*1024,fetch)
    fd,name=tempfile.mkstemp(dir=path.parent,suffix=".sqlite3")
    os.close(fd); temp=Path(name)
    try:
        with sqlite3.connect(str(temp)) as conn:
            conn.execute("CREATE TABLE aircraft (hex TEXT PRIMARY KEY, registration TEXT, type_code TEXT, model TEXT, year TEXT, owner TEXT)")
            conn.execute("CREATE TABLE airlines (icao TEXT PRIMARY KEY, name TEXT, iata TEXT)")
            count=0
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
                # Bound expanded data and row count.
                for row in csv.reader(io.TextIOWrapper(gz,encoding="utf-8",errors="replace"),
                                      delimiter=";",escapechar="\\",quoting=csv.QUOTE_NONE):
                    if len(row)<7 or not hex_id(row[0]): continue
                    count+=1
                    if count>2000000: raise ValueError("Aircraft database exceeds row limit")
                    conn.execute("INSERT OR REPLACE INTO aircraft VALUES (?,?,?,?,?,?)",
                                 (hex_id(row[0]),clean(row[1]),clean(row[2],8),clean(row[4]),clean(row[5],10),clean(row[6])))
            if not count: raise ValueError("No aircraft records in download")
            try:
                data=download(AIRLINE_URL,4*1024*1024,fetch).decode("utf-8",errors="replace")
                for row in csv.reader(io.StringIO(data)):
                    if len(row)<8 or row[7]!="Y" or not re.fullmatch(r"[A-Z]{3}",row[4]): continue
                    name=clean(row[1]); iata=clean(row[3],2) if re.fullmatch(r"[A-Z0-9]{2}",row[3]) else ""
                    if name: conn.execute("INSERT OR IGNORE INTO airlines VALUES (?,?,?)",(row[4],name,iata))
            except (OSError,ValueError): pass
        temp.replace(path)
        return count
    finally:
        if temp.exists(): temp.unlink()


class LocalDatabase:
    def __init__(self,path=DB):
        self.path=Path(path); self.conn=None; self.stamp=None; self.cache=OrderedDict()

    def close(self):
        if self.conn: self.conn.close()
        self.conn=None; self.stamp=None; self.cache.clear()

    def lookup(self,ident):
        ident=hex_id(ident)
        if not ident: return {}
        try:
            stamp=self.path.stat().st_mtime_ns
            if stamp!=self.stamp:
                self.close()
                self.conn=sqlite3.connect(self.path.resolve().as_uri()+"?mode=ro",uri=True)
                self.stamp=stamp
            if ident in self.cache:
                self.cache.move_to_end(ident); return self.cache[ident]
            row=self.conn.execute("SELECT registration,type_code,model,year,owner FROM aircraft WHERE hex=?",(ident,)).fetchone()
            result=dict(zip(("registration","type_code","model","year","owner"),row)) if row else {}
            self.cache[ident]=result
            if len(self.cache)>MAX_CACHE: self.cache.popitem(last=False)
            return result
        except (OSError,sqlite3.Error): return {}

    def airline(self,callsign):
        code=flight_id(callsign)[:3]
        if code in AIRLINES: return AIRLINES[code]
        try:
            if self.conn:
                row=self.conn.execute("SELECT name,iata FROM airlines WHERE icao=?",(code,)).fetchone()
                if row: return tuple(row)
        except sqlite3.Error: pass
        return ("","")


def api_lookup(kind,ident,fetch=urlopen,key=None):
    ident=hex_id(ident) if kind=="aircraft" else flight_id(ident) if kind=="routes" else ""
    if not ident: return {}
    headers={"User-Agent":"Royal-SDR/"+VERSION,"Accept":"application/json"}
    if key: headers["X-API-Key"]=key
    req=Request(API+"/"+kind+"/"+ident,headers=headers)
    try:
        with fetch(req,timeout=10) as response: raw=response.read(131073)
    except HTTPError as exc:
        if exc.code==404: return {}
        raise
    if len(raw)>131072: raise ValueError("Oversize HexDB response")
    obj=json.loads(raw)
    if not isinstance(obj,dict): raise ValueError("Invalid HexDB response")
    if kind=="aircraft":
        if hex_id(obj.get("hex"))!=ident: raise ValueError("Mismatched aircraft identity")
        keys={"registration":"registration","icao_type_code":"type_code","type":"model",
              "manufacturer":"manufacturer","registered_owner":"owner","operator_flag_code":"operator_code"}
        out={dest:clean(obj.get(src)) for src,dest in keys.items()}
        image=obj.get("images")
        if isinstance(image,dict):
            # Link out only; do not download/cache photo bytes.
            from urllib.parse import urlsplit
            link=image.get("link") or image.get("full")
            if isinstance(link,str) and len(link)<=2048 and urlsplit(link).scheme=="https":
                out["photo"]=link; out["photographer"]=clean(image.get("photographer"))
        return out
    if flight_id(obj.get("callsign"))!=ident: raise ValueError("Mismatched route identity")
    def airport(item):
        if not isinstance(item,dict): return ("","")
        code=clean(item.get("iata"),3) or clean(item.get("icao"),4)
        return code,clean(item.get("name"))
    a,an=airport(obj.get("origin")); b,bn=airport(obj.get("destination"))
    return dict(route=a+"-"+b if a and b else "",origin=an,destination=bn,updated=clean(obj.get("updated_at")))


class Enrichment:
    """Main-thread cache and bounded, single-worker requests managed by UI."""
    def __init__(self,local=None):
        self.local=local or LocalDatabase()
        self.cache=OrderedDict()
        self.next_request=0.
        self.pending=None
        self.status="Online lookups off"

    def get(self,kind,ident,now=None):
        now=time.monotonic() if now is None else now
        key=(kind,ident)
        entry=self.cache.get(key)
        if entry is None: return None
        expires,value=entry
        if expires<=now:
            del self.cache[key]; return None
        self.cache.move_to_end(key)
        return value

    def store(self,kind,ident,data,now=None,ttl=TTL):
        now=time.monotonic() if now is None else now
        key=(kind,ident)
        self.cache[key]=(now+ttl,data)
        self.cache.move_to_end(key)
        while len(self.cache)>MAX_CACHE: self.cache.popitem(last=False)

    def details(self,a):
        ident=hex_id(a.get("hex")); call=flight_id(a.get("flight"))
        local=self.local.lookup(ident)
        result={k:v for k,v in local.items() if v}
        if result: result["source"]="Mictronics / tar1090-db"
        # readsb can include locally populated database fields.
        for k,dest in (("r","registration"),("t","type_code"),("desc","model"),("ownOp","owner")):
            if clean(a.get(k)) and not result.get(dest):
                result[dest]=clean(a[k]); result.setdefault("source","Decoder metadata")
        online=self.get("aircraft",ident) or {}
        if online:
            result.update({k:v for k,v in online.items() if v}); result["source"]="HexDB + local metadata"
        name,iata=self.local.airline(call)
        result["airline"]=name
        result["callsign"]=call
        # A numeric ICAO callsign may map to an IATA designator, not verified ticket number.
        result["flight_number"]=(iata+call[3:]+"~" if iata and re.fullmatch(r"[A-Z]{3}[0-9]{1,5}",call) else call)
        route=self.get("routes",call) or {}
        result.update({k:v for k,v in route.items() if v})
        return result

    def candidate(self,rows,now=None):
        now=time.monotonic() if now is None else now
        if self.pending or now<self.next_request: return None
        for a in rows:
            ident=hex_id(a.get("hex")); call=flight_id(a.get("flight"))
            if call and self.get("routes",call,now) is None: return ("routes",call)
            if ident and self.get("aircraft",ident,now) is None and not self.local.lookup(ident): return ("aircraft",ident)
        return None


if __name__=="__main__":
    import sys
    if sys.argv[1:]==["--download"]:
        try: print("Installed {} aircraft records".format(build_database()))
        except (OSError,ValueError,sqlite3.Error) as exc:
            print("Aircraft database download failed: "+str(exc),file=sys.stderr); sys.exit(1)
