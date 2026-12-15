import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import release_info


class ReleaseInfoTests(unittest.TestCase):
    def test_storage_isolation(self):
        expected = {"main":"royal-sdr", "main-testing":"royal-sdr-main-testing",
                    "kitty-main":"royal-sdr-kitty", "kitty-testing":"royal-sdr-kitty-testing", "testing":"royal-sdr-testing"}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{},clear=True):
            root=Path(tmp)
            self.assertEqual(release_info.namespace(root),"royal-sdr")
            (root/".git").mkdir()
            head=root/".git"/"HEAD"
            for branch,namespace in expected.items():
                with self.subTest(branch=branch):
                    head.write_text("ref: refs/heads/"+branch+"\n")
                    self.assertEqual(release_info.channel(root),branch)
                    self.assertEqual(release_info.namespace(root),namespace)
                    for override,other in expected.items():
                        with patch.dict(os.environ,{"ROYAL_SDR_CHANNEL":override}):
                            self.assertEqual(release_info.namespace(root),other)
            head.write_text("ref: refs/heads/unrecognized\n")
            self.assertEqual(release_info.namespace(root),"royal-sdr")
            with patch.dict(os.environ,{"ROYAL_SDR_CHANNEL":"unrecognized"}):
                self.assertEqual(release_info.namespace(root),"royal-sdr")
            self.assertEqual(len(set(expected.values())),5)


if __name__=="__main__":
    unittest.main()
