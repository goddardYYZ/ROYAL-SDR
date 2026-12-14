import math
import unittest
import adsb_radar as radar

class RadarTests(unittest.TestCase):
    def test_geometry(self):
        d,b=radar.relative((0,0),(0,1))
        self.assertAlmostEqual(d,111.195,places=2)
        self.assertAlmostEqual(b,90)
        self.assertEqual(radar.plot_cell(50,90,50,20,10),(20,0))
        self.assertEqual(radar.plot_cell(50,0,50,20,10),(0,-10))
        d,b=radar.relative((0,179.9),(0,-179.9))
        self.assertAlmostEqual(d,22.239,places=2)
        self.assertAlmostEqual(b,90)
        self.assertAlmostEqual(radar.relative((90,0),(89,0))[0],111.195,places=2)

    def test_filter(self):
        rows=[dict(hex="a",lat=43.68,lon=-79.63,seen=1,seen_pos=3),
              dict(hex="b",lat=43.7,lon=-79.6,seen=1),
              dict(hex="c",lat=43.68,lon=-79.63,seen=1,seen_pos=65),
              dict(hex="d",lat=43.68,lon=-79.63,seen=61),
              dict(hex="e",lat=49,lon=-79,seen=1),
              dict(hex="f",lat=float("nan"),lon=-79,seen=1),
              dict(hex="g",seen=1),dict(hex="h",lat=43.68,lon=-79.63)]
        visible=radar.visible(rows,(43.68,-79.63),50)
        self.assertEqual([a["hex"] for a in visible],["a","b"])
        self.assertEqual(visible[0]["position_age"],3)
        self.assertEqual(radar.selected_index(visible,"b"),1)
        self.assertEqual(radar.selected_index(visible,"missing"),0)

    def test_symbols_and_rings(self):
        self.assertEqual(radar.heading_symbol(0),"↑")
        self.assertEqual(radar.heading_symbol(90),"→")
        self.assertEqual(radar.heading_symbol(270),"←")
        self.assertEqual(radar.heading_symbol(None),"o")
        cells=radar.ring_cells(20,10)
        self.assertIn((20,0),cells)
        self.assertIn((0,-10),cells)
        self.assertIn((10,0),cells)
        self.assertTrue(all(abs(x)<=20 and abs(y)<=10 for x,y in cells))

if __name__=="__main__":
    unittest.main()
