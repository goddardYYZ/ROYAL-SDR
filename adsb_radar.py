"""Local ADS-B radar geometry; no network or receiver dependencies."""
import math
from collections import OrderedDict, deque
from aircraft_history import utc_date

RANGES = (10, 25, 50, 100, 200)
EARTH_KM = 6371.0088


def position(lat, lon):
    if isinstance(lat, bool) or isinstance(lon, bool):
        raise ValueError("Invalid position")
    lat, lon = float(lat), float(lon)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Invalid position")
    return lat, lon


def relative(center, target):
    """Great-circle distance (km) and initial bearing (degrees true)."""
    a, b = (math.radians(v) for v in position(*center))
    c, d = (math.radians(v) for v in position(*target))
    delta = d-b
    h = math.sin((c-a)/2)**2 + math.cos(a)*math.cos(c)*math.sin(delta/2)**2
    dist = 2*EARTH_KM*math.asin(math.sqrt(max(0,min(1,h))))
    bearing = math.degrees(math.atan2(math.sin(delta)*math.cos(c),
        math.cos(a)*math.sin(c)-math.sin(a)*math.cos(c)*math.cos(delta)))%360
    return dist, bearing


def number(value, default=None):
    try:
        v=float(value)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError, OverflowError):
        return default


def visible(aircraft, center, radius):
    """Only recent reported positions inside the selected circular range."""
    rows=[]
    for a in aircraft:
        if not isinstance(a,dict) or not a.get("hex"):
            continue
        age=number(a.get("seen_pos",a.get("seen")))
        if age is None or not 0<=age<60:
            continue
        try:
            distance,bearing=relative(center,(a.get("lat"),a.get("lon")))
        except (ValueError, TypeError, OverflowError):
            continue
        if distance<=radius:
            rows.append(dict(a,distance=distance,bearing=bearing,position_age=age))
    return sorted(rows,key=lambda a:(a["distance"],str(a["hex"])))


def recent_aircraft(aircraft):
    """All currently tracked aircraft, newest message first (not position age)."""
    by_id={}
    for a in aircraft:
        if not isinstance(a,dict) or not isinstance(a.get("hex"),str) or not a["hex"]:
            continue
        raw=a.get("seen")
        age=number(raw) if not isinstance(raw,bool) else None
        if age is not None and not 0<=age<60:
            continue
        row=dict(a,signal_age=age)
        key=(age if age is not None else math.inf,a["hex"])
        old=by_id.get(a["hex"])
        if old is None or key[0]<(old["signal_age"] if old["signal_age"] is not None else math.inf):
            by_id[a["hex"]]=row
    return sorted(by_id.values(),key=lambda a:(a["signal_age"] if a["signal_age"] is not None else math.inf,a["hex"]))


FRESH_SIGNAL_SECONDS = 10


def airport_distance(a,center):
    """Horizontal great-circle distance from a recent reported position, in km."""
    if center is None: return None
    age=number(a.get('seen_pos',a.get('seen',a.get('signal_age'))))
    if age is None or not 0<=age<60: return None
    try:
        return relative(center,(a.get('lat'),a.get('lon')))[0]
    except (ValueError,TypeError,OverflowError):
        return None


def priority_aircraft(rows, center=None):
    """Fresh signals by distance (or altitude); older signals by message age.

    Unknown/stale positions or altitudes sort last within the fresh group.
    ICAO identity, not sub-second signal age, breaks fresh-group ties.
    """
    def metric(a):
        if center is not None:
            distance=airport_distance(a,center)
            return distance if distance is not None else math.inf
        for field in ("alt_baro","altitude"):
            raw=a.get(field)
            if isinstance(raw,str) and raw.strip().lower()=="ground":
                return -math.inf
            value=number(raw) if not isinstance(raw,bool) else None
            if value is not None:
                return value
        return math.inf

    def key(a):
        age=number(a.get("signal_age",a.get("seen")))
        ident=str(a.get("hex",""))
        if age is not None and 0<=age<FRESH_SIGNAL_SECONDS:
            return (0,metric(a),ident)
        return (1,age if age is not None and age>=0 else math.inf,ident)
    return sorted(rows,key=key)


def sidebar_window(total,index,capacity):
    """Show the first entries in priority order; scroll to expose selection."""
    capacity=max(1,capacity)
    start=min(max(0,index-capacity+1),max(0,total-capacity))
    return start,min(total,start+capacity)


