import datetime as dt
import json
import math
import tempfile
import unittest
from pathlib import Path
import wave

import satellites as sat
import sat_doppler as dsp
import sat_sstv as sstv


class ScheduleGalleryTests(unittest.TestCase):
    def test_schedule_window(self):
        t=dt.datetime(2026,12,14,tzinfo=dt.timezone.utc)
        p=(t+dt.timedelta(minutes=2),t+dt.timedelta(minutes=5),t+dt.timedelta(minutes=10),60)
        window=sat.pass_window(p,t)
        self.assertEqual(window,(t+dt.timedelta(seconds=90),t+dt.timedelta(seconds=615)))
        self.assertIsNone(sat.scheduled_seconds(window,t))
        self.assertEqual(sat.scheduled_seconds(window,window[0]),525)
        self.assertEqual(sat.scheduled_seconds(window,window[1]),0)
        with self.assertRaises(ValueError): sat.pass_window(p,window[1])
        with self.assertRaises(ValueError): sat.pass_window((t,t,t+dt.timedelta(hours=1),50),t)

    def test_gallery_and_latest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); d=root/"20261214T120000Z-test"; d.mkdir()
            p=d/"received.png"; p.write_bytes(b"png")
            (d/"ignore.txt").write_text("ignore")
            (d/"link.png").symlink_to(p)
            (d/"audio.wav").write_bytes(b"wav")
            (d/"capture.json").write_text(json.dumps(dict(kind="FM",started_utc=1,frequency_hz=145800000)))
            self.assertEqual(sat.image_gallery(root),[p])
            self.assertEqual(sat.latest_capture(root)["path"],d/"audio.wav")

    def test_control_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"shift"
            self.assertEqual(dsp.read_shift(p,123),123)
            for v in ("nan","inf","99999","garbage"):
                p.write_text(v)
                self.assertEqual(dsp.read_shift(p,123),123)
            p.write_text("-2000")
            self.assertEqual(dsp.read_shift(p,123),-2000)


@unittest.skipUnless(dsp.available(),"NumPy/SciPy not installed")
class SignalTests(unittest.TestCase):
    def test_mixer_phase_continuity(self):
        import numpy as np
        rate=100000; mixer=dsp.Mixer(rate); n=101
        a=mixer.shift(np.ones(n,dtype=complex),2500)
        b=mixer.shift(np.ones(n,dtype=complex),-3000)
        expected=np.exp(-1j*(2*np.pi*2500*n/rate))
        self.assertAlmostEqual(abs(b[0]-expected),0,places=10)
        self.assertAlmostEqual(abs(b[1]/b[0]-np.exp(1j*2*np.pi*3000/rate)),0,places=10)
        tone=np.exp(1j*2*np.pi*4000*np.arange(1000)/rate)
        self.assertTrue(np.allclose(dsp.Mixer(rate).shift(tone,4000),1))

    def test_fm_stream(self):
        import numpy as np
        rate=dsp.FM_RATE
        t=np.arange(rate//10)/rate
        iq=np.exp(-1j*2*np.cos(2*np.pi*1000*t))
        fm=dsp.FM(rate)
        audio=b"".join(fm.convert(x) for x in np.array_split(iq,17))
        data=np.frombuffer(audio,dtype="<i2")
        self.assertEqual(len(data),4800)
        spectrum=np.abs(np.fft.rfft(data[480:]))
        self.assertAlmostEqual(np.argmax(spectrum)*48000/4320,1000,delta=12)

    def test_native_pd120_wav(self):
        self.check_native_wav(95)

    def test_native_pd180_wav(self):
        self.check_native_wav(96)

    def check_native_wav(self,code):
        import numpy as np
        rate=sstv.RATE
        name,width,height,scan=sstv.MODES[code]
        parts=[(1900,.30),(1200,.01),(1900,.30),(1200,.03)]
        bits=[(code>>i)&1 for i in range(7)]
        bits.append(sum(bits)%2)
        parts.extend((1100 if bit else 1300,.03) for bit in bits)
        parts.append((1200,.03))
        # A 640 x 496 image, four constant channels per line pair.
        for _ in range(height//2):
            parts.extend([(1200,.02),(1500,.00208),(1900,scan),
                          (1900,scan),(1900,scan),(2100,scan)])
        total=0.; previous=0; arrays=[]
        for tone,seconds in parts:
            total+=seconds*rate
            end=round(total)
            arrays.append(np.full(end-previous,tone,dtype=np.float32))
            previous=end
        freq=np.concatenate(arrays)
        # Generate phase-continuous audio and verify the real WAV demodulation path.
        audio=(20000*np.sin(np.cumsum(freq,dtype=np.float64)*2*np.pi/rate)).astype("<i2")
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"test.wav"; output=Path(tmp)/"out"
            with wave.open(str(p),"wb") as f:
                f.setnchannels(1); f.setsampwidth(2); f.setframerate(rate); f.writeframes(audio.tobytes())
            self.assertEqual(sstv.decode(p,output),1)
            image=(output/(name+"-01.png")).read_bytes()
            self.assertEqual(image[:8],b"\x89PNG\r\n\x1a\n")
            self.assertEqual(int.from_bytes(image[16:20],"big"),width)
            self.assertEqual(int.from_bytes(image[20:24],"big"),height)
            import zlib
            size=int.from_bytes(image[33:37],"big")
            pixels=np.frombuffer(zlib.decompress(image[41:41+size]),dtype=np.uint8).reshape(height,1+width*3)
            self.assertAlmostEqual(float(np.median(pixels[0::2,1:])),127,delta=10)
            self.assertAlmostEqual(float(np.median(pixels[1::2,1:])),191,delta=10)
        # Truncated transmission should not produce a complete image.
        self.assertIsNone(sstv.frame(freq[:rate*10],round(.91*rate),code))


if __name__=="__main__":
    unittest.main()
