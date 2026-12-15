"""Local, receive-only civil VHF airport frequency directory."""
import csv
import io
import json
import math
import os
from pathlib import Path
import socket
import re
import shutil
import subprocess
import tempfile
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from release_info import VERSION, namespace

BASE = "https://davidmegginson.github.io/ourairports-data/"
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / namespace() / "airband.json"
LOW, HIGH = 118_000_000, 137_000_000
LIMIT = 48 * 1024 * 1024


def coordinates(lat, lon):
    lat, lon = float(lat), float(lon)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Latitude must be -90 to 90; longitude -180 to 180.")
    return lat, lon


def distance_km(lat, lon, other_lat, other_lon):
    a, b = math.radians(lat), math.radians(other_lat)
    dlat, dlon = b - a, math.radians(other_lon - lon)
    h = math.sin(dlat / 2)**2 + math.cos(a)*math.cos(b)*math.sin(dlon / 2)**2
    return 6371.0088 * 2 * math.asin(math.sqrt(max(0, min(1, h))))


def gps_fix(timeout=12):
    """Read a valid 2D/3D fix from a local GPSD daemon."""
    deadline = time.monotonic() + timeout
    try:
        with socket.create_connection(("127.0.0.1", 2947), timeout=min(3, timeout)) as sock:
            sock.sendall(b'?WATCH={"enable":true,"json":true};\n')
            pending = b""
            while time.monotonic() < deadline:
                sock.settimeout(max(0.01, deadline - time.monotonic()))
                chunk = sock.recv(8192)
                if not chunk:
                    break
                pending += chunk
                while b"\n" in pending:
                    line, pending = pending.split(b"\n", 1)
                    try:
                        report = json.loads(line)
                        if report.get("class") == "TPV" and report.get("mode", 0) >= 2:
                            return coordinates(report["lat"], report["lon"])
                    except (ValueError, TypeError, KeyError, AttributeError):
                        continue
                if len(pending) > 65536:
                    pending = b""
    except OSError as exc:
        raise RuntimeError("GPSD unavailable or no fix. Use W for Wi-Fi or L for manual location.") from exc
    raise RuntimeError("No valid GPS fix. Use W for Wi-Fi or L for manual location.")


WIFI_URL = "https://api.beacondb.net/v1/geolocate"


def wifi_access_points(output):
    """Pick up to 20 distinct, globally administered APs by signal percentage."""
    found = {}
    for line in output.splitlines():
        try:
            mac, strength = line.strip().rsplit(":", 1)
            mac = mac.upper()
            strength = int(strength)
            if not re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", mac):
                continue
            if int(mac[:2], 16) & 3 or mac == "00:00:00:00:00:00" or not 1 <= strength <= 100:
                continue
            found[mac] = max(found.get(mac, 0), strength)
        except ValueError:
            continue
    # nmcli supplies a percentage, not dBm; use it to rank APs, not as RSSI.
    return [{"macAddress": mac} for mac in sorted(found, key=lambda m: (-found[m], m))[:20]]


