"""The launcher rejects incomplete checks, even on a successful Godot exit."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import portraits

ROW = ("PORTRAITS main=688 side=48 aliases=58 actors=569 classes=73 speakers=198 sha256="
       + "a"*64 + " failures=0")


class PortraitTests(unittest.TestCase):
    def test_report(self):
        self.assertEqual(portraits.checked_output("Godot\n"+ROW+"\n", 0), ROW)
        for log, code in ((ROW, 1), ("", 0), (ROW+"\n"+ROW, 0), ("SCRIPT ERROR: bug\n"+ROW, 0),
                          ("PORTRAIT_ERROR bad\n"+ROW, 0), (ROW[:-1]+"2", 0),
                          (ROW.replace("a"*64, "short"), 0), (ROW.replace("main=688", "main=0"), 0)):
            with self.subTest(log=log, code=code), self.assertRaises(RuntimeError):
                portraits.checked_output(log, code)

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.game = self.root / "game"
        (self.game / "hd_data/portraits").mkdir(parents=True)
        (self.game / "project.godot").touch()
        (self.game / "hd_data/portraits/portraits.json").touch()

    @patch("portraits.measure")
    @patch("portraits.shutil.which", return_value="godot")
    def test_checks_each_pack_against_source(self, _which, measure):
        paths = [self.root / "first.zip", self.root / "second release.pck"]
        for p in paths:
            p.touch()
        measure.side_effect = [ROW, ROW, ROW.replace("a"*64, "b"*64)]
        with self.assertRaisesRegex(RuntimeError, "second release.pck"):
            portraits.check(self.game, paths, "godot")
        self.assertEqual([c.args[1:] for c in measure.call_args_list],
                         [(self.game.resolve(), False), (paths[0].resolve(), True), (paths[1].resolve(), True)])

    @patch("portraits.measure")
    def test_validates_inputs_before_launch(self, measure):
        for path in (self.root / "missing.zip", self.game / "project.godot"):
            with self.assertRaises(ValueError):
                portraits.check(self.game, [path], "godot")
        with self.assertRaises(ValueError):
            portraits.check(self.root, [], "godot")
        measure.assert_not_called()


if __name__ == "__main__":
    unittest.main()
