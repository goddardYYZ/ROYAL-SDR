import curses
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import adsb_radar as radar
from royal_sdr import App


class CombinedTableTests(unittest.TestCase):
    def test_all_columns_fit_at_supported_widths(self):
        expected={"ICAO","CALLSIGN","AIRLINE","TYPE","ROUTE",
                  "ALT(ft)","SPD(kt)","LAT","LON","AGE","FIRST SEEN"}
        for width in range(78,241):
            groups=radar.table_columns(width)
            self.assertEqual({name for group in groups for name,_ in group},expected)
            self.assertEqual([name for group in groups for name,_ in group][-2:],["FIRST SEEN","AGE"])
            for group in groups:
                self.assertLessEqual(len(radar.table_line(group)),width-4)
                self.assertLessEqual(len(radar.table_line(group,{name:"X"*200 for name in expected})),width-4)
            self.assertEqual(len(groups),2 if width<106 else 1)

    def test_conditional_distance_columns(self):
        for width in range(78,241):
            for enabled in (False,True):
                groups=radar.table_columns(width,enabled)
                labels={label for group in groups for label,_ in group}
                self.assertEqual("DIST(km)" in labels,enabled)
                self.assertNotIn("TRACK",labels)
                self.assertEqual([label for group in groups for label,_ in group][-2:],["FIRST SEEN","AGE"])
                self.assertEqual(len(groups),2 if width<(115 if enabled else 106) else 1)
                for group in groups:
                    self.assertLessEqual(len(radar.table_line(group)),width-4)
        a=dict(hex="abc123",lat=0,lon=1,seen=2)
        self.assertEqual(radar.table_values(a,{},(0,0))["DIST(km)"],"111.2")
        self.assertNotIn("DIST(km)",radar.table_values(a,{}))
        self.assertEqual(radar.table_values(dict(a,seen_pos=60),{},(0,0))["DIST(km)"],"-")
        self.assertEqual(radar.table_values(dict(a,lat=None),{},(0,0))["DIST(km)"],"-")
        self.assertEqual(radar.table_values(dict(a,lon=0),{},(0,0))["DIST(km)"],"0.0")

    def test_airport_distance_render(self):
        for width in (78,160):
            app=App.__new__(App)
            app.s=SimpleNamespace(getmaxyx=lambda:(24,width))
            app.radar_view=False; app.radar_center=(0,0); app.radar_label="TEST"
            app.radar_selected="abc123"; app.radar_messages=1
            app.header=Mock(); app.hint=Mock(); app.line=Mock(); app.put=Mock()
            app.air_info=Mock(status="Online lookups off")
            app.air_info.details.return_value={}
            app.radar_snapshot=lambda:[dict(hex="abc123",flight="TEST1",lat=0,lon=1,seen=1,signal_age=1)]
            app.adsb()
            text=" ".join(call.args[2] for call in app.put.call_args_list)
            self.assertIn("DIST(km)",text)
            self.assertIn("111.2",text)
            self.assertIn("distance from TEST",text)
            app.radar_center=None
            app.put.reset_mock()
            app.adsb()
            text=" ".join(call.args[2] for call in app.put.call_args_list)
            self.assertNotIn("DIST(km)",text)
            self.assertNotIn("111.2",text)

    def test_values(self):
        a=dict(hex="c01234",flight="ACA123 ",alt_baro=35000,gs=482,
               track=285,lat=43.682,lon=-79.631,signal_age=.2,first_seen_at=1700000000)
        d=dict(flight_number="AC123~",airline="Air Canada",type_code="B789",route="YYZ-YVR")
        vals=radar.table_values(a,d)
        self.assertEqual(vals,{"ICAO":"c01234","CALLSIGN":"ACA123",
                               "AIRLINE":"Air Canada","TYPE":"B789","ROUTE":"YYZ-YVR",
                               "ALT(ft)":"35000","SPD(kt)":"482",
                               "LAT":"43.682","LON":"-79.631","AGE":"0.2s","FIRST SEEN":"14/NOV/2023"})
        vals=radar.table_values(dict(hex="c01234",altitude="ground",speed=0),{})
        self.assertEqual(vals["ALT(ft)"],"ground")
        self.assertEqual(vals["SPD(kt)"],"0")
        self.assertEqual(vals["LAT"],"-")
        self.assertEqual(vals["AGE"],"?")
        self.assertEqual(vals["FIRST SEEN"],"-")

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
                app.air_history=Mock(error="")
                app.air_history.first_seen_dates.return_value={"c01234":1700000000}
                app.radar_snapshot=lambda:[dict(hex="c01234",flight="ACA123",alt_baro=35000,
                    gs=482,track=285,lat=43.682,lon=-79.631,signal_age=.2,last_seen_at=1700086400)]
                app.adsb()
                lines=[call.args[2] for call in app.put.call_args_list]
                combined=" ".join(lines)
                for value in ("12,345","c01234","ACA123","Air Canada","B789","YYZ-YVR",
                              "35000","482","43.682","-79.631","0.2s","FIRST SEEN","14/NOV/2023"):
                    self.assertIn(value,combined)
                self.assertNotIn("AC123~",combined)
                self.assertNotIn("FLIGHT",combined)
                self.assertNotIn("TRACK",combined)
                self.assertNotIn("285",combined)
                rows=[call for call in app.put.call_args_list if len(call.args)==6 and call.args[5]]
                self.assertEqual(len(rows),2 if width==78 else 1)
                self.assertTrue(all(len(call.args[2])<=width-4 for call in rows))
                self.assertTrue(rows[-1].args[2].rstrip().endswith("0.2s"))
                self.assertTrue(rows[-1].args[2].rstrip().endswith("14/NOV/2023   0.2s"))
                self.assertEqual(app.radar_selected,"c01234")


if __name__=="__main__":
    unittest.main()
