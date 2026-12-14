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

BASE = "https://davidmegginson.github.io/ourairports-data/"
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "royal-sdr-testing" / "airband.json"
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
        raise RuntimeError("Not enough usable Wi-Fi access points.")
    body = json.dumps({"wifiAccessPoints": points, "considerIp": False,
                       "fallbacks": {"ipf": False, "lacf": False}}).encode("utf-8")
    request = Request(WIFI_URL, data=body, headers={
        "Content-Type": "application/json", "User-Agent": "Royal-SDR/1.1-dev"
    }, method="POST")
    try:
        with urlopen(request, timeout=12) as response:
            payload = response.read(65537)
        if len(payload) > 65536:
            raise ValueError("Oversize response")
        result = json.loads(payload)
        if result.get("fallback"):
            raise ValueError("Non-Wi-Fi fallback")
        loc = coordinates(result["location"]["lat"], result["location"]["lng"])
        accuracy = float(result["accuracy"])
        if not math.isfinite(accuracy) or not 0 < accuracy <= 10000:
            raise ValueError("Unusable accuracy")
        return loc, accuracy
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        raise RuntimeError("No usable Wi-Fi fix from beaconDB. Check internet or use L.") from exc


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
                                   iata=iata, ident=ident)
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


def load_directory(refresh=False, path=CACHE, include_airports=False):
    """Cache the complete worldwide directory; never send coordinates upstream."""
    if not refresh:
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            if saved["version"] in (1, 2) and saved["channels"]:
                if not include_airports:
                    return saved["channels"], saved["updated"]
                if saved["version"] == 2 and isinstance(saved.get("airports"), dict) and saved["airports"]:
                    return saved["channels"], saved["updated"], saved["airports"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    airport_csv = download_csv("airports.csv")
    airports = parse_airports(airport_csv)
    channels = parse_directory(airport_csv, download_csv("airport-frequencies.csv"), airports=airports)
    updated = time.time()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
            temp_name = out.name
            json.dump(dict(version=2, updated=updated, channels=channels, airports=airports), out, ensure_ascii=False)
        os.replace(temp_name, path)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)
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
