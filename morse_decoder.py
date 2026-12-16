"""Receive-only international Morse decoding and curses interface.

The decoder detects a selected audible tone, classifies marks and spaces using
the configured character speed, and outputs text. It does not transmit.
"""
import array
import curses
import math
import re
import shutil
import subprocess
import sys
import threading
import time
import wave
import textwrap
from pathlib import Path

CODES = {
    '.-':'A','-...':'B','-.-.':'C','-..':'D','.':'E','..-.':'F',
    '--.':'G','....':'H','..':'I','.---':'J','-.-':'K','.-..':'L',
    '--':'M','-.':'N','---':'O','.--.':'P','--.-':'Q','.-.':'R',
    '...':'S','-':'T','..-':'U','...-':'V','.--':'W','-..-':'X',
    '-.--':'Y','--..':'Z','-----':'0','.----':'1','..---':'2',
    '...--':'3','....-':'4','.....':'5','-....':'6','--...':'7',
    '---..':'8','----.':'9','.-.-.-':'.','--..--':',','..--..':'?',
    '.----.':"'",'-.-.--':'!','-..-.':'/','-.--.':'(','-.--.-':')',
    '.-...':'&','---...':':','-.-.-.':';','-...-':'=','.-.-.':'+',
    '-....-':'-','..--.-':'_','.-..-.':'"','...-..-':'$','.--.-.':'@',
}
ENCODE = {v:k for k,v in CODES.items()}
RATE = 8000
LIMIT = 4096
DEMO = 'CQ TEST 73'


def decode_symbols(value):
    """Decode dot/dash groups separated by spaces, words by /."""
    words = []
    if not re.fullmatch(r'[.\-/\s]*',value):
        raise ValueError('Use dots and dashes, spaces between letters, / between words.')
    for word in value.split('/'):
        if word.strip():
            words.append(''.join(CODES.get(c,'?') for c in word.split()))
    return ' '.join(words)


class TimingDecoder:
    """Incremental timing state machine with manually specified WPM."""
    def __init__(self,wpm=18):
        if not 5 <= wpm <= 35:
            raise ValueError('Speed must be 5–35 WPM.')
        self.dot=1.2/wpm
        self.keyed=False
        self.duration=0.
        self.pattern=''
        self.text=''
        self.last_code=''
        self.errors=0

    def emit(self):
        if self.pattern:
            code=self.pattern
            self.last_code=code
            ch=CODES.get(code,'?')
            if code not in CODES: self.errors+=1
            self.text=(self.text+ch)[-LIMIT:]
            self.pattern=''

    def mark(self):
        d=self.duration/self.dot
        # A brief click is not a dot. An excessively long mark is invalid.
        if d < .4: return
        if d < 2: self.pattern+='.'
        elif d < 5: self.pattern+='-'
        else: self.pattern+='~'
        if len(self.pattern)>10: self.pattern='~'

    def feed(self,on,seconds):
        if on != self.keyed:
            if self.keyed: self.mark()
            self.keyed=on; self.duration=0.
        self.duration+=seconds
        if not self.keyed:
            if self.duration >= 2*self.dot: self.emit()
            if self.duration >= 5*self.dot and self.text and not self.text.endswith(' '):
                self.text=(self.text+' ')[-LIMIT:]

    def finish(self):
        if self.keyed: self.mark()
        self.keyed=False; self.duration=0.
        self.emit()


