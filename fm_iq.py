"""Streaming FM discriminator and relative IQ/MPX diagnostics (optional NumPy/SciPy)."""
import argparse
import json
import math
import os
from pathlib import Path
import sys
import time

try:
    import numpy as np
    from scipy import signal
except ImportError:
    np = signal = None

IQ_RATE = 2400000
IF_RATE = 480000
MPX_RATE = 192000
OFFSET = 250000
WIDTHS = (160, 180, 200, 220, 240, 280)
BLOCK = 120000  # complex samples, divisible by both decimation factors


def available():
    return np is not None and signal is not None


def db(value):
    return float(10*np.log10(max(float(value), 1e-20)))


def contrast(f, p, center, inner, outer, peak=False):
    band = p[abs(f-center)<=inner]
    near = p[(abs(f-center)>=inner*1.5)&(abs(f-center)<=outer)]
    return db((np.max(band) if peak else np.mean(band))/max(float(np.median(near) if peak else np.mean(near)),1e-20))


def adaptive_blend(pilot, rds=None):
    """Conservative heuristic, not a pilot-lock detector."""
    if pilot is None: return 0
    return max(0,min(100,round((pilot-9)*100/16)))


def gain_score(m):
    # Favor pilot contrast, penalize saturation and very low ADC levels.
    return m["pilot"] - 40*min(1,m["clip"]/1.0) - max(0,-30-m["rms"])*0.2


class Receiver:
    def __init__(self, width=200):
        if not available(): raise RuntimeError("Install python3-numpy and python3-scipy")
        if width not in WIDTHS: raise ValueError("Unsupported RF width")
        self.rf = signal.firwin(241,width*500,fs=IQ_RATE).astype(np.float32)
        self.lp = (2*signal.firwin(101,82000,fs=IF_RATE*2)).astype(np.float32)
        self.iq_history = np.zeros(240,np.complex64)
        self.mpx_history = np.zeros(100,np.float32)
        self.previous = np.complex64(1)
        # OFFSET/IQ_RATE repeats every 48 samples, and BLOCK is a multiple of 48.
        self.osc = np.exp(2j*np.pi*OFFSET/IQ_RATE*np.arange(BLOCK)).astype(np.complex64)
        self.phase = 0
        self.last = {}
        self.spectra = []
        self.rf_levels = []
        self.chunks = 0

    def process(self, raw):
        if len(raw)!=2*BLOCK: raise ValueError("Expected a full aligned IQ block")
        a = np.frombuffer(raw,np.uint8).reshape(-1,2)
        v = a.astype(np.float32)-127.5
        z = v[:,0]+1j*v[:,1]
        centered = z-np.mean(z)
        rms = db(np.mean(abs(centered)**2)/(2*127.5**2))
        clip = float(np.mean((a==0)|(a==255))*100)
        span = int(a.max())-int(a.min())
        z = centered*self.osc
        joined = np.concatenate((self.iq_history,z))
        filtered = signal.upfirdn(self.rf,joined,down=5)[48:48+BLOCK//5]
        self.iq_history = joined[-240:].copy()
        prev = np.concatenate(([self.previous],filtered[:-1]))
        self.previous = filtered[-1]
        discriminator = np.angle(filtered*np.conj(prev)).astype(np.float32)
        joined = np.concatenate((self.mpx_history,discriminator))
        mpx = signal.upfirdn(self.lp,joined,up=2,down=5)[40:40+BLOCK//5*2//5]
        self.mpx_history = joined[-100:].copy()
        self.chunks += 1
        # Average multiple independent FFT windows, report relative power.
        if self.chunks % 2 == 0:
            f,p=signal.welch(mpx,MPX_RATE,nperseg=4096)
            self.spectra.append(p)
            self.rf_levels.append((rms,clip,span))
        if len(self.spectra)>=5:
            p=np.mean(self.spectra,axis=0)
            levels=np.asarray(self.rf_levels)
            bins=[db(np.mean(p[(f>=i*1000)&(f<(i+1)*1000)])) for i in range(80)]
            self.last=dict(rms=float(np.mean(levels[:,0])),clip=float(np.mean(levels[:,1])),
                           span=int(np.max(levels[:,2])),pilot=contrast(f,p,19000,100,1000,True),
                           rds=contrast(f,p,57000,1800,4500),spectrum=bins,
                           floor=db(np.median(p[(f>65000)&(f<80000)])))
            self.spectra.clear(); self.rf_levels.clear()
        # Raw, un-deemphasized MPX; same stream goes to audio and RDS.
        return np.clip(mpx*(IF_RATE/(2*np.pi*75000))*12000,-32768,32767).astype("<i2").tobytes()


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--width",type=int,choices=WIDTHS,default=200)
    p.add_argument("--metrics",type=Path,required=True)
    args=p.parse_args()
    rx=Receiver(args.width)
    source=sys.stdin.buffer; out=sys.stdout.buffer
    while True:
        raw=source.read(BLOCK*2)
        if len(raw)!=BLOCK*2: break
        pcm=rx.process(raw)
        out.write(pcm); out.flush()
        if rx.chunks%10==0 and rx.last:
            tmp=args.metrics.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(rx.last,seen=time.monotonic())))
            os.replace(tmp,args.metrics)


if __name__=="__main__":
    try: main()
    except BrokenPipeError: pass