def table_columns(width,show_distance=False):
    """Fit all identity and telemetry fields, using two lines on narrow screens."""
    telemetry=(("ALT(ft)",7),("SPD(kt)",7),("TRACK",5),("LAT",8),("LON",9),("AGE",6),("LAST SEEN",11))
    identity=(("ICAO",7),("CALLSIGN",8),("AIRLINE",24),("TYPE",5),("ROUTE",9))
    if show_distance:
        telemetry=(("DIST(km)",8),)+telemetry
    extra=9 if show_distance else 0
    if width>=112+extra:
        airline_width=min(40,width-97-extra)
        identity=(("ICAO",7),("CALLSIGN",8),("AIRLINE",airline_width),("TYPE",5),("ROUTE",9))
        return (identity+telemetry,)
    return (identity,telemetry)


def table_values(a,details,center=None):
    def field(*keys):
        for k in keys:
            if a.get(k) is not None:
                return str(a[k])
        return "-"
    def coord(k):
        value=number(a.get(k))
        return f"{value:.3f}" if value is not None else "-"
    age=number(a.get("signal_age",a.get("seen")))
    values={"ICAO":field("hex"),"CALLSIGN":callsign(a),
            "AIRLINE":details.get("airline") or "-",
            "TYPE":details.get("type_code") or "-","ROUTE":details.get("route") or "-",
            "ALT(ft)":field("alt_baro","altitude"),"SPD(kt)":field("gs","speed"),
            "TRACK":field("track"),"LAT":coord("lat"),"LON":coord("lon"),
            "AGE":f"{age:.1f}s" if age is not None else "?",
            "LAST SEEN":utc_date(a.get("last_seen_at"))}
    if center is not None:
        distance=airport_distance(a,center)
        values["DIST(km)"]=f"{distance:.1f}" if distance is not None else "-"
    return values


def table_line(columns,values=None):
    """Bound each field independently so long values cannot hide other columns."""
    numeric={"DIST(km)","ALT(ft)","SPD(kt)","TRACK","LAT","LON","AGE","LAST SEEN"}
    parts=[]
    for label,width in columns:
        value=label if values is None else str(values.get(label,"-"))
        value="".join(c if 32<=ord(c)<127 else " " for c in value)
        value=value[:width]
        parts.append(value.rjust(width) if label in numeric else value.ljust(width))
    return " ".join(parts)