class AudioDecoder:
    """10 ms Hann-window quadrature tone detection and Morse timing.

    Contrast rejects broadband or off-tone audio; the manual level gate is
    expressed in dBFS relative to the input sample amplitude, not RF power.
    """
    def __init__(self,rate=RATE,tone=700,wpm=18,gate=-55,channels=1):
        if not 8000<=rate<=96000 or not 300<=tone<=1500 or tone>=rate/2:
            raise ValueError('Unsupported sample rate or tone.')
        if channels not in (1,2): raise ValueError('Only mono or stereo PCM is supported.')
        self.rate,self.channels,self.gate=rate,channels,gate
        self.n=round(rate*.01); self.seconds=self.n/rate
        self.window=[.5-.5*math.cos(2*math.pi*i/(self.n-1)) for i in range(self.n)]
        self.total=sum(self.window)
        self.cos=[w*math.cos(2*math.pi*tone*i/rate) for i,w in enumerate(self.window)]
        self.sin=[w*math.sin(2*math.pi*tone*i/rate) for i,w in enumerate(self.window)]
        self.samples=[]
        self.carry=b''
        self.timing=TimingDecoder(wpm)
        self.level=-120.; self.contrast=0.; self.keyed=False; self.pending=False

    def feed_pcm(self,chunk):
        size=2*self.channels
        data=self.carry+chunk
        end=len(data)//size*size
        self.carry=data[end:]
        pcm=array.array('h'); pcm.frombytes(data[:end])
        if sys.byteorder!='little': pcm.byteswap()
        # The left channel is used for stereo files to avoid phase cancellation.
        self.samples.extend(pcm[::self.channels])
        end=len(self.samples)//self.n*self.n
        for i in range(0,end,self.n):
            self.frame(self.samples[i:i+self.n])
        self.samples=self.samples[end:]

    def frame(self,samples):
        i=sum(a*b for a,b in zip(samples,self.cos))
        q=sum(a*b for a,b in zip(samples,self.sin))
        energy=sum(w*x*x for x,w in zip(samples,self.window))
        strength=i*i+q*q
        amp=2*math.sqrt(strength)/self.total
        self.level=20*math.log10(max(amp/32768,1e-6))
        self.contrast=min(1.,2*strength/(self.total*energy)) if energy>0 else 0.
        raw=self.level>=self.gate and self.contrast>=.55
        # Two-window debounce. Backdate a confirmed edge to the first window.
        if raw==self.keyed:
            if self.pending: self.timing.feed(self.keyed,self.seconds)
            self.pending=False
            self.timing.feed(self.keyed,self.seconds)
        elif self.pending:
            self.keyed=raw; self.pending=False
            self.timing.feed(raw,2*self.seconds)
        else:
            self.pending=True

    def finish(self):
        if self.pending: self.timing.feed(self.keyed,self.seconds)
        self.pending=False; self.keyed=False; self.timing.finish()
        self.samples=[]; self.carry=b''

    def snapshot(self):
        return dict(text=self.timing.text,pattern=self.timing.pattern,last=self.timing.last_code,
                    errors=self.timing.errors,level=self.level,contrast=self.contrast,keyed=self.keyed)


def demo_pcm(value=DEMO,wpm=18,tone=700,rate=RATE,amplitude=10000):
    """Generate deterministic, original Morse test audio without hardware."""
    dot=round(rate*1.2/wpm); runs=[]
    words=value.upper().split()
    for wi,word in enumerate(words):
        for ci,ch in enumerate(word):
            code=ENCODE.get(ch)
            if not code: raise ValueError('Unsupported demo character.')
            for mi,mark in enumerate(code):
                runs.append((True,1 if mark=='.' else 3))
                if mi+1<len(code): runs.append((False,1))
            if ci+1<len(word): runs.append((False,3))
        if wi+1<len(words): runs.append((False,7))
    runs.append((False,8))
    pcm=array.array('h')
    t=0
    for on,units in runs:
        for _ in range(units*dot):
            # Slight deterministic noise plus sinusoid; no use of broadcast content.
            value=amplitude*math.sin(2*math.pi*tone*t/rate) if on else 0
            noise=45*math.sin(t*1.73)
            pcm.append(round(value+noise)); t+=1
    if sys.byteorder!='little': pcm.byteswap()
    return pcm.tobytes()


def rtl_command(config,carrier,tone,common):
    dial=carrier-tone
    if not 100_000<=dial<=1_766_000_000:
        raise ValueError('Carrier minus tone is outside supported tuning range.')
    args=['rtl_fm','-f',str(dial),'-M','usb','-s','24000','-r',str(RATE)]+list(common)
    if dial<24_000_000 and config.get('hf')=='direct':
        args+=['-E','direct2']
    return args+['-']