def wifi_fix():
    """Request an approximate location using local Wi-Fi scan results."""
    if not shutil.which("nmcli"):
        raise RuntimeError("Wi-Fi positioning needs NetworkManager (nmcli).")
    try:
        scan = subprocess.run(
            ["nmcli", "-t", "-e", "no", "-f", "BSSID,SIGNAL", "device", "wifi", "list", "--rescan", "yes"],
            capture_output=True, text=True, timeout=15, check=True,
            env=dict(os.environ, LC_ALL="C"),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Wi-Fi scan failed. Check that Wi-Fi is enabled.") from exc
    points = wifi_access_points(scan.stdout)
    if len(points) < 2:
        raise RuntimeError(f"Only {len(points)} usable Wi-Fi APs; need at least 2.")
    body = json.dumps({"wifiAccessPoints": points, "considerIp": False,
                       "fallbacks": {"ipf": False, "lacf": False}}).encode("utf-8")
    request = Request(WIFI_URL, data=body, headers={
        "Content-Type": "application/json", "User-Agent": "Royal-SDR/" + VERSION
    }, method="POST")
    count=len(points)
    try:
        with urlopen(request, timeout=12) as response:
            payload = response.read(65537)
    except HTTPError as exc:
        # Report status only, never request identifiers or response contents.
        if exc.code == 404:
            reason = f"No beaconDB match for {count} APs (HTTP 404)."
        elif exc.code == 429:
            reason = "beaconDB rate limit (HTTP 429). Retry later."
        elif exc.code == 400:
            reason = "beaconDB rejected request (HTTP 400)."
        elif 500 <= exc.code < 600:
            reason = f"beaconDB server error (HTTP {exc.code}). Retry later."
        else:
            reason = f"beaconDB HTTP {exc.code}."
        raise RuntimeError(reason) from exc
    except (TimeoutError, socket.timeout) as exc:
        raise RuntimeError("beaconDB request timed out. Check internet.") from exc
    except URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise RuntimeError("beaconDB request timed out. Check internet.") from exc
        raise RuntimeError("beaconDB connection failed. Check DNS, TLS or internet.") from exc
    except OSError as exc:
        raise RuntimeError("beaconDB connection failed. Check internet.") from exc
    if len(payload) > 65536:
        raise RuntimeError("beaconDB response exceeded size limit.")
    try:
        result = json.loads(payload)
        if not isinstance(result, dict):
            raise ValueError("Invalid response")
    except (ValueError, TypeError) as exc:
        raise RuntimeError("beaconDB returned invalid JSON.") from exc
    if result.get("fallback"):
        raise RuntimeError("beaconDB returned a fallback, not a Wi-Fi fix.")
    try:
        loc = coordinates(result["location"]["lat"], result["location"]["lng"])
        accuracy = float(result["accuracy"])
        if not math.isfinite(accuracy) or accuracy <= 0:
            raise ValueError("Invalid accuracy")
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        raise RuntimeError("beaconDB returned invalid or missing location data.") from exc
    if accuracy > 10000:
        raise RuntimeError(f"beaconDB fix too coarse ({accuracy/1000:.1f} km; max 10 km).")
    return loc, accuracy


def automatic_fix(allow_wifi=False, wifi_only=False, progress=None):
    """GPS first; only query Wi-Fi after explicit user opt-in."""
    if wifi_only and not allow_wifi:
        raise RuntimeError("Wi-Fi positioning not authorized.")
    if not wifi_only:
        try:
            return gps_fix(), "GPS"
        except RuntimeError:
            if not allow_wifi:
                raise
    if progress:
        progress("Scanning Wi-Fi / querying beaconDB...")
    loc, accuracy = wifi_fix()
    return loc, "Wi-Fi (~{:.0f} m)".format(accuracy)


def csv_rows(data):
    return csv.DictReader(io.StringIO(data))


def parse_airports(airport_csv):
    """Index all open airports, including those without listed voice channels."""
    airports = {}
    for row in csv_rows(airport_csv):
        try:
            if row["type"] == "closed":
                continue
            lat, lon = coordinates(row["latitude_deg"], row["longitude_deg"])
            ident = row["ident"].strip().upper()
            if not ident:
                continue
            icao = (row.get("icao_code") or row.get("gps_code") or ident).strip().upper()
            iata = (row.get("iata_code") or "").strip().upper()
            airports[ident] = dict(lat=lat, lon=lon, name=row["name"], code=icao,
                                   iata=iata, ident=ident, type=row.get('type',''),
                                   country=(row.get('iso_country') or '').strip().upper(),
                                   region=(row.get('iso_region') or '').strip().upper(),
                                   city=(row.get('municipality') or '').strip())
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
    return airports


def normalize_airport_code(code):
    code = code.strip().upper()
    if not re.fullmatch(r"[A-Z]{3,4}", code):
        raise ValueError("Enter a 3-letter IATA or 4-letter ICAO code (e.g. YYZ or CYYZ).")
    return code


def airport_by_code(airports, code):
    code = normalize_airport_code(code)
    if len(code) == 3:
        matches = [a for a in airports.values() if a.get("iata") == code]
    else:
        matches = [a for a in airports.values() if code in (a["code"], a["ident"])]
    if not matches:
        raise ValueError("Airport code " + code + " not found. Check the code or update the database.")
    if len(matches) > 1:
        options = ", ".join(sorted({a["code"] for a in matches})[:8])
        raise ValueError("Ambiguous airport code " + code + "; try ICAO: " + options)
    return matches[0]


def parse_directory(airport_csv, frequency_csv, airports=None):
    if airports is None:
        airports = parse_airports(airport_csv)
    channels = []
    seen = set()
    for row in csv_rows(frequency_csv):
        try:
            airport = airports[row["airport_ident"]]
            hz = round(float(row["frequency_mhz"]) * 1e6)
            if not LOW <= hz < HIGH:
                continue
            kind = row.get("type") or "OTHER"
            description = row.get("description") or kind
            key = (row["airport_ident"], hz, kind, description)
            if key in seen:
                continue
            seen.add(key)
            channels.append(dict(lat=airport["lat"], lon=airport["lon"], name=airport["name"], code=airport["code"],
                                 hz=hz, kind=kind, description=description))
        except (ValueError, TypeError, KeyError, OverflowError):
            continue
    if not channels:
        raise ValueError("Airport database contained no usable VHF voice frequencies.")
    return channels


def download_csv(name):
    with urlopen(BASE + name, timeout=20) as response:
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("Airport database exceeds download size limit.")
    return data.decode("utf-8-sig")


def geographic_labels(country_csv, region_csv):
    def names(data):
        return {r["code"]: r["name"] for r in csv_rows(data) if r.get("code") and r.get("name")}
    return {"countries": names(country_csv), "regions": names(region_csv)}


def geography_options(airports, labels, path=()):
    """Return (key, label) choices for country, region, municipality, airport."""
    if len(path)>3:
        raise ValueError("Invalid geography level")
    fields=("country","region","city")
    candidates=[a for a in airports.values() if all(a.get(field,"")==value for field,value in zip(fields,path))]
    if len(path)==3:
        order={"large_airport":0,"medium_airport":1,"small_airport":2}
        candidates.sort(key=lambda a:(order.get(a.get("type"),3),a["name"].casefold(),a["ident"]))
        return [(a["ident"], f'{a["code"]}'+(f' / {a["iata"]}' if a.get("iata") else '')+' - '+a["name"]) for a in candidates]
    field=fields[len(path)]
    counts={}
    for a in candidates:
        key=a.get(field,"")
        counts[key]=counts.get(key,0)+1
    lookup=labels.get(("countries","regions","cities")[len(path)],{})
    result=[]
    for key,count in counts.items():
        name=lookup.get(key,key) or "Not listed"
        code=f" [{key}]" if key and key!=name else ""
        result.append((key,f"{name}{code} ({count})"))
    return sorted(result,key=lambda x:(not bool(x[0]),x[1].casefold()))


def filter_options(options, query):
    return [(key,label) for key,label in options if query.strip().casefold() in (label+" "+key).casefold()]


def demo_airports():
    # Real-world-style codes for exercising navigation; coordinates and RF data simulated.
    airports={
        "CYYZ":dict(ident="CYYZ",code="CYYZ",iata="YYZ",name="Demo Pearson",type="large_airport",country="CA",region="CA-ON",city="Toronto",lat=43.68,lon=-79.63),
        "CYTZ":dict(ident="CYTZ",code="CYTZ",iata="YTZ",name="Demo Island",type="medium_airport",country="CA",region="CA-ON",city="Toronto",lat=43.63,lon=-79.40),
        "CYVR":dict(ident="CYVR",code="CYVR",iata="YVR",name="Demo Vancouver",type="large_airport",country="CA",region="CA-BC",city="Vancouver",lat=49.19,lon=-123.18),
        "KJFK":dict(ident="KJFK",code="KJFK",iata="JFK",name="Demo JFK",type="large_airport",country="US",region="US-NY",city="New York",lat=40.64,lon=-73.78),
    }
    return airports,{"countries":{"CA":"Canada","US":"United States"},"regions":{"CA-ON":"Ontario","CA-BC":"British Columbia","US-NY":"New York"}}


def load_directory(refresh=False, path=CACHE, include_airports=False, include_geography=False):
    """Cache the complete worldwide directory; never send coordinates upstream."""
    include_airports = include_airports or include_geography
    saved = {}
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        saved = {}
    if not refresh:
        try:
            if saved["version"] in (1, 2, 3) and saved["channels"]:
                if not include_airports:
                    return saved["channels"], saved["updated"]
                if saved["version"] in (2,3) and isinstance(saved.get("airports"),dict) and saved["airports"]:
                    if not include_geography:
                        return saved["channels"], saved["updated"], saved["airports"]
                    if saved["version"]==3 and saved.get("geography"):
                        return saved["channels"], saved["updated"], saved["airports"], saved["geography"]
        except (OSError, ValueError, KeyError, TypeError):
            saved = {}
    # Upgrade old caches only when geographic browsing is requested; preserve
    # the existing cache if downloads fail. Reuse v3 airport rows for label-only upgrade.
    if not refresh and isinstance(saved,dict) and saved.get("version")==3 and saved.get("airports") and saved.get("channels"):
        airports,channels,updated=saved["airports"],saved["channels"],saved["updated"]
    else:
        airport_csv = download_csv("airports.csv")
        airports = parse_airports(airport_csv)
        channels = parse_directory(airport_csv, download_csv("airport-frequencies.csv"), airports=airports)
        updated = time.time()
    geography = geographic_labels(download_csv("countries.csv"), download_csv("regions.csv")) if include_geography else (saved.get("geography",{}) if isinstance(saved,dict) else {})
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
            temp_name = out.name
            json.dump(dict(version=3, updated=updated, channels=channels, airports=airports, geography=geography), out, ensure_ascii=False)
        os.replace(temp_name, path)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)
    if include_geography:
        return channels, updated, airports, geography
    return (channels, updated, airports) if include_airports else (channels, updated)


def nearby(channels, lat, lon, radius):
    lat, lon = coordinates(lat, lon)
    if not 1 <= radius <= 500:
        raise ValueError("Search radius must be 1 to 500 km.")
    found = []
    for channel in channels:
        distance = distance_km(lat, lon, channel["lat"], channel["lon"])
        if distance <= radius:
            found.append(dict(channel, distance=distance))
    return sorted(found, key=lambda c: (c["distance"], c["code"], c["kind"], c["hz"]))


def demo_channels(lat, lon, radius):
    """Fictional airport labels and frequencies, independent of network or GPS."""
    return [dict(code="DEMO1", name="Simulated airport", kind=kind, description="DEMO " + kind,
                 hz=hz, distance=8.0) for kind, hz in
            (("ATIS", 118_025_000), ("GND", 121_625_000), ("TWR", 119_025_000),
             ("ARR", 124_025_000), ("DEP", 125_025_000))] if radius >= 8 else []
