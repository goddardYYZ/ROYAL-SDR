import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import airband

AIRPORTS = """ident,type,latitude_deg,longitude_deg,name,icao_code,gps_code
NEAR,small_airport,43.6,-79.6,Near airport,TEST,
FAR,large_airport,45,-79.6,Far airport,,
CLOSED,closed,43.6,-79.6,Closed airport,,
"""
FREQUENCIES = """airport_ident,type,description,frequency_mhz
NEAR,TWR,Tower,119.025
NEAR,GND,Ground,121.625
NEAR,TWR,Tower,119.025
NEAR,VOR,Navigation,113.0
NEAR,OTHER,Invalid,nan
FAR,ATIS,Weather,118.025
CLOSED,TWR,Tower,120
UNKNOWN,TWR,Tower,120
"""


class AirbandTests(unittest.TestCase):
    def test_coordinates(self):
        self.assertEqual(airband.coordinates("43.6", "-79.6"), (43.6, -79.6))
        for value in [(91, 0), (0, 181), (float("nan"), 0)]:
            with self.assertRaises(ValueError):
                airband.coordinates(*value)

    def test_directory_and_distance(self):
        rows = airband.parse_directory(AIRPORTS, FREQUENCIES)
        self.assertEqual(len(rows), 3)
        local = airband.nearby(rows, 43.6, -79.6, 100)
        self.assertEqual([c["hz"] for c in local], [121625000, 119025000])
        self.assertEqual(local[0]["code"], "TEST")
        self.assertAlmostEqual(local[0]["distance"], 0)
        self.assertEqual(len(airband.nearby(rows, 43.6, -79.6, 200)), 3)
        self.assertAlmostEqual(airband.distance_km(0, 179, 0, -179), 222.39, places=1)

    def test_offline_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cache.json"
            with patch("airband.download_csv", side_effect=[AIRPORTS, FREQUENCIES]):
                rows, stamp = airband.load_directory(path=path)
            with patch("airband.download_csv", side_effect=AssertionError("unexpected download")):
                self.assertEqual(airband.load_directory(path=path), (rows, stamp))
            with patch("airband.download_csv", side_effect=OSError("offline")):
                with self.assertRaises(OSError):
                    airband.load_directory(refresh=True, path=path)
            self.assertEqual(airband.load_directory(path=path), (rows, stamp))

    def test_gps_fix(self):
        with patch("airband.socket.create_connection") as connect:
            sock = connect.return_value.__enter__.return_value
            sock.recv.side_effect = [
                b'{"class":"TPV","mode":1}\n{"class":"TPV","mode":3,"lat":43.',
                b'6,"lon":-79.6}\n',
            ]
            self.assertEqual(airband.gps_fix(), (43.6, -79.6))
            connect.assert_called_once_with(("127.0.0.1", 2947), timeout=3)

    def test_gps_failure(self):
        with patch("airband.socket.create_connection", side_effect=OSError("offline")):
            with self.assertRaises(RuntimeError):
                airband.gps_fix()

    def test_demo(self):
        self.assertEqual(len(airband.demo_channels(0, 0, 100)), 5)
        self.assertEqual(airband.demo_channels(0, 0, 1), [])


if __name__ == "__main__":
    unittest.main()
