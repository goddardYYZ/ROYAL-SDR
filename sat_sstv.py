"""Offline native PD120/PD180 SSTV decoder for mono PCM16 WAV recordings."""
import struct
import sys
import wave
import zlib
from pathlib import Path

RATE=24000
MODES={95:("PD120",640,496,.1216),96:("PD180",640,496,.18304)}
MAX_SECONDS=1200


def available():
    try:
        import numpy
        import scipy.signal
        return True
    except ImportError:
        return False


def frequencies(path):
    import numpy as np
    from scipy.signal import hilbert, resample_poly, butter, sosfilt
    from math import gcd
    with wave.open(str(path),"rb") as f:
        rate=f.getframerate()
        if f.getsampwidth()!=2 or f.getnchannels()!=1 or not 8000<=rate<=96000:
            raise ValueError("Expected mono 16-bit PCM WAV, 8-96 kHz")
        if f.getnframes()>rate*MAX_SECONDS: raise ValueError("Recording exceeds 20 minutes")
        raw=f.readframes(f.getnframes())
    if len(raw)<rate*2: raise ValueError("Audio is too short")
    audio=np.frombuffer(raw,dtype="<i2").astype(np.float32)
    if rate!=RATE:
        g=gcd(rate,RATE)
        audio=resample_poly(audio,RATE//g,rate//g)
    audio=sosfilt(butter(4,[800,3000],btype="bandpass",fs=RATE,output="sos"),audio).astype(np.float32)
    out=np.empty(len(audio),dtype=np.float32)
    for start in range(0,len(audio),RATE*8):
        end=min(len(audio),start+RATE*8)
        a=max(0,start-256); b=min(len(audio),end+256)
        analytic=hilbert(audio[a:b])
        d=np.angle(analytic[1:]*np.conj(analytic[:-1]))*RATE/(2*np.pi)
        d=np.concatenate(([d[0]],d))
        out[start:end]=d[start-a:end-a]
    return out


def headers(freq,rate=RATE):
    """Find standard VIS leaders and check parity before accepting a mode."""
    import numpy as np
    step=round(rate*.005)
    n=len(freq)//step
    blocks=np.median(freq[:n*step].reshape(n,step),axis=1)
    leaders=np.abs(blocks-1900)<90
    edges=np.flatnonzero(np.diff(np.r_[False,leaders,False]))
    for begin,end in zip(edges[::2],edges[1::2]):
        if end-begin<44 or begin<4: continue
        # Require the first leader and the 1200 Hz break before the second.
        prior=blocks[max(0,begin-68):begin-1]
        if len(prior)<35 or np.count_nonzero(abs(prior-1900)<100)<35: continue
        if not np.any(abs(blocks[max(0,begin-5):begin+1]-1200)<130): continue
        for delta in (0,-1,1,-2,2):
            start=(end+delta)*step
            def tone(slot):
                a=start+round((slot*.03+.008)*rate)
                b=start+round((slot*.03+.022)*rate)
                return float(np.median(freq[a:b])) if a>=0 and b<=len(freq) else 0
            if abs(tone(0)-1200)>130 or abs(tone(9)-1200)>130: continue
            bits=[]; valid=True
            for i in range(1,9):
                f=tone(i)
                if abs(f-1100)<85: bits.append(1)
                elif abs(f-1300)<85: bits.append(0)
                else: valid=False; break
            if not valid or sum(bits)%2: continue
            code=sum(bit<<i for i,bit in enumerate(bits[:7]))
            if code in MODES:
                yield start+round(.30*rate),code
                break


def frame(freq,start,code,rate=RATE):
    """Decode a complete PD frame; require most line-pair sync pulses."""
    import numpy as np
    name,width,height,scan=MODES[code]
    sync=.020; porch=.00208; period=sync+porch+4*scan
    if start+round((height//2)*period*rate)>len(freq)+round(.005*rate): return None
    rgb=np.zeros((height,width,3),dtype=np.uint8)
    good=0; expected=float(start)
    pixel_times=(np.arange(width)+.5)*scan/width
    for pair in range(height//2):
        # Find a sync pulse near the expected start; compensate small clock drift.
        middle=round(expected+sync*rate/2)
        radius=round(.014*rate)
        a=max(0,middle-radius); b=min(len(freq),middle+radius)
        mask=np.abs(freq[a:b]-1200)<140
        edges=np.flatnonzero(np.diff(np.r_[False,mask,False]))
        runs=[(i,j) for i,j in zip(edges[::2],edges[1::2]) if j-i>=round(.009*rate)]
        if runs:
            i,j=max(runs,key=lambda p:p[1]-p[0])
            # Sync end is less affected by the preceding VIS stop tone.
            end=a+j
            if abs(end-(expected+sync*rate))<.012*rate:
                expected=end-sync*rate
                good+=1
        channels=[]
        for k in range(4):
            indices=np.rint(expected+(sync+porch+k*scan+pixel_times)*rate).astype(int)
            # The demodulator and sync estimator can shift the last few pixels
            # beyond the exact WAV end. Permit only a tiny timing tolerance.
            if indices[0]<0 or indices[-1]>=len(freq)+round(.001*rate): return None
            indices=np.minimum(indices,len(freq)-1)
            values=np.clip((freq[indices]-1500)*255/800,0,255)
            channels.append(values)
        y0,cr,cb,y1=channels
        cr=cr-128; cb=cb-128
        for row,y in ((2*pair,y0),(2*pair+1,y1)):
            rgb[row]=np.clip(np.stack((y+1.402*cr,y-.344136*cb-.714136*cr,y+1.772*cb),axis=1),0,255).astype(np.uint8)
        expected+=period*rate
    return rgb if good>=height//2*.80 else None


def write_png(path,rgb):
    h,w,_=rgb.shape
    def chunk(tag,data):
        return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data)&0xffffffff)
    raw=b"".join(b"\0"+row.tobytes() for row in rgb)
    data=b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(raw,6))+chunk(b"IEND",b"")
    Path(path).write_bytes(data)


def decode(path,output):
    freq=frequencies(path)
    output=Path(output); output.mkdir(parents=True,exist_ok=True)
    count=0; last=-RATE
    for start,code in headers(freq):
        if start-last<RATE: continue
        last=start
        rgb=frame(freq,start,code)
        if rgb is None: continue
        count+=1
        write_png(output/("{}-{:02d}.png".format(MODES[code][0],count)),rgb)
        if count>=10: break
    return count


if __name__=="__main__":
    try:
        count=decode(sys.argv[1],sys.argv[2])
        print("Decoded {} complete PD image(s)".format(count),file=sys.stderr)
        sys.exit(0 if count else 2)
    except (ValueError,OSError,ImportError) as exc:
        print(str(exc),file=sys.stderr); sys.exit(1)
