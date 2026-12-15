"""Embedded preview layout, selection, consent and render lifecycle."""
import queue
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import adsb_radar
import aircraft_info
import aircraft_photo
from royal_sdr import App, DEFAULTS


class PreviewTests(unittest.TestCase):
    def app(self):
        app=App.__new__(App)
        app.cfg=dict(DEFAULTS)
        app.page='adsb'; app.demo=False
        app.s=Mock()
        app.s.getmaxyx.return_value=(40,120)
        app.s.getyx.return_value=(38,60)
        app.put=Mock(); app.header=Mock(); app.hint=Mock(); app.line=Mock()
        app.flash=Mock()
        app.b=SimpleNamespace(mode='adsb',error='')
        app.air_info=aircraft_info.Enrichment()
        app.air_info_online=False
        app.photo_preview_on=False; app.photo_target=None; app.photo_since=0
        app.photo_attempted=False; app.photo_current=None; app.photo_result=None
        app.photo_token=0; app.photo_queue=queue.Queue(); app.photo_pending=False
        app.photo_backoff={}; app.photo_next=0; app.photo_frame=None; app.photo_painted=None
        app.photo_status=''; app.photo_mode='kitty'; app.photo_consent=False; app.photo_hex=False
        app.radar_view=False; app.radar_pending=False
        app.radar_center=(43.68,-79.63); app.radar_range=50; app.radar_label='CYYZ'
        app.radar_selected=None; app.radar_messages=42; app.colors={}
        app.radar_history=Mock(); app.radar_history.points.return_value=[]
        app.radar_snapshot=lambda:adsb_radar.recent_aircraft([
            dict(hex='abc123',flight='ONE',seen=.1,lat=43.7,lon=-79.7),
            dict(hex='abc124',flight='TWO',seen=2,lat=43.8,lon=-79.7)])
        app.photo_fetch=Mock()
        return app

    def test_regions_stay_out_of_footers_and_legend(self):
        for radar in (False,True):
            for legend in (False,True):
                for sidebar in (False,True):
                    self.assertIsNone(aircraft_photo.preview_region(24,78,radar,legend,sidebar))
                    for h,w in ((30,78),(35,100),(40,120),(60,200)):
                        region=aircraft_photo.preview_region(h,w,radar,legend,sidebar)
                        if not region: continue
                        top,x,cols,rows=region
                        self.assertGreaterEqual(top,19 if radar and legend else 9 if radar else 16)
                        self.assertLessEqual(top+3+rows,h-7 if radar else h-5)
                        self.assertLessEqual(x+cols,w-3)
                        if radar and sidebar:
                            left=adsb_radar.map_bounds(w,True,legend)[0]
                            self.assertGreaterEqual(x-3-left,20)
        self.assertIsNotNone(aircraft_photo.preview_region(40,120,True,True,True))

    def test_default_off_and_consent(self):
        app=self.app()
        self.assertIsNone(app.photo_region(False))
        app.photo_choose_provider=Mock(return_value=False)
        app.photo_preview_toggle()
        self.assertFalse(app.photo_preview_on)
        app.photo_choose_provider.return_value=True
        app.photo_preview_toggle()
        self.assertTrue(app.photo_preview_on)
        app.photo_preview_toggle()
        self.assertFalse(app.photo_preview_on)

    def test_table_and_map_use_same_photo_and_do_not_overlap(self):
        app=self.app(); app.photo_preview_on=True
        app.adsb()
        self.assertIsNone(app.photo_target)
        self.assertEqual(app.photo_current['hex'],'abc123')
        top,x,cols,rows=app.photo_region(False)
        # Fill the available table with enough aircraft to exercise scrolling.
        app.radar_snapshot=lambda:adsb_radar.recent_aircraft([
            dict(hex='abc%03x'%i,flight='TEST%d'%i,seen=.1+i/10,lat=43.7,lon=-79.7)
            for i in range(30)])
        app.radar_selected='abc000'; app.adsb()
        app.photo_result={'image':object(),'source':'Planespotters.net','credit':'Author','link':'https://example.test/'}
        app.photo_attempted=True
        app.put.reset_mock()
        app.adsb()
        self.assertEqual(app.photo_target[1:],(top+3,x,cols,rows))
        for call in app.put.call_args_list:
            y,col=call.args[:2]
            if col==3 and y>=11 and y<35:
                self.assertLess(y,top)
        photo=app.photo_result
        app.radar_view=True; app.cfg['radar_aircraft_list']=True
        app.put.reset_mock(); app.radar_page()
        rt,rx,rc,rr=app.photo_region(True)
        self.assertEqual(app.photo_target,(photo,rt+3,rx,rc,rr))
        self.assertIs(app.photo_result,photo)
        # All writes in the reserved image rectangle are prohibited.
        for call in app.put.call_args_list:
            y,col=call.args[:2]
            self.assertFalse(rt+3<=y<rt+3+rr and rx<=col<rx+rc)

    def test_debounce_and_stale_result(self):
        app=self.app(); app.photo_preview_on=True
        region=app.photo_region(False)
        a,b=app.radar_snapshot()
        with patch('royal_sdr.time.monotonic',return_value=10):
            app.photo_preview(region,a)
        app.photo_fetch.assert_not_called()
        with patch('royal_sdr.time.monotonic',return_value=10.7):
            app.photo_preview(region,a)
        app.photo_fetch.assert_called_once()
        old_token=app.photo_token
        app.photo_pending=True
        with patch('royal_sdr.time.monotonic',return_value=11):
            app.photo_preview(region,b)
        self.assertIsNone(app.photo_result)
        app.photo_queue.put((old_token,{'image':'wrong aircraft'},'old',{}))
        app.photo_update()
        self.assertIsNone(app.photo_result)
        self.assertFalse(app.photo_pending)
        app.photo_queue.put((app.photo_token,{'image':'right aircraft'},'new',{}))
        app.photo_update()
        self.assertEqual(app.photo_result['image'],'right aircraft')

    def test_render_once_and_clear_when_hidden(self):
        app=self.app()
        app.photo_target=({'image':object()},22,80,30,7)
        with patch('aircraft_photo.render',return_value=b'pixels') as render, patch('aircraft_photo.write') as write:
            target=app.photo_preview_before_refresh()
            app.photo_preview_after_refresh(target)
            render.assert_called_once()
            self.assertEqual(app.photo_painted,'kitty')
            self.assertIsNone(app.photo_preview_before_refresh())
            app.photo_target=None
            self.assertIsNone(app.photo_preview_before_refresh())
            self.assertIsNone(app.photo_painted)
            self.assertEqual(write.call_args.args[0],aircraft_photo.delete_kitty())


if __name__=='__main__':
    unittest.main()
