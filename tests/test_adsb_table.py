import curses
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import adsb_radar as radar
from royal_sdr import App


class CombinedTableTests(unittest.TestCase):
    def test_all_columns_fit_at_supported_widths(self):
        expected={"ICAO","CALLSIGN","AIRLINE","TYPE","ROUTE",
                  "ALT(ft)","SPD(kt)","TRACK","LAT","LON","AGE"}
        for width in (78,90,99,100,114,115,120,160,240):
            groups=radar.table_columns(width)
            self.assertEqual({name for group in groups for name,_ in group},expected)
            for group in groups:
                self.assertLessEqual(len(radar.table_line(group)),width-4)
                self.assertLessEqual(len(radar.table_line(group,{name:"X"*200 for name in expected})),width-4)
            self.assertEqual(len(groups),2 if width<100 else 1)

    def test_values(self):
        a=dict(hex="c01234",flight="ACA123 ",alt_baro=35000,gs=482,
               track=285,lat=43.682,lon=-79.631,signal_age=.2)
        d=dict(flight_number="AC123~",airline="Air Canada",type_code="B789",route="YYZ-YVR")
        vals=radar.table_values(a,d)
        self.assertEqual(vals,{"ICAO":"c01234","CALLSIGN":"ACA123",
                               "AIRLINE":"Air Canada","TYPE":"B789","ROUTE":"YYZ-YVR",
                               "ALT(ft)":"35000","SPD(kt)":"482","TRACK":"285",
                               "LAT":"43.682","LON":"-79.631","AGE":"0.2s"})
        vals=radar.table_values(dict(hex="c01234",altitude="ground",speed=0),{})
        self.assertEqual(vals["ALT(ft)"],"ground")
        self.assertEqual(vals["SPD(kt)"],"0")
        self.assertEqual(vals["LAT"],"-")
        self.assertEqual(vals["AGE"],"?")

    def test_actual_table_render(self):
        for width in (78,160):
            with self.subTest(width=width):
                app=App.__new__(App)
                app.s=SimpleNamespace(getmaxyx=lambda:(24,width))
                app.radar_view=False; app.radar_center=None; app.radar_selected="c01234"; app.radar_messages=12345
                app.header=Mock(); app.hint=Mock(); app.line=Mock(); app.put=Mock()
                app.air_info=Mock(status="Online lookups off")
                app.air_info.details.return_value=dict(flight_number="AC123~",airline="Air Canada",
                                                       type_code="B789",route="YYZ-YVR")
                app.radar_snapshot=lambda:[dict(hex="c01234",flight="ACA123",alt_baro=35000,
                    gs=482,track=285,lat=43.682,lon=-79.631,signal_age=.2)]
                app.adsb()
                lines=[call.args[2] for call in app.put.call_args_list]
                combined=" ".join(lines)
                for value in ("12,345","c01234","ACA123","Air Canada","B789","YYZ-YVR",
                              "35000","482","285","43.682","-79.631","0.2s"):
                    self.assertIn(value,combined)
                self.assertNotIn("AC123~",combined)
                self.assertNotIn("FLIGHT",combined)
                rows=[call for call in app.put.call_args_list if len(call.args)==6 and call.args[5]]
                self.assertEqual(len(rows),2 if width==78 else 1)
                self.assertTrue(all(len(call.args[2])<=width-4 for call in rows))
                self.assertEqual(app.radar_selected,"c01234")


if __name__=="__main__":
    unittest.main()
