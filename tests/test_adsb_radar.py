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

    def test_altitude_colors(self):
        cases=[("ground","alt_ground"),(-100,"alt_low"),(0,"alt_low"),(9999,"alt_low"),
               (10000,"alt_mid"),(19999,"alt_mid"),(20000,"alt_high"),
               (29999,"alt_high"),(30000,"alt_cruise"),(None,"alt_unknown"),
               (float("nan"),"alt_unknown"),(True,"alt_unknown")]
        for raw,expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(radar.altitude_color({"alt_baro":raw}),expected)
        self.assertEqual(radar.altitude_color({"altitude":12000}),"alt_mid")
        self.assertEqual(radar.altitude_color({"alt_baro":None,"altitude":35000}),"alt_cruise")

    def test_callsign_and_label_collisions(self):
        self.assertEqual(radar.callsign({"flight":" ACA123  ","hex":"abc123"}),"ACA123")
        self.assertEqual(radar.callsign({"flight":"   ","hex":"abc123"}),"ABC123")
        self.assertEqual(radar.callsign({"flight":"AB\x1b12"}),"AB12")
        points=[(10,5,"FIRST","alt_low"),(12,5,"SECOND","alt_mid"),
                (2,7,"LEFT","alt_high"),(18,3,"TOP","alt_cruise")]
        labels=radar.label_positions(points,{(2,6)},(1,3,20,9))
        self.assertEqual(labels,[(8,4,"FIRST","alt_low")])
        self.assertEqual(radar.label_positions([(1,4,"EDGE","alt_low")],set(),(1,3,20,9)),
                         [(1,3,"EDGE","alt_low")])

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
