"""A hosted administrator must be refused. Never relax the desktop boundary."""
import ctypes
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parent / "fixed_job"
sys.path.insert(0, str(ROOT))
import desktop_cli
import fixed


class AdminRefusal(unittest.TestCase):
    def test_fixed(self):
        with self.assertRaisesRegex(ValueError, "^ELEVATED$"):
            fixed.executor_id()

    def test_commands(self):
        with self.assertRaisesRegex(ValueError, "^ELEVATED$"):
            desktop_cli.config(ROOT, "test", "test")


if __name__ == "__main__":
    if ctypes.windll.shell32.IsUserAnAdmin():
        print("Administrator runner: refusal tests only. Limited-user execution needs a separate run.")
        unittest.main(verbosity=2)
    else:
        subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", str(ROOT)], check=True)
