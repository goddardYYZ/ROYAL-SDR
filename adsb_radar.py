"""Local ADS-B radar geometry; no network or receiver dependencies."""
import math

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
