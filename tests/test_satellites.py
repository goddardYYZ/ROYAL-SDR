import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock
from urllib.error import HTTPError
import wave

import satellites as sat

FIELDS=dict(OBJECT_NAME="ISS (TEST)",OBJECT_ID="1998-067A",NORAD_CAT_ID=25544,
    EPOCH="2026-12-14T12:00:00.000000",MEAN_MOTION=15.49,ECCENTRICITY=.0005,
    INCLINATION=51.64,RA_OF_ASC_NODE=120.0,ARG_OF_PERICENTER=80.0,MEAN_ANOMALY=10.0,
    BSTAR=.0001,MEAN_MOTION_DOT=.0001,MEAN_MOTION_DDOT=0.0,EPHEMERIS_TYPE=0,
    ELEMENT_SET_NO=999,REV_AT_EPOCH=12345,CLASSIFICATION_TYPE="U")


class SatelliteTests(unittest.TestCase):
    def test_elements_cache(self):
        fetch=MagicMock()
        fetch.return_value.__enter__.return_value.read.return_value=json.dumps([FIELDS]).encode()
        with tempfile.TemporaryDirectory() as tmp:
            first=sat.elements(25544,Path(tmp),now=100000,fetch=fetch)
            self.assertEqual(first[0],FIELDS)
            self.assertIn("FORMAT=JSON",fetch.call_args[0][0].full_url)
            self.assertEqual(sat.elements(25544,Path(tmp),now=100001,fetch=fetch),first)
            self.assertEqual(fetch.call_count,1)
            fetch.side_effect=HTTPError("https://celestrak.org",503,"error",{},None)
            data,fetched,error=sat.elements(25544,Path(tmp),now=100000+sat.REFRESH,fetch=fetch)
            self.assertEqual(data,FIELDS)
            self.assertEqual(fetched,100000)
            self.assertIn("503",error)
            sat.elements(25544,Path(tmp),now=100001+sat.REFRESH,fetch=fetch)
            self.assertEqual(fetch.call_count,2)

    def test_no_cache_failure_cooldown(self):
        fetch=MagicMock(side_effect=OSError("offline"))
        with tempfile.TemporaryDirectory() as tmp:
            for now in (100000,100001):
                with self.assertRaisesRegex(RuntimeError,"CelesTrak download failed"):
                    sat.elements(25544,Path(tmp),now=now,fetch=fetch)
            self.assertEqual(fetch.call_count,1)

    def test_doppler_and_capture(self):
        self.assertGreater(sat.doppler(437800000,-7),0)
        self.assertLess(sat.doppler(437800000,7),0)
        args=sat.capture_command(137100000,"LRPT",60,["-d","0"],"file.cu8")
        self.assertEqual(args[0],"rtl_sdr")
        self.assertEqual(args[args.index("-n")+1],str(60*sat.IQ_RATE))
        self.assertEqual(sat.capture_bytes("LRPT",60),122880000)
        self.assertEqual(sat.capture_command(145800000,"FM",60,[],"file.pcm")[0],"rtl_fm")
        with self.assertRaises(ValueError): sat.capture_command(137100000,"LRPT",1201,[],"file")
        cmd=sat.decode_command("file.cu8","out",sat.PIPELINES[0],100)
        self.assertIn("cu8",cmd)
        self.assertEqual(cmd[:3],["satdump","pipeline",sat.PIPELINES[0]])

    def test_sky_projection(self):
        self.assertEqual(sat.sky_cell(0,0,12,6),(0,-6))
        self.assertEqual(sat.sky_cell(90,0,12,6),(12,0))
        self.assertEqual(sat.sky_cell(180,0,12,6),(0,6))
        self.assertEqual(sat.sky_cell(270,0,12,6),(-12,0))
        self.assertEqual(sat.sky_cell(45,90,12,6),(0,0))
        self.assertIsNone(sat.sky_cell(0,-1,12,6))

    def test_wav(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"raw"
            p.write_bytes(b"\x00\x01\x02\x03\x04")
            out=sat.pcm_to_wav(p,Path(tmp)/"audio.wav")
            with wave.open(str(out)) as f:
                self.assertEqual((f.getnchannels(),f.getsampwidth(),f.getframerate(),f.getnframes()),(1,2,48000,2))

    @unittest.skipUnless(sat.available(),"Skyfield not installed")
    def test_orbit(self):
        orbit=sat.Orbit(FIELDS,(43.68,-79.63))
        when=dt.datetime(2026,12,14,12,tzinfo=dt.timezone.utc)
        az,el,dist,rate=orbit.position(when)
        self.assertTrue(0<=az<=360 and -90<=el<=90 and dist>0 and abs(rate)<10)
        passes=orbit.passes(when)
        self.assertTrue(passes)
        for rise,peak,end,elev in passes:
            self.assertTrue(peak<=end and elev>=9.9)
            if rise: self.assertLessEqual(rise,peak)

if __name__=="__main__":
    unittest.main()
