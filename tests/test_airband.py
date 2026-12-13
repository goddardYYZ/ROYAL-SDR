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

    def test_wifi_access_points(self):
        scan = "\n".join(["00:11:22:33:44:55:25", "00:11:22:33:44:55:90",
                          "10:11:22:33:44:55:60", "02:11:22:33:44:55:100",
                          "01:11:22:33:44:55:99", "invalid"])
        self.assertEqual(airband.wifi_access_points(scan),
                         [{"macAddress": "00:11:22:33:44:55"},
                          {"macAddress": "10:11:22:33:44:55"}])

    def test_gps_preferred(self):
        with patch("airband.gps_fix", return_value=(43.6, -79.6)), \
             patch("airband.wifi_fix") as wifi:
            self.assertEqual(airband.automatic_fix(allow_wifi=True), ((43.6, -79.6), "GPS"))
            wifi.assert_not_called()

    def test_wifi_fallback_and_consent(self):
        with patch("airband.gps_fix", side_effect=RuntimeError("No GPS")) as gps, \
             patch("airband.wifi_fix", return_value=((43.6, -79.6), 150)) as wifi:
            with self.assertRaises(RuntimeError):
                airband.automatic_fix()
            with self.assertRaises(RuntimeError):
                airband.automatic_fix(wifi_only=True)
            wifi.assert_not_called()
            self.assertEqual(airband.automatic_fix(allow_wifi=True),
                             ((43.6, -79.6), "Wi-Fi (~150 m)"))
            gps.reset_mock()
            self.assertEqual(airband.automatic_fix(allow_wifi=True, wifi_only=True),
                             ((43.6, -79.6), "Wi-Fi (~150 m)"))
            gps.assert_not_called()

    def test_wifi_request_and_coarse_rejection(self):
        import json
        from types import SimpleNamespace
        scan = SimpleNamespace(stdout="00:11:22:33:44:55:90\n10:11:22:33:44:55:60\n")
        with patch("airband.shutil.which", return_value="/usr/bin/nmcli"), \
             patch("airband.subprocess.run", return_value=scan), \
             patch("airband.urlopen") as open_url:
            response = open_url.return_value.__enter__.return_value
            response.read.return_value = b'{"location":{"lat":43.6,"lng":-79.6},"accuracy":150}'
            self.assertEqual(airband.wifi_fix(), ((43.6, -79.6), 150))
            request = open_url.call_args[0][0]
            payload = json.loads(request.data)
            self.assertEqual(request.full_url, airband.WIFI_URL)
            self.assertFalse(payload["considerIp"])
            self.assertFalse(payload["fallbacks"]["ipf"])
            self.assertEqual(len(payload["wifiAccessPoints"]), 2)
            response.read.return_value = b'{"location":{"lat":43.6,"lng":-79.6},"accuracy":150,"fallback":"ipf"}'
            with self.assertRaises(RuntimeError):
                airband.wifi_fix()
            response.read.return_value = b'{"location":{"lat":43.6,"lng":-79.6},"accuracy":25000}'
            with self.assertRaises(RuntimeError):
                airband.wifi_fix()

    def test_wifi_no_networks_no_request(self):
        from types import SimpleNamespace
        with patch("airband.shutil.which", return_value="/usr/bin/nmcli"), \
             patch("airband.subprocess.run", return_value=SimpleNamespace(stdout="")), \
             patch("airband.urlopen") as open_url:
            with self.assertRaises(RuntimeError):
                airband.wifi_fix()
            open_url.assert_not_called()

    def test_demo(self):
        self.assertEqual(len(airband.demo_channels(0, 0, 100)), 5)
        self.assertEqual(airband.demo_channels(0, 0, 1), [])


if __name__ == "__main__":
    unittest.main()
