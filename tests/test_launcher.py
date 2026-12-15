"""Test the launcher without starting a GUI or accessing real SDR hardware."""
import errno
import os
from pathlib import Path
import pty
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class LauncherTests(unittest.TestCase):
    def launch(self, args=(), interactive=True, kitty=True, **overrides):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            # Keep the application path and arguments observable, with fake executables.
            (folder / "launch.sh").write_text((ROOT / "launch.sh").read_text())
            stub = '#!/bin/sh\nprintf "%s\\n" "$0" "$@"\n'
            for name in ["python3"] + (["kitty"] if kitty else []):
                tool = folder / name
                tool.write_text(stub)
                tool.chmod(0o755)
            (folder / "dirname").symlink_to(shutil.which("dirname"))
            env = { "PATH": str(folder),
                    "HOME": tmp, "DISPLAY": ":99", "TERM": "xterm-256color" }
            env.update(overrides)
            command = [shutil.which("bash"), str(folder / "launch.sh"), *args]
            if interactive:
                master, slave = pty.openpty()
                try:
                    proc = subprocess.Popen(command, stdin=slave, stdout=slave,
                                            stderr=subprocess.PIPE, env=env)
                    os.close(slave)
                    slave = None
                    chunks = []
                    while True:
                        try:
                            chunk = os.read(master, 4096)
                        except OSError as exc:
                            if exc.errno != errno.EIO:
                                raise
                            break
                        if not chunk:
                            break
                        chunks.append(chunk)
                    _, err = proc.communicate(timeout=5)
                    self.assertEqual(proc.returncode, 0, err.decode())
                    lines = b"".join(chunks).decode().splitlines()
                finally:
                    os.close(master)
                    if slave is not None:
                        os.close(slave)
            else:
                proc = subprocess.run(command, env=env, capture_output=True,
                                      text=True, check=True, timeout=5)
                lines = proc.stdout.splitlines()
            return [Path(lines[0]).name] + lines[1:]

    def test_desktop_uses_kitty_and_forwards_arguments(self):
        lines = self.launch(("--demo",))
        self.assertEqual(lines[:2], ["kitty", "python3"])
        self.assertTrue(lines[2].endswith("/royal_sdr.py"))
        self.assertEqual(lines[3:], ["--demo"])

    def test_no_nested_kitty(self):
        self.assertEqual(self.launch(KITTY_WINDOW_ID="1")[0], "python3")
        self.assertEqual(self.launch(TERM="xterm-kitty")[0], "python3")

    def test_current_terminal_fallbacks(self):
        for env in ({"DISPLAY": ""}, {"SSH_CONNECTION": "remote"},
                    {"SSH_TTY": "/dev/pts/0"}, {"TMUX": "session"},
                    {"STY": "session"}, {"ROYAL_SDR_TERMINAL": "current"}):
            with self.subTest(env=env):
                self.assertEqual(self.launch(**env)[0], "python3")
        self.assertEqual(self.launch(interactive=False)[0], "python3")

    def test_missing_kitty(self):
        self.assertEqual(self.launch(kitty=False)[0], "python3")

    def test_cli_output(self):
        self.assertEqual(self.launch(("--version",))[0], "python3")
        self.assertEqual(self.launch(("--help",))[0], "python3")

    def test_wayland(self):
        self.assertEqual(self.launch(DISPLAY="", WAYLAND_DISPLAY="wayland-0")[0], "kitty")


if __name__ == "__main__":
    unittest.main()
