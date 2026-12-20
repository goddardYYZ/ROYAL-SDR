import array
import math
import random
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave

from morse_decoder import (AudioDecoder, MorsePage, RATE, TimingDecoder,
                           decode_symbols, demo_pcm, rtl_command)


class MorseTests(unittest.TestCase):
    def test_symbols(self):
        self.assertEqual(decode_symbols('... --- ... / .---- ..--- ...--'),'SOS 123')
        self.assertEqual(decode_symbols('.-.-.- --..-- ..--..'), '.,?')
        self.assertEqual(decode_symbols('......'),'?')
        with self.assertRaises(ValueError): decode_symbols('not Morse')

    def test_audio_various_speeds_and_rates(self):
        for speed,rate,tone in [(5,8000,700),(18,8000,700),(25,16000,900),(35,16000,500),(12,44100,1000)]:
            with self.subTest(speed=speed,rate=rate):
                data=demo_pcm('CQ TEST 73',wpm=speed,tone=tone,rate=rate)
                d=AudioDecoder(rate,tone,speed)
                # Odd chunk length intentionally tests partial PCM frames.
                for i in range(0,len(data),517): d.feed_pcm(data[i:i+517])
                d.finish()
                self.assertEqual(d.snapshot()['text'].strip(),'CQ TEST 73')
                self.assertEqual(d.snapshot()['errors'],0)

    def test_noisy_slightly_detuned_tone(self):
        rng=random.Random(81)
        data=array.array('h')
        data.frombytes(demo_pcm('CQ TEST',tone=720))
        if sys.byteorder!='little': data.byteswap()
        for i,v in enumerate(data):
            data[i]=max(-32768,min(32767,v+rng.randint(-3500,3500)))
        if sys.byteorder!='little':data.byteswap()
        d=AudioDecoder(tone=700)
        raw=data.tobytes()
        for i in range(0,len(raw),1234): d.feed_pcm(raw[i:i+1234])
        d.finish()
        self.assertEqual(d.snapshot()['text'].strip(),'CQ TEST')

    def test_reject_silence_and_off_tone(self):
        d=AudioDecoder()
        d.feed_pcm(b'\0'*(RATE*2))
        d.feed_pcm(demo_pcm('SOS',tone=1300))
        d.finish()
        self.assertEqual(d.snapshot()['text'],'')
        self.assertFalse(d.snapshot()['keyed'])

    def test_stereo_left_channel(self):
        mono=array.array('h')
        mono.frombytes(demo_pcm('SOS'))
        if sys.byteorder!='little': mono.byteswap()
        stereo=array.array('h',(y for x in mono for y in (x,-x)))
        if sys.byteorder!='little': stereo.byteswap()
        d=AudioDecoder(channels=2)
        raw=stereo.tobytes()
        for i in range(0,len(raw),111): d.feed_pcm(raw[i:i+111])
        d.finish()
        self.assertEqual(d.snapshot()['text'].strip(),'SOS')

    def test_timing_finish_unknown_long_mark(self):
        d=TimingDecoder(20)
        d.feed(True,.06)
        d.feed(False,.18)
        d.feed(True,.5)
        d.finish()
        self.assertEqual(d.text,'E?')
        self.assertEqual(d.errors,1)

    def test_radio_command(self):
        args=rtl_command({'hf':'direct'},7_025_000,700,['-d','2','-p','9'])
        self.assertEqual(args[args.index('-f')+1],'7024300')
        self.assertEqual(args[args.index('-M')+1],'usb')
        self.assertEqual(args[args.index('-r')+1],str(RATE))
        self.assertIn('direct2',args)
        args=rtl_command({'hf':'native'},144_100_000,700,[])
        self.assertNotIn('direct2',args)
        with self.assertRaises(ValueError): rtl_command({},100_000,700,[])

    def test_wav_input_and_demo_safety(self):
        backend=Mock()
        app=SimpleNamespace(demo=False,b=backend,cfg={},prompt=Mock())
        page=MorsePage(app,lambda x:int(float(x)*1e6))
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'test.wav'
            with wave.open(str(path),'wb') as f:
                f.setnchannels(1);f.setsampwidth(2);f.setframerate(RATE)
                f.writeframes(demo_pcm('HELLO'))
            page.start_wav(path)
            backend.thread.join(timeout=5)
            self.assertFalse(backend.thread.is_alive())
            page.update()
            self.assertEqual(page.snapshot()['text'].strip(),'HELLO')
            self.assertFalse(page.busy)
            self.assertIn('complete',page.message)
        backend.spawn.assert_not_called()
        app.demo=True
        with patch('morse_decoder.wave.open',side_effect=AssertionError('demo accessed file')):
            page.start_wav('ignored.wav')
        self.assertIn('disabled',page.message)

    def test_paste_and_setting_validation(self):
        app=SimpleNamespace(demo=True,b=Mock(),cfg={},prompt=Mock(return_value='... --- ...'))
        p=MorsePage(app,lambda x:int(float(x)*1e6))
        p.key('p')
        self.assertEqual(p.snapshot()['text'],'SOS')
        app.prompt.return_value='100'
        p.key('v')
        self.assertEqual(p.wpm,18)
        self.assertIn('5 to 35',p.message)
        app.prompt.return_value='20'
        p.key('v')
        self.assertEqual(p.wpm,20)
        p.key('c')
        self.assertEqual(p.snapshot(),{})


if __name__=='__main__':
    unittest.main()
