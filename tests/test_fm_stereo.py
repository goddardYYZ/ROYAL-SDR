import array
import json
import unittest
import fm_stereo

class FMTests(unittest.TestCase):
    def test_rds_metadata(self):
        state=fm_stereo.rds_update({}, '{"pi":"0x1234","ps":"ROYAL FM","radiotext":"Test song"}')
        self.assertEqual(state["ps"],"ROYAL FM")
        state=fm_stereo.rds_update(state,json.dumps({"pi":"0x1234","radiotext_plus":{"item_running":True,"item_toggle":1,"tags":[{"content-type":"item.artist","data":"Artist"},{"content-type":"item.title","data":"Song"}]}}))
        self.assertEqual(state["artist"],"Artist")
        self.assertEqual(state["title"],"Song")
        state=fm_stereo.rds_update(state,'{"pi":"0x1234","radiotext":"New song"}')
        self.assertNotIn("title",state)
        state=fm_stereo.rds_update(state,'{"pi":"0x4321","ps":"OTHER"}')
        self.assertNotIn("radiotext",state)
        self.assertEqual(fm_stereo.rds_update(state,"bad"),state)

    def test_mono_mix(self):
        samples=array.array("h",[1000,-1000,32767,32767,-32768,32767])
        self.assertEqual(list(fm_stereo.pcm_mono(samples)),[0,0,32767,32767,-1,-1])

    def test_clean(self):
        self.assertEqual(fm_stereo.clean("Hi\x1b\n"),"Hi")

if __name__=="__main__":
    unittest.main()
