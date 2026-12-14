import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import release_info

class ReleaseInfoTests(unittest.TestCase):
    def test_storage_isolation(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{},clear=True):
            root=Path(tmp)
            self.assertEqual(release_info.namespace(root),"royal-sdr")
            (root/".git").mkdir()
            (root/".git"/"HEAD").write_text("ref: refs/heads/testing\n")
            self.assertEqual(release_info.namespace(root),"royal-sdr-testing")
            with patch.dict(os.environ,{"ROYAL_SDR_CHANNEL":"main"}):
                self.assertEqual(release_info.namespace(root),"royal-sdr")
            (root/".git"/"HEAD").write_text("ref: refs/heads/main\n")
            with patch.dict(os.environ,{"ROYAL_SDR_CHANNEL":"testing"}):
                self.assertEqual(release_info.namespace(root),"royal-sdr-testing")
            self.assertEqual(release_info.namespace(root),"royal-sdr")

if __name__=="__main__":
    unittest.main()
