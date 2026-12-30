"""Run the actual release timer code, including its event listeners, against a synthetic world."""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from propstudio.examples import drawers
from propstudio.java import sources
from studio_common.jdk import find_jdk21


def check(code):
    jdk = find_jdk21()
    if not jdk:
        raise unittest.SkipTest("Requires JDK 21")
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "MotionTimers.java"
        path.write_text(re.sub(r"^import net\..*?;$", "", code, flags=re.M), "utf-8")
        fixture = Path(__file__).with_name("DeadlineCheck.java").resolve()
        for tool, args in [
            ("javac", ["-encoding", "UTF-8", "-d", temp, str(fixture), str(path)]),
            ("java", ["-ea", "-cp", temp, "check.DeadlineCheck"]),
        ]:
            proc = subprocess.run(
                [str(jdk / "bin" / tool), *args],
                cwd=temp,
                timeout=30,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if proc.returncode:
                raise AssertionError(proc.stderr)
        return proc.stdout


class DeadlineTest(unittest.TestCase):
    def test_chunk_transitions(self):
        files = sources(drawers().compile(), "check", "embedded")
        result = check(files["src/main/java/check/MotionTimers.java"].decode())
        self.assertIn("deferred=4096 ticks=1200 probes=38400", result)
