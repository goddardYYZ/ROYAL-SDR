"""On-demand aircraft thumbnail lookup and native Kitty/Sixel rendering.

No photo files are saved. Only the selected aircraft is queried.
"""
import base64
import io
import json
import math
import os
import re
import struct
import sys
import warnings
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen, build_opener, HTTPRedirectHandler

import aircraft_info
from release_info import VERSION

PLANES="https://api.planespotters.net/pub/photos/hex/"
MAX_IMAGE=4*1024*1024
MAX_PIXELS=12000000
IMAGE_ID=0x524F594C


def available():
    try:
        from PIL import Image
        return True
    except ImportError:
        return False


def safe_url(url,domains):
    if not isinstance(url,str) or len(url)>2048 or any(ord(c)<33 or ord(c)>126 for c in url):
        return False
    try:
        u=urlsplit(url)
        return (u.scheme=="https" and u.port in (None,443) and not u.username and not u.password
                and any(u.hostname==d or (u.hostname or "").endswith("."+d) for d in domains))
    except ValueError:
        return False


class SafeRedirect(HTTPRedirectHandler):
    def __init__(self,domains):
        self.domains=domains

    def redirect_request(self,req,fp,code,msg,headers,newurl):
        # No cross-host redirects when using API credentials.
        if not safe_url(newurl,self.domains) or (req.has_header("X-api-key") and urlsplit(req.full_url).hostname!=urlsplit(newurl).hostname):
            raise ValueError("Unexpected photo redirect")
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def read(url,domains,limit,fetch=None,key=None):
    if not safe_url(url,domains): raise ValueError("Unexpected photo URL")
    headers={"User-Agent":"Royal-SDR/"+VERSION}
    if key: headers["X-API-Key"]=key
    req=Request(url,headers=headers)
    opener=fetch or build_opener(SafeRedirect(domains)).open
    with opener(req,timeout=10) as response:
        data=response.read(limit+1)
    if len(data)>limit: raise ValueError("Photo response exceeds size limit")
    return data


def decoded_image(data):
    from PIL import Image
    with warnings.catch_warnings():
        warnings.simplefilter("error",Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(data)) as img:
            if img.format not in ("JPEG","PNG","WEBP") or img.width*img.height>MAX_PIXELS:
                raise ValueError("Unsupported or oversized photo")
            img.load()
            result=img.convert("RGB")
            result.thumbnail((1200,800))
            return result


def planespotters(ident,fetch=None):
    ident=aircraft_info.hex_id(ident)
    if not ident: return None
    raw=read(PLANES+ident,("planespotters.net",),262144,fetch)
    obj=json.loads(raw)
    if not isinstance(obj,dict) or not isinstance(obj.get("photos"),list): raise ValueError("Invalid Planespotters response")
    for item in obj["photos"][:10]:
        if not isinstance(item,dict): continue
        thumbs=[item.get('thumbnail_large'),item.get('thumbnail')]
        url=next((t.get('src') for t in thumbs if isinstance(t,dict) and safe_url(t.get('src'),('plnspttrs.net','planespotters.net'))),None)
        link=item.get('link')
        credit=aircraft_info.clean(item.get("photographer"))
        if not credit or not safe_url(link,("planespotters.net",)) or not safe_url(url,("plnspttrs.net","planespotters.net")):
            continue
        data=read(url,("plnspttrs.net","planespotters.net"),MAX_IMAGE,fetch)
        return dict(image=decoded_image(data),source="Planespotters.net",credit=credit,link=link)
    return None


def hexdb(ident,fetch=None,key=None):
    ident=aircraft_info.hex_id(ident)
    if not ident: return None
    raw=read(aircraft_info.API+"/aircraft/"+ident,("hexdb.io",),131072,fetch,key)
    obj=json.loads(raw)
    if not isinstance(obj,dict) or aircraft_info.hex_id(obj.get("hex"))!=ident:
        raise ValueError("Mismatched HexDB aircraft")
    images=obj.get("images")
    if not isinstance(images,dict): return None
    url=images.get("thumbnail")
    if not safe_url(url,("hexdb.io",)): return None
    # Never forward an API key to a photo URL or external photographer site.
    data=read(url,("hexdb.io",),MAX_IMAGE,fetch)
    link=images.get("link")
    if not safe_url(link,("hexdb.io","planespotters.net","jetphotos.com","airliners.net","airport-data.com")):
        link=url
    return dict(image=decoded_image(data),source="HexDB",credit=aircraft_info.clean(images.get("photographer")) or "Photographer not supplied",link=link)


