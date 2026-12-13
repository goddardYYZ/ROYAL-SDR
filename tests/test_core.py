import tempfile
import unittest
from pathlib import Path
from royal_sdr import frequency, find_peaks, parse_sweep

class CoreTests(unittest.TestCase):
    def test_frequency(self):
        self.assertEqual(frequency("99.9 MHz"), 99900000)
        self.assertEqual(frequency("680 kHz"), 680000)
        self.assertEqual(frequency("121.5"), 121500000)
        for value in ("nan", "0", "2000 MHz"):
            with self.assertRaises(ValueError):
                frequency(value)

    def test_peaks(self):
        floor, peaks = find_peaks([(1,-50),(2,-50),(3,-20),(4,-50),(5,-50)])
        self.assertEqual(floor, -50)
        self.assertEqual(peaks, [(3,-20,30)])

    def test_sweep(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scan.csv"
            path.write_text("2026-12-13,12:00:00,100000,103000,1000,10,-50,-20,-50\n")
            self.assertEqual(parse_sweep(path), [(100000,-50),(101000,-20),(102000,-50)])

if __name__ == "__main__":
    unittest.main()
