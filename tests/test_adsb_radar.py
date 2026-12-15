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

    def test_recent_aircraft_signal_order(self):
        aircraft=[dict(hex="c",seen=2,seen_pos=0,lat=43.6,lon=-79.7),
                  dict(hex="a",seen=.1,seen_pos=45,lat=43.6,lon=-79.7),
                  dict(hex="b",seen=.5),dict(hex="d",seen=60),
                  dict(hex="e",seen=-1),dict(hex="f"),dict(hex="g",seen="nan"),
                  dict(hex="a",seen=5),dict(hex="h",seen=.5),None,{}]
        rows=radar.recent_aircraft(aircraft)
        self.assertEqual([a["hex"] for a in rows],["a","b","h","c","f","g"])
        self.assertEqual(rows[0]["signal_age"],.1)
        self.assertEqual(rows[0]["seen_pos"],45)
        self.assertIsNone(rows[-1]["signal_age"])
        self.assertEqual(radar.selected_index(rows,"b"),1)
        updated=radar.recent_aircraft([dict(a,seen=0) if a["hex"]=="c" else a for a in rows])
        self.assertEqual(updated[radar.selected_index(updated,"b")]["hex"],"b")

    def test_sidebar_window_and_bounds(self):
        self.assertEqual(radar.sidebar_window(20,0,6),(0,6))
        self.assertEqual(radar.sidebar_window(20,10,6),(5,11))
        self.assertEqual(radar.sidebar_window(20,19,6),(14,20))
        self.assertEqual(radar.sidebar_window(3,2,6),(0,3))
        self.assertEqual(radar.sidebar_window(0,0,6),(0,0))
        for width in (78,100,160):
            for aircraft_list in (True,False):
                for legend in (True,False):
                    left,right=radar.map_bounds(width,aircraft_list,legend)
                    self.assertGreaterEqual(right-left,25)
                    if aircraft_list: self.assertGreater(left,24)
                    if legend: self.assertLess(right,width-26)

    def test_priority_aircraft_fresh_distance_and_altitude(self):
        rows=radar.recent_aircraft([
            dict(hex="near",seen=9.9,lat=0,lon=.01,alt_baro=5000),
            dict(hex="far",seen=.1,lat=0,lon=.2,alt_baro=1000),
            dict(hex="ground",seen=4,lat=0,lon=.1,alt_baro="ground"),
            dict(hex="unknown",seen=.01),
            dict(hex="stale_pos",seen=2,seen_pos=61,lat=0,lon=0,altitude=3000),
            dict(hex="old_near",seen=10,lat=0,lon=0,alt_baro=0),
            dict(hex="old_far",seen=20,lat=0,lon=.3,alt_baro=0),
            dict(hex="unknown_age",alt_baro=0)])
        ids=lambda aircraft:[a["hex"] for a in aircraft]
        self.assertEqual(ids(radar.priority_aircraft(rows,(0,0))),
                         ["near","ground","far","stale_pos","unknown","old_near","old_far","unknown_age"])
        self.assertEqual(ids(radar.priority_aircraft(rows)),
                         ["ground","far","stale_pos","near","unknown","old_near","old_far","unknown_age"])
        # Sub-second message age fluctuations do not reshuffle fresh aircraft.
        changed=[dict(a,signal_age=.5) if a["hex"] in ("near","far") else a for a in rows]
        self.assertEqual(ids(radar.priority_aircraft(changed,(0,0))),ids(radar.priority_aircraft(rows,(0,0))))
        ties=[dict(hex="b",signal_age=.1,altitude=2000),dict(hex="a",signal_age=9,altitude=2000)]
        self.assertEqual(ids(radar.priority_aircraft(ties)),["a","b"])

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

    def test_trail_history_sampling_and_expiry(self):
        history=radar.TrailHistory(seconds=20,interval=3)
        aircraft=dict(hex="ABC123",lat=43.6,lon=-79.7,seen_pos=0,alt_baro=8000)
        history.update([aircraft],100)
        history.update([dict(aircraft,lon=-79.69)],101)
        history.update([aircraft],104)
        history.update([dict(aircraft,lon=-79.69,alt_baro=11000)],105)
        points=history.points("abc123")
        self.assertEqual(len(points),2)
        self.assertEqual(points[0],(100,43.6,-79.7,"alt_low"))
        self.assertEqual(points[1],(105,43.6,-79.69,"alt_mid"))
        history.update([dict(aircraft,lon=-79.68,seen_pos=12)],110)
        history.update([dict(aircraft,lon=-79.68)],111,snapshot_age=60)
        history.update([dict(aircraft,lon=-79.68,seen_pos=60)],111)
        self.assertEqual(len(history.points("ABC123")),2)
        history.prune(121)
        self.assertEqual(len(history.points("abc123")),1)
        history.prune(126)
        self.assertFalse(history.tracks)

    def test_trail_history_bounds_and_clear(self):
        history=radar.TrailHistory(max_points=2,max_aircraft=2,interval=1)
        a=dict(hex="a",lat=0,lon=0,seen=0)
        for i in range(3):
            history.update([dict(a,lon=i*.001)],100+i)
        self.assertEqual(len(history.points("a")),2)
        history.update([dict(a,hex="b"),dict(a,hex="c")],104)
        self.assertFalse(history.points("a"))
        self.assertEqual(len(history.tracks),2)
        history.clear()
        self.assertFalse(history.tracks)

    def test_trail_rendering_and_gaps(self):
        center=(0,0)
        p=[(0,0,-.04,"alt_low"),(10,0,.04,"alt_mid")]
        connected=radar.trail_cells(p,center,10,20,10)
        self.assertIn((0,0),connected)
        self.assertEqual(connected[(0,0)],"alt_mid")
        # No interpolation across stale gaps or physically implausible jumps.
        self.assertNotIn((0,0),radar.trail_cells([p[0],(100,*p[1][1:])],center,10,20,10))
        self.assertNotIn((0,0),radar.trail_cells([p[0],(1,*p[1][1:])],center,10,20,10))
        # An outside-range point breaks the trail.
        self.assertNotIn((0,0),radar.trail_cells([p[0],(30,0,.2,"alt_mid"),(50,*p[1][1:])],center,10,20,10))
        self.assertTrue(all(abs(x)<=20 and abs(y)<=10 for x,y in connected))
        zoomed=radar.trail_cells(p,center,50,20,10)
        self.assertLess(len(zoomed),len(connected))
        recentered=radar.trail_cells(p,(0,1),10,20,10)
        self.assertFalse(recentered)

    def test_demo_destination(self):
        target=radar.destination((43.68,-79.63),90,10)
        d,b=radar.relative((43.68,-79.63),target)
        self.assertAlmostEqual(d,10,places=5)
        self.assertAlmostEqual(b,90,places=5)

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
