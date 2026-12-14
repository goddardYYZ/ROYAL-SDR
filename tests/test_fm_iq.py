import unittest
import fm_iq

@unittest.skipUnless(fm_iq.available(),"optional NumPy/SciPy not installed")
class IQTests(unittest.TestCase):
    def test_stream_preserves_multiplex(self):
        np=fm_iq.np
        rx=fm_iq.Receiver(200)
        phase=0.0
        parts=[]
        for index in range(12):
            t=(index*fm_iq.BLOCK+np.arange(fm_iq.BLOCK))/fm_iq.IQ_RATE
            mpx=.25*np.sin(2*np.pi*1000*t)+.1*np.sin(2*np.pi*19000*t)+.04*np.sin(2*np.pi*57000*t)
            phase_steps=2*np.pi*(-fm_iq.OFFSET+75000*mpx)/fm_iq.IQ_RATE
            phases=phase+np.cumsum(phase_steps)
            phase=phases[-1]%(2*np.pi)
            iq=60*np.exp(1j*phases)
            raw=np.column_stack((iq.real+127.5,iq.imag+127.5)).round().astype(np.uint8).tobytes()
            pcm=rx.process(raw)
            self.assertEqual(len(pcm),fm_iq.BLOCK*2*2//25)
            parts.append(np.frombuffer(pcm,dtype="<i2"))
        f,p=fm_iq.signal.welch(np.concatenate(parts)[2000:].astype(float),fm_iq.MPX_RATE,nperseg=8192)
        for freq in (1000,19000,57000):
            self.assertGreater(fm_iq.contrast(f,p,freq,100,1000,True),15)
        self.assertEqual(len(rx.last["spectrum"]),80)
        self.assertEqual(rx.last["clip"],0)
        self.assertGreater(rx.last["pilot"],15)

    def test_gain_score_and_blend(self):
        self.assertGreater(fm_iq.gain_score(dict(pilot=15,clip=0,rms=-18)),
                           fm_iq.gain_score(dict(pilot=15,clip=1,rms=-10)))
        self.assertEqual(fm_iq.adaptive_blend(None),0)
        self.assertEqual(fm_iq.adaptive_blend(9),0)
        self.assertEqual(fm_iq.adaptive_blend(25),100)

if __name__=="__main__":
    unittest.main()
