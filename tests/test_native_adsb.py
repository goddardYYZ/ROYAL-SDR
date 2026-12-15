"""Keep the native ADS-B UI independent of Kitty's photo feature."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class NativeADSBTests(unittest.TestCase):
    def test_no_aircraft_photo_module(self):
        self.assertFalse((ROOT / 'aircraft_photo.py').exists(),
                         'Aircraft photo viewer belongs to the Kitty branches.')

    def test_no_photo_dependencies_in_native_runtime(self):
        # Inspect imports without requiring hardware or optional GUI packages.
        for path in ROOT.glob('*.py'):
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [entry.name for entry in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or '']
                else:
                    continue
                for name in names:
                    self.assertNotIn(name.split('.')[0], ('aircraft_photo', 'PIL'),
                                     f'{path.name} imports a Kitty-only photo dependency')

    def test_no_kitty_photo_routes_or_controls(self):
        tree = ast.parse((ROOT / 'royal_sdr.py').read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                self.assertFalse(node.name.startswith('photo_'),
                                 f'Kitty photo handler in native build: {node.name}')
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                self.assertNotEqual(node.value, 'airphoto',
                                    'Native build must not route to the aircraft photo screen.')


if __name__ == '__main__':
    unittest.main()