def lookup(ident,allow_hex=False,key=None,fetch=None,skip_planes=False,skip_hex=False):
    """Return (photo, status, HTTP backoff hints). Do not perform bulk lookups."""
    errors=[]; backoff={}
    for name,provider,enabled in (("Planespotters",lambda:planespotters(ident,fetch),not skip_planes),
                                  ("HexDB",lambda:hexdb(ident,fetch,key),allow_hex and not skip_hex)):
        if not enabled: continue
        try:
            photo=provider()
            if photo: return photo,"Photo from "+photo["source"],backoff
            errors.append(name+": no photo")
        except Exception as exc:
            code=getattr(exc,"code",None)
            if code in (403,429): backoff[name]=86400 if code==403 else 60
            errors.append(name+(": no photo" if code==404 else ": HTTP "+str(code) if code else ": "+type(exc).__name__))
    if not allow_hex: errors.append("N enables HexDB fallback")
    if skip_planes or (allow_hex and skip_hex): errors.append("Provider cooldown")
    return None," | ".join(errors) or "No photo available",backoff


def terminal_mode(env=None):
    env=os.environ if env is None else env
    if env.get("TMUX") or env.get("STY") or env.get("TERM","").startswith(("screen","tmux")):
        return None
    term=env.get("TERM","").lower(); program=env.get("TERM_PROGRAM","").lower()
    if term=="xterm-kitty" or env.get("KITTY_WINDOW_ID") or program in ("wezterm","ghostty"):
        return "kitty"
    if term.startswith("foot") or "sixel" in term:
        return "sixel"
    return None



def preview_region(height,width,radar=False,legend=False,aircraft_list=False):
    """Bottom-right panel (title/source/credit + image rows), or None.

    The table keeps its full-width columns; the radar reserves a right sidebar.
    Nothing occupies the footer or the legend. Tiny terminals keep their old layout.
    """
    if width<78 or height<30: return None
    cols=min(42,max(28,width//3))
    x=width-cols-3
    bottom=height-7 if radar else height-5
    # Radar legend occupies rows 8 through 17; leave a separator row.
    earliest=19 if radar and legend else 9 if radar else 16
    if radar and aircraft_list:
        left=min(42,26+max(0,width-90)//2)
        if x-3-left<20: return None
    rows=min(10,bottom-earliest-3)
    if rows<5: return None
    return (bottom-rows-3,x,cols,rows)

def cell_pixels(fd=1):
    try:
        import fcntl,termios
        rows,cols,x,y=struct.unpack("HHHH",fcntl.ioctl(fd,termios.TIOCGWINSZ,b"\0"*8))
        if rows and cols and x>=cols and y>=rows:
            return max(1,x//cols),max(1,y//rows)
    except (OSError,ValueError,AttributeError): pass
    return 8,16


def fit(image,cols,rows,cell):
    from PIL import Image
    img=image.copy()
    img.thumbnail((min(1000,cols*cell[0]),min(650,rows*cell[1])),
                  getattr(Image,"Resampling",Image).LANCZOS)
    return img


def kitty_bytes(image,cell):
    buf=io.BytesIO(); image.save(buf,format="PNG")
    data=base64.b64encode(buf.getvalue())
    chunks=[data[i:i+4096] for i in range(0,len(data),4096)]
    cols=max(1,math.ceil(image.width/cell[0])); rows=max(1,math.ceil(image.height/cell[1]))
    out=[]
    for i,chunk in enumerate(chunks):
        control=("a=T,f=100,t=d,q=2,C=1,i={},c={},r={},".format(IMAGE_ID,cols,rows) if i==0 else "")
        control+="m="+str(int(i<len(chunks)-1))
        out.append(b"\x1b_G"+control.encode()+b";"+chunk+b"\x1b\\")
    return b"".join(out)


def sixel_bytes(image):
    """Encode a bounded RGB image as actual Sixel pixels, not character art."""
    from PIL import Image
    indexed=image.quantize(colors=64)
    palette=indexed.getpalette()
    w,h=indexed.size; pixels=indexed.tobytes()
    out=[b'\x1bP0;0;0q',('"1;1;{};{}'.format(w,h)).encode()]
    for color in sorted(set(pixels)):
        rgb=palette[color*3:color*3+3]
        out.append(("#{};2;{};{};{}".format(color,*[round(v*100/255) for v in rgb])).encode())
    for y in range(0,h,6):
        band=pixels[y*w:min(y+6,h)*w]
        lines={color:bytearray(w) for color in set(band)}
        for i,p in enumerate(band): lines[p][i%w]|=1<<(i//w)
        for color,line in sorted(lines.items()):
            chars=bytes(v+63 for v in line).rstrip(b"?")
            out.extend([("#{}".format(color)).encode(),chars,b"$"])
        if y+6<h: out.append(b"-")
    out.append(b"\x1b\\")
    return b"".join(out)


def render(image,mode,cols,rows,cell):
    img=fit(image,cols,rows,cell)
    return kitty_bytes(img,cell) if mode=="kitty" else sixel_bytes(img)


def position_bytes(payload,y,x,cursor):
    return ("\x1b[{};{}H".format(y+1,x+1)).encode()+payload+("\x1b[{};{}H".format(cursor[0]+1,cursor[1]+1)).encode()


def delete_kitty():
    return ("\x1b_Ga=d,d=I,i={},q=2;\x1b\\".format(IMAGE_ID)).encode()


def write(data):
    if not sys.stdout.isatty(): return
    sys.stdout.flush()
    sys.stdout.buffer.write(data); sys.stdout.buffer.flush()
