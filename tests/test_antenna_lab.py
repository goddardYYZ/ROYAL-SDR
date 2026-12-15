import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import antenna_lab as lab


class AntennaLabTests(unittest.TestCase):
    def test_range_and_bins(self):
        self.assertEqual(lab.scan_range(100_000_000, 101_000_000, 50_000),
                         (100_000_000, 101_000_000, 50_000))
        for args in ((1, 100_000_000, 1000), (100_000_000, 100_001_000, 1000),
                     (24_000_000, 1200_000_000, 1000), (24_000_000, 1767_000_000, 100_000)):
            with self.assertRaises(ValueError): lab.scan_range(*args)
        with tempfile.TemporaryDirectory() as directory:
            f=Path(directory)/'sweep.csv'
            f.write_text('2026-12-15,12:00:00,100000000,100003000,1000,10,-50,nan,-60,-10\n'
                         '2026-12-15,12:00:00,100002000,100004000,1000,10,-40,-55\n'
                         'bad,row\n')
            self.assertEqual(lab.rtl_bins(f,100_000_000,100_004_000),
                             {100_000_000:-50,100_002_000:-50,100_003_000:-55})

    def test_median_and_grid(self):
        self.assertEqual(lab.combine([{1:-40,2:-30},{1:-90,2:-20},{1:-42,2:-31}]),
                         [[1,-42],[2,-30]])
        with self.assertRaises(ValueError): lab.combine([{1:1,2:2},{1:1,3:3},{1:1,2:2}])
        self.assertEqual(len(lab.demo_sweep(88_000_000,108_000_000,100_000,0)),200)

    def test_profiles_and_compatibility(self):
        p=lab.profile('rx',[[100,-50],[200,-40]],{'gain':20},'dipole')
        q=lab.profile('rx',[[100,-49],[200,-42]],{'gain':20},'whip')
        self.assertTrue(lab.compatible(p,q))
        self.assertFalse(lab.compatible(p,dict(q,settings={'gain':30})))
        self.assertFalse(lab.compatible(p,dict(q,points=[[100,-30],[201,-20]])))
        self.assertFalse(lab.valid_profile(dict(p,points=[[100,math.nan],[200,0]])))
        rows,lo,hi=lab.plot_rows(p,q,18,4)
        self.assertEqual(len(rows),4); self.assertEqual(len(rows[0]),18)
        self.assertEqual((lo,hi),(-50,-40))
        with tempfile.TemporaryDirectory() as directory:
            d=Path(directory)
            lab.save_profile(p,d)
            lab.save_profile(q,d)
            (d/'bad.json').write_text('broken!')
            self.assertEqual({x['name'] for x in lab.load_profiles(d)},{'dipole','whip'})
            f=lab.export_profile(p,d)
            self.assertIn('relative_rtl_power_db',f.read_text())

    def test_s1p_matching(self):
        best,band,zeros=lab.match_summary(lab.demo_s11())
        self.assertEqual(best[0],145_250_000)
        self.assertIn(145_250_000,zeros)
        with tempfile.TemporaryDirectory() as directory:
            f=Path(directory)/'test.s1p'
            f.write_text('! comment\n# MHz S RI R 50\n144 0.4 -0.1\n145 0.1 0\n146 0.2 0.1\n147 0.5 0.1\n')
            pts=lab.read_s1p(f)
            best,band,zeros=lab.match_summary(pts)
            self.assertEqual(best[0],145_000_000)
            self.assertAlmostEqual(best[1],1.1/.9)
            self.assertAlmostEqual(best[2],20)
            self.assertAlmostEqual(best[3],50*1.1/.9)
            self.assertEqual(best[4],0)
            self.assertEqual(band,(145_000_000,146_000_000,False,False))
            self.assertEqual(zeros,[145_000_000])
            for header, data in [('GHz S MA R 50','0.145 .1 0\n0.146 .2 90'),
                                 ('kHz S DB R 50','145000 -20 0\n146000 -13.9794000867 90')]:
                f.write_text('# '+header+'\n'+data)
                pts=lab.read_s1p(f)
                self.assertEqual(pts[0][0],145_000_000)
                self.assertAlmostEqual(pts[0][1],1.1/.9)
            for data in ('# MHz S RI R 75\n145 .1 0\n146 .2 0',
                         '# MHz S RI R 50\n145 1 0\n146 .2 0',
                         '# MHz S RI R 50\n145 .1 0\n145 .2 0',
                         '# MHz S RI R 50\n145 .1 0\n146 nan 0'):
                f.write_text(data)
                with self.assertRaises(ValueError): lab.read_s1p(f)

    def test_demo_ui_workflow(self):
        a=SimpleNamespace(demo=True,cfg={'device':0,'ppm':0},b=Mock(),prompt=Mock(return_value='Dipole'))
        page=lab.Lab(a)
        page.start()
        for _ in range(3):
            page.started-=1
            page.update()
        self.assertFalse(page.busy)
        self.assertEqual(page.current['kind'],'rx')
        page.key('n'); self.assertEqual(len(page.demo_profiles),1)
        page.start()
        for _ in range(3):
            page.started-=1
            page.update()
        page.key('c'); page.key('\n')
        self.assertEqual(page.reference['name'],'Dipole')
        previous=page.current
        page.start(); page.key(' ')
        self.assertFalse(page.busy)
        self.assertIs(page.current,previous)
        with patch.object(lab,'storage',side_effect=AssertionError('demo writes disk')):
            page.key('e'); page.key('i')
            self.assertEqual(page.current['kind'],'s11')
            page.key('l')
        a.b.spawn.assert_not_called()

    def test_real_scan_invocation_failure_and_cleanup(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(lab.shutil,'which',return_value='/bin/rtl_power'):
            b=Mock(); b.dir=Path(directory)
            a=SimpleNamespace(demo=False,cfg={'device':2,'ppm':4},b=b)
            page=lab.Lab(a); page.start()
            args=b.spawn.call_args.args[0]
            self.assertIn('-g',args); self.assertEqual(args[args.index('-g')+1],'20.0')
            self.assertEqual(args[args.index('-d')+1],'2')
            self.assertEqual(args[args.index('-p')+1],'4')
            b.spawn.return_value.poll.return_value=1
            b.spawn.return_value.returncode=1
            b.tail.return_value='No RTL-SDR devices'
            page.update()
            self.assertFalse(page.busy)
            self.assertIn('No RTL-SDR devices',page.status)
            b.stop.assert_called()


if __name__=='__main__':
    unittest.main()
