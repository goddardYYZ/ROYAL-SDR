"""Streaming satellite Doppler correction, with a phase-continuous IQ mixer."""
import math
from pathlib import Path
import sys

OFFSET=150000
FM_RATE=1200000
AUDIO_RATE=48000
BLOCK=60000


def available():
    try:
        import numpy
        import scipy.signal
        return True
    except ImportError:
        return False


class Mixer:
    def __init__(self,rate):
        self.rate=rate
        self.phase=0.0

    def shift(self,iq,hz):
        import numpy as np
        step=2*math.pi*hz/self.rate
        phase=self.phase+step*np.arange(len(iq),dtype=np.float64)
        self.phase=(self.phase+step*len(iq))%(2*math.pi)
        return iq*np.exp(-1j*phase)


class FM:
    def __init__(self,rate):
        import numpy as np
        from scipy.signal import butter
        if rate%AUDIO_RATE: raise ValueError("FM rate must divide into 48 kHz")
        self.factor=rate//AUDIO_RATE
        self.sos=butter(6,12000,fs=rate,output="sos")
        self.zi=np.zeros((len(self.sos),2),dtype=np.complex128)
        self.offset=0
        self.last=0j

    def convert(self,iq):
        import numpy as np
        from scipy.signal import sosfilt
        filtered,self.zi=sosfilt(self.sos,iq,zi=self.zi)
        sampled=filtered[self.offset::self.factor]
        self.offset=(self.offset-len(iq))%self.factor
        if not len(sampled): return b""
        prev=np.concatenate(([self.last],sampled[:-1]))
        self.last=sampled[-1]
        audio=np.angle(sampled*np.conj(prev))*AUDIO_RATE/(2*math.pi*5000)
        return np.clip(audio*14000,-32768,32767).astype("<i2").tobytes()


def read_shift(path,last):
    try:
        value=float(Path(path).read_text())
        if math.isfinite(value) and abs(value)<=60000: return value
    except (ValueError,OSError): pass
    return last


def main():
    import numpy as np
    rate=int(sys.argv[1]); kind=sys.argv[2]; control=sys.argv[3]
    mixer=Mixer(rate); fm=FM(rate) if kind=="FM" else None
    last=0.; carry=b""
    while True:
        block=sys.stdin.buffer.read(BLOCK*2)
        if not block: break
        block=carry+block; carry=block[len(block)//2*2:]; block=block[:len(block)//2*2]
        if not block: continue
        data=np.frombuffer(block,dtype=np.uint8).astype(np.float32)-127.5
        iq=data[::2]+1j*data[1::2]
        last=read_shift(control,last)
        # RF center is nominal + OFFSET; shift the predicted carrier to DC.
        iq=mixer.shift(iq,last-OFFSET)
        if fm: result=fm.convert(iq)
        else:
            out=np.empty(len(iq)*2,dtype=np.uint8)
            out[::2]=np.clip(np.rint(iq.real+127.5),0,255).astype(np.uint8)
            out[1::2]=np.clip(np.rint(iq.imag+127.5),0,255).astype(np.uint8)
            result=out.tobytes()
        sys.stdout.buffer.write(result)
        sys.stdout.buffer.flush()


if __name__=="__main__":
    try: main()
    except BrokenPipeError: pass