def map_bounds(width,aircraft_list,legend):
    """Reserve independent sidebars at all supported widths (78+ columns)."""
    return (min(42,26+max(0,width-90)//2) if aircraft_list else 3,width-27 if legend else width-4)


def plot_cell(distance,bearing,radius,rx,ry):
    angle=math.radians(bearing)
    return round(rx*distance/radius*math.sin(angle)), -round(ry*distance/radius*math.cos(angle))


def heading_symbol(track):
    value=number(track)
    if value is None:
        return "o"
    return "↑↗→↘↓↙←↖"[int((value%360+22.5)//45)%8]


def selected_index(rows, ident):
    return next((i for i,a in enumerate(rows) if a["hex"]==ident),0)


def ring_cells(rx,ry):
    """Grid cells for outer and half-range rings, aspect corrected by rx/ry."""
    cells={}
    for fraction in (0.5,1.0):
        for deg in range(360):
            x,y=plot_cell(fraction,deg,1,rx,ry)
            cells[x,y]="·" if fraction==1 else "."
    return cells


# Barometric altitude (feet), not height above the selected airport.
ALTITUDE_LEGEND = (
    ("alt_ground", "Ground"),
    ("alt_low", "<10,000 ft"),
    ("alt_mid", "10,000-19,999 ft"),
    ("alt_high", "20,000-29,999 ft"),
    ("alt_cruise", "30,000+ ft"),
    ("alt_unknown", "Unknown"),
)


def altitude_color(aircraft):
    for key in ("alt_baro", "altitude"):
        raw=aircraft.get(key)
        if isinstance(raw,str) and raw.strip().lower()=="ground":
            return "alt_ground"
        value=number(raw)
        if value is None or isinstance(raw,bool):
            continue
        if value<10000: return "alt_low"
        if value<20000: return "alt_mid"
        if value<30000: return "alt_high"
        return "alt_cruise"
    return "alt_unknown"


def callsign(aircraft):
    for key in ("flight","hex"):
        raw=aircraft.get(key)
        if raw is not None:
            label="".join(c for c in str(raw).strip() if c.isascii() and c.isalnum())
            if label: return label[:8].upper()
    return "?"


def label_positions(points, reserved, bounds):
    """Place labels one row above symbols, prioritizing input order.

    Bounds are inclusive (left, top, right, bottom). Never cover another
    aircraft symbol, compass mark, or previously placed label.
    """
    left,top,right,bottom=bounds
    occupied=set(reserved)
    placed=[]
    for x,y,label,color in points:
        row=y-1
        if not top<=row<=bottom or len(label)>right-left+1: continue
        start=max(left,min(right-len(label)+1,x-len(label)//2))
        cells={(col,row) for col in range(start,start+len(label))}
        if cells & occupied: continue
        occupied.update(cells)
        placed.append((start,row,label,color))
    return placed


# In-memory, observed position history. Nothing is persisted or predicted.
TRAIL_SECONDS = 600
TRAIL_INTERVAL = 3
TRAIL_MAX_POINTS = 201
TRAIL_MAX_AIRCRAFT = 256
TRAIL_MAX_GAP = 60


class TrailHistory:
    def __init__(self, seconds=TRAIL_SECONDS, interval=TRAIL_INTERVAL,
                 max_points=TRAIL_MAX_POINTS, max_aircraft=TRAIL_MAX_AIRCRAFT):
        self.seconds=seconds
        self.interval=interval
        self.max_points=max_points
        self.max_aircraft=max_aircraft
        self.tracks=OrderedDict()

    def clear(self):
        self.tracks.clear()

    def prune(self, now):
        cutoff=now-self.seconds
        for ident,points in list(self.tracks.items()):
            while points and points[0][0]<cutoff:
                points.popleft()
            if not points:
                del self.tracks[ident]

    def update(self, aircraft, now, snapshot_age=0):
        """Add sampled reported coordinates using a monotonic observation clock."""
        self.prune(now)
        if not 0<=snapshot_age<60:
            return
        for a in aircraft:
            if not isinstance(a,dict) or not a.get("hex"):
                continue
            ident=str(a["hex"]).lower()
            age=number(a.get("seen_pos",a.get("seen")))
            if age is None or age<0 or age+snapshot_age>=60:
                continue
            try:
                lat,lon=position(a.get("lat"),a.get("lon"))
            except (ValueError,TypeError,OverflowError):
                continue
            stamp=now-snapshot_age-age
            points=self.tracks.get(ident)
            if points:
                last=points[-1]
                if stamp-last[0]<self.interval or (lat,lon)==last[1:3]:
                    continue
            else:
                if len(self.tracks)>=self.max_aircraft:
                    self.tracks.popitem(last=False)
                points=deque(maxlen=self.max_points)
                self.tracks[ident]=points
            points.append((stamp,lat,lon,altitude_color(a)))
            self.tracks.move_to_end(ident)

    def points(self, ident):
        return tuple(self.tracks.get(str(ident).lower(),()))


def line_cells(start,end):
    """Rasterize a short segment on the terminal grid."""
    x,y=start
    dx,dy=end[0]-x,end[1]-y
    steps=max(abs(dx),abs(dy))
    if not steps:
        return [start]
    return [(round(x+dx*i/steps),round(y+dy*i/steps)) for i in range(steps+1)]


def trail_cells(points, center, radius, rx, ry):
    """Reproject geographic observations; do not bridge missing or implausible fixes.

    Points outside the circle break a segment rather than drawing through
    the visible area. Connecting lines are illustrative, not exact routes.
    """
    result={}
    previous=None
    for stamp,lat,lon,color in points:
        dist,bearing=relative(center,(lat,lon))
        if dist>radius:
            previous=None
            continue
        cell=plot_cell(dist,bearing,radius,rx,ry)
        if previous is not None:
            old_stamp,old_lat,old_lon,old_cell=previous
            gap=stamp-old_stamp
            travel,_=relative((old_lat,old_lon),(lat,lon))
            # Reject jumps above 1 km/s, and never join long reception gaps.
            if 0<gap<=TRAIL_MAX_GAP and travel<=gap:
                for x,y in line_cells(old_cell,cell):
                    if (x/rx)**2+(y/ry)**2<=1.000001:
                        result[x,y]=color
        result[cell]=color
        previous=(stamp,lat,lon,cell)
    return result


def destination(center, bearing, distance):
    """Great-circle destination, used only for synthetic demo motion."""
    lat,lon=map(math.radians,position(*center))
    angle=distance/EARTH_KM
    direction=math.radians(bearing)
    new_lat=math.asin(max(-1,min(1,math.sin(lat)*math.cos(angle)+
        math.cos(lat)*math.sin(angle)*math.cos(direction))))
    new_lon=lon+math.atan2(math.sin(direction)*math.sin(angle)*math.cos(lat),
        math.cos(angle)-math.sin(lat)*math.sin(new_lat))
    return math.degrees(new_lat),(math.degrees(new_lon)+180)%360-180