class MorsePage:
    def __init__(self,app,frequency_parser):
        self.a=app; self.frequency_parser=frequency_parser
        self.carrier=7_025_000; self.tone=700; self.wpm=18; self.gate=-55
        self.decoder=None; self.lock=threading.Lock(); self.state={}
        self.busy=False; self.source='Idle'; self.message='S starts RTL CW; D runs a synthetic test.'
        self.event=None

    def open(self):
        self.busy=False

    def stop(self):
        if self.busy:
            self.a.b.stop()
            self.busy=False
            self.message='Stopped. Decoded text retained.'

    def snapshot(self):
        with self.lock:
            return self.decoder.snapshot() if self.decoder else dict(self.state)

    def _init(self,source,rate=RATE,channels=1):
        self.stop()
        self.a.b.begin('morse')
        self.source=source
        with self.lock:
            self.decoder=AudioDecoder(rate,self.tone,self.wpm,self.gate,channels)
            self.state={}
        self.event=threading.Event()
        self.a.b.stop_event=self.event
        self.busy=True; self.message='Receiving. Text appears once a character gap is detected.'

    def _launch(self,worker):
        # Backend owns the stop event, process handles and thread cleanup.
        self.a.b.thread=threading.Thread(target=worker,daemon=True)
        self.a.b.thread.start()

    def _feed(self,decoder,data):
        with self.lock: decoder.feed_pcm(data)

    def _finish(self,decoder):
        with self.lock: decoder.finish()

    def _pipe(self,job,decoder,event):
        try:
            while not event.is_set():
                chunk=job.stdout.read(2048)
                if not chunk: break
                self._feed(decoder,chunk)
            if not event.is_set():
                self._finish(decoder)
                self.message='Audio stream ended.' if job.poll() in (None,0) else 'Receiver failed: '+self.a.b.tail()
        except (OSError,ValueError) as exc:
            if not event.is_set(): self.message='Input error: '+str(exc)

    def start_radio(self):
        if self.a.demo:
            self.start_demo(); return
        if not shutil.which('rtl_fm'):
            self.message='rtl_fm is missing. Run installer repair.'; return
        args=rtl_command(self.a.cfg,self.carrier,self.tone,self.a.b.common())
        self._init('RTL-SDR CW (USB offset)')
        try:
            job=self.a.b.spawn(args,stdout=subprocess.PIPE,bufsize=0)
            decoder,event=self.decoder,self.event
            self._launch(lambda:self._pipe(job,decoder,event))
        except OSError as exc:
            self.stop(); self.message=str(exc)

    def start_audio(self):
        if self.a.demo:
            self.start_demo(); return
        if not shutil.which('arecord'):
            self.message='Audio input needs optional alsa-utils (arecord).'; return
        # Only start capturing the default input on explicit A key.
        self._init('Default ALSA microphone / line input')
        try:
            job=self.a.b.spawn(['arecord','-q','-t','raw','-f','S16_LE','-c','1','-r',str(RATE)],
                               stdout=subprocess.PIPE,bufsize=0)
            decoder,event=self.decoder,self.event
            self._launch(lambda:self._pipe(job,decoder,event))
        except OSError as exc:
            self.stop(); self.message=str(exc)

    def start_demo(self):
        self._init('SIMULATED CW')
        decoder,event=self.decoder,self.event
        data=demo_pcm(wpm=self.wpm,tone=self.tone)
        def run():
            for i in range(0,len(data),RATE//5):
                if event.is_set(): return
                self._feed(decoder,data[i:i+RATE//5])
                if event.wait(.1): return
            if not event.is_set():
                self._finish(decoder); self.message='Synthetic CW test complete.'
        self._launch(run)

    def start_wav(self,path):
        if self.a.demo:
            self.message='File access disabled in demo. D runs a synthetic test.'; return
        wav=wave.open(str(path),'rb')
        try:
            if wav.getsampwidth()!=2 or wav.getcomptype()!='NONE':
                raise ValueError('Choose an uncompressed 16-bit PCM WAV file.')
            rate,channels=wav.getframerate(),wav.getnchannels()
            if not 8000<=rate<=96000 or channels not in (1,2):
                raise ValueError('Use 8–96 kHz mono/stereo PCM WAV.')
            self._init('WAV: '+Path(path).name,rate,channels)
            decoder,event=self.decoder,self.event
            def run():
                try:
                    with wav:
                        while not event.is_set():
                            data=wav.readframes(1024)
                            if not data: break
                            self._feed(decoder,data)
                        if not event.is_set():
                            self._finish(decoder); self.message='WAV decoding complete.'
                except (OSError,ValueError,wave.Error) as exc:
                    if not event.is_set(): self.message='WAV error: '+str(exc)
            self._launch(run)
        except BaseException:
            wav.close(); raise

    def update(self):
        if self.busy and self.a.b.thread and not self.a.b.thread.is_alive():
            self.a.b.stop(); self.busy=False

    def draw(self):
        a=self.a; h,w=a.s.getmaxyx(); info=self.snapshot()
        a.header('MORSE DECODER','International Morse / receive only')
        a.put(7,3,f'Carrier {self.carrier/1e6:.6f} MHz | Tone {self.tone} Hz | {self.wpm} WPM | Gate {self.gate} dBFS','gold',True)
        a.put(8,3,('ACTIVE: ' if self.busy else 'IDLE: ')+self.source,'green' if self.busy else 'muted')
        if info and 'level' in info:
            a.put(9,3,f"Tone {info['level']:.1f} dBFS | Contrast {info['contrast']:.0%} | {'KEY DOWN' if info['keyed'] else 'KEY UP'}")
            a.put(10,3,f"Current: {info['pattern'] or '-'} | Last: {info['last'] or '-'} | Unknown: {info['errors']}",'muted')
        a.put(12,3,'DECODED TEXT','gold',True)
        lines=textwrap.wrap(info.get('text','') or '(Waiting for Morse)',width=max(1,w-7),
                            replace_whitespace=True,drop_whitespace=True)
        count=max(1,h-19)
        for i,line in enumerate(lines[-count:]): a.put(13+i,3,line)
        a.put(h-6,3,self.message,'green')
        a.put(h-5,3,'S RTL CW | A Audio input | W WAV | D Demo | P Paste | Space Stop','gold')
        a.hint('F Carrier | T Tone | V Speed | G Gate | C Clear | Esc Home')

    def key(self,k):
        a=self.a
        try:
            if k==' ': self.stop()
            elif k=='s': self.start_radio()
            elif k=='a': self.start_audio()
            elif k=='d': self.start_demo()
            elif k=='w':
                if self.busy: self.stop()
                value=a.prompt('Input 16-bit PCM WAV path','')
                if value: self.start_wav(Path(value).expanduser())
            elif k=='p':
                if self.busy: self.stop()
                value=a.prompt('Morse: dots/dashes; spaces separate letters, / words','')
                if value is None: return
                decoded=decode_symbols(value)
                with self.lock:
                    self.decoder=None; self.state={'text':decoded}
                self.source='Pasted symbols'; self.message='Decoded typed Morse.'
            elif k in ('f','t','v','g'):
                if self.busy: self.message='Stop the decoder with Space before changing settings.'; return
                if k=='f':
                    value=a.prompt('CW carrier frequency (MHz)',self.carrier/1e6)
                    if value is not None:
                        hz=self.frequency_parser(value)
                        if hz-self.tone<100_000: raise ValueError('Carrier too low for selected tone.')
                        self.carrier=hz
                else:
                    name,low,high,attr={'t':('Tone pitch (Hz)',300,1500,'tone'),
                        'v':('Character speed (WPM)',5,35,'wpm'),
                        'g':('Minimum tone level (dBFS)',-90,-10,'gate')}[k]
                    value=a.prompt(name,getattr(self,attr))
                    if value is None: return
                    n=int(value)
                    if not low<=n<=high: raise ValueError(f'Use {low} to {high}.')
                    if k=='t' and self.carrier-n<100_000: raise ValueError('Carrier too low for selected tone.')
                    setattr(self,attr,n)
                self.message='Setting updated. Start a new decode.'
            elif k=='c':
                if self.busy: self.stop()
                with self.lock: self.decoder=None; self.state={}
                self.message='Text cleared.'
        except (OSError,ValueError,OverflowError,wave.Error,EOFError) as exc:
            self.message=str(exc)
