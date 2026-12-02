"""Exercise the shipped Hall PM callbacks with a simulated GPIO and IRQ."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


TESTS = Path(__file__).resolve().parent
DRIVER = TESTS.parent / "contributions/cover-open-wake/source/tb_cover_wake.c"


@unittest.skipUnless(shutil.which("cc"), "this callback test needs a C compiler")
class CoverPowerManagementTests(unittest.TestCase):
    def test_sleep_edges_and_rollback(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            (work / "linux").mkdir()
            # The harness supplies the kernel interfaces used by the driver.
            for header in re.findall(r"^#include <(linux/[\w/]+\.h)>", DRIVER.read_text(), re.M):
                target = work / header
                target.parent.mkdir(exist_ok=True, parents=True)
                target.touch()
            binary = work / "cover-pm-test"
            subprocess.run(["cc", "-std=gnu11", "-Werror=implicit-function-declaration",
                            "-I", str(work), "-I", str(DRIVER.parent),
                            str(TESTS / "cover_pm_test.c"), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)
