import base64
import io
import json
import re
import unittest
from unittest.mock import MagicMock
from urllib.error import HTTPError

import aircraft_photo as photo


def response_sequence(*values):
    fetch=MagicMock()
    fetch.return_value.__enter__.return_value.read.side_effect=values
    return fetch


class PhotoTests(unittest.TestCase):
    def test_safe_urls_and_detection(self):
        self.assertTrue(photo.safe_url("https://img.plnspttrs.net/a.jpg",("plnspttrs.net",)))
        for url in ("http://img.plnspttrs.net/a","https://plnspttrs.net.evil.test/a",
                    "https://user@plnspttrs.net/a","https://plnspttrs.net:444/a",
                    "https://plnspttrs.net/a\n","file:///tmp/a"):
            self.assertFalse(photo.safe_url(url,("plnspttrs.net",)))
        self.assertEqual(photo.terminal_mode({"TERM":"xterm-kitty"}),"kitty")
        self.assertEqual(photo.terminal_mode({"TERM":"foot"}),"sixel")
        self.assertIsNone(photo.terminal_mode({"TERM":"xterm-256color","VTE_VERSION":"7800"}))
        self.assertIsNone(photo.terminal_mode({"TERM":"xterm-kitty","TMUX":"1"}))

    def test_missing_and_no_consent(self):
        fetch=response_sequence(b'{"photos":[]}')
        result,status,_=photo.lookup("abc123",False,fetch=fetch)
        self.assertIsNone(result)
        self.assertIn("N enables",status)
        self.assertEqual(fetch.call_count,1)
        result,status,_=photo.lookup("invalid",True,fetch=fetch)
        self.assertIsNone(result)
        self.assertEqual(fetch.call_count,1)

    def test_rate_limit(self):
        fetch=MagicMock(side_effect=HTTPError(photo.PLANES,429,"rate limited",{},None))
        result,status,backoff=photo.lookup("abc123",False,fetch=fetch)
        self.assertIsNone(result)
        self.assertIn("429",status)
        self.assertEqual(backoff,{"Planespotters":60})


@unittest.skipUnless(photo.available(),"Pillow not installed")
class PixelTests(unittest.TestCase):
    def image_bytes(self):
        from PIL import Image
        buf=io.BytesIO()
        Image.new("RGB",(200,100),(120,40,30)).save(buf,format="PNG")
        return buf.getvalue()

    def test_planespotters_preferred_with_credit(self):
        item={"photographer":"Example Author","link":"https://www.planespotters.net/photo/1/example",
              "thumbnail":{"src":"https://img.plnspttrs.net/small.jpg"},
              "thumbnail_large":{"src":"https://img.plnspttrs.net/large.jpg"}}
        fetch=response_sequence(json.dumps({"photos":[item]}).encode(),self.image_bytes())
        result,status,_=photo.lookup("abc123",True,fetch=fetch)
        self.assertEqual(result["source"],"Planespotters.net")
        self.assertEqual(result["credit"],"Example Author")
        self.assertEqual(result["link"],item["link"])
        self.assertEqual(fetch.call_count,2)
        self.assertEqual(fetch.call_args[0][0].full_url,item["thumbnail_large"]["src"])

    def test_hexdb_fallback_and_credentials(self):
        metadata={"hex":"ABC123","images":{"thumbnail":"https://hexdb.io/static/thumb.jpg","photographer":"Example"}}
        fetch=response_sequence(b'{"photos":[]}',json.dumps(metadata).encode(),self.image_bytes())
        result,status,_=photo.lookup("abc123",True,key="test-key",fetch=fetch)
        self.assertEqual(result["source"],"HexDB")
        self.assertEqual(result["credit"],"Example")
        calls=[c.args[0] for c in fetch.call_args_list]
        self.assertEqual(len(calls),3)
        self.assertIsNone(calls[0].get_header("X-api-key"))
        self.assertEqual(calls[1].get_header("X-api-key"),"test-key")
        self.assertIsNone(calls[2].get_header("X-api-key"))

    def test_pixels_and_protocol_cleanup(self):
        image=photo.decoded_image(self.image_bytes())
        img=photo.fit(image,10,4,(8,16))
        self.assertEqual(img.size,(80,40))
        raw=photo.kitty_bytes(img,(8,16))
        self.assertIn(b"a=T,f=100",raw)
        self.assertIn(b"c=10,r=3",raw)
        chunks=re.findall(rb"\x1b_G[^;]*;([A-Za-z0-9+/=]*)\x1b\\",raw)
        self.assertTrue(base64.b64decode(b"".join(chunks)).startswith(b"\x89PNG\r\n\x1a\n"))
        sixel=photo.sixel_bytes(img)
        self.assertTrue(sixel.startswith(b'\x1bP0;0;0q"1;1;80;40'))
        self.assertTrue(sixel.endswith(b"\x1b\\"))
        self.assertIn(str(photo.IMAGE_ID).encode(),photo.delete_kitty())
        self.assertEqual(photo.position_bytes(b"image",9,3,(0,0)),b"\x1b[10;4Himage\x1b[1;1H")


if __name__=="__main__":
    unittest.main()
