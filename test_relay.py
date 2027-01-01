from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import qa_runtime as qa
from relay import verify_render


class RelayTest(unittest.TestCase):
    def test_gate(self):
        marker = "RELAY cases=16672 failures=0"
        self.assertEqual(qa.report(marker, 0, marker), marker)
        for log in ("", marker + "\n" + marker, "SCRIPT ERROR: bad\n" + marker,
                    marker.replace("16672", "1"), marker.replace("=0", "=1")):
            with self.assertRaises(RuntimeError):
                qa.report(log, 0, marker)
        with self.assertRaises(RuntimeError):
            qa.report(marker, 1, marker)

    def test_sequence(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            for file in ["anchors.tsv", "sequence.tsv"]:
                (path / file).write_text("frame\tcut\n0\tA\n1\tAa\n")
            for file in ["0000.jpg", "0001.jpg"]:
                (path / file).write_bytes(b"frame")
            log = "CONTACT a active=guard\nCONTACT b active=receive\nRELAY_RENDER frames=2 shots=2"
            verify_render(path, log, "guard receive", True)
            with self.assertRaises(RuntimeError):
                verify_render(path, log, "guard counter", True)
            (path / "0001.jpg").rename(path / "0002.jpg")
            with self.assertRaises(RuntimeError):
                verify_render(path, log, "guard receive", True)
            (path / "anchors.tsv").write_text("frame\tcut\n1\tA\n")
            with self.assertRaisesRegex(RuntimeError, "timeline"):
                verify_render(path, log, "guard receive", True)
