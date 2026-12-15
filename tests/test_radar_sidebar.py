import curses
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import adsb_radar
import aircraft_info
from royal_sdr import App, DEFAULTS


class RadarSidebarTests(unittest.TestCase):
    def test_sidebar_render_and_selection(self):
        app=App.__new__(App)
        app.cfg=dict(DEFAULTS,radar_aircraft_list=True,radar_trails=True)
        app.s=SimpleNamespace(getmaxyx=lambda:(24,78))
        app.header=Mock(); app.hint=Mock(); app.put=Mock(); app.save=Mock()
        app.radar_view=True; app.radar_pending=False
        app.radar_center=(43.68,-79.63); app.radar_range=50; app.radar_label="CYYZ"
        app.radar_selected=None; app.colors={}
        app.air_info=aircraft_info.Enrichment()
        app.radar_history=Mock()
        app.radar_history.points.return_value=[]
        app.radar_snapshot=lambda:adsb_radar.recent_aircraft([
            dict(hex="a",flight="AAA",seen=2,lat=43.7,lon=-79.7),
            dict(hex="b",flight="BBB",seen=.1),
            dict(hex="c",flight="CCC",seen=1,lat=45,lon=-79.7)])
        app.radar_page()
        self.assertEqual(app.radar_selected,"b")
        self.assertFalse(app.radar_history.points.called)
        sidebar=[call.args[2] for call in app.put.call_args_list
                 if call.args[1]==3 and call.args[0] in (10,12,14)]
        self.assertEqual([line.split()[0] for line in sidebar],["BBB","CCC","AAA"])
        self.assertTrue(sidebar[0].endswith("-"))
        self.assertTrue(sidebar[2].endswith("+"))
        app.adsb_key(curses.KEY_DOWN)
        self.assertEqual(app.radar_selected,"c")
        app.adsb_key(curses.KEY_DOWN)
        app.radar_page()
        self.assertEqual(app.radar_selected,"a")
        app.radar_history.points.assert_called_once_with("a")
        app.adsb_key("t")
        self.assertFalse(app.cfg["radar_aircraft_list"])
        app.save.assert_called_once()
        app.put.reset_mock()
        app.radar_page()
        self.assertFalse(any("TRACKED" in str(call.args[2]) for call in app.put.call_args_list))

if __name__=="__main__":
    unittest.main()
