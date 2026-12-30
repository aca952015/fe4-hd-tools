"""Packaging and fixture checks that need neither Godot nor original assets."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

import battle


class ProjectTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.game = self.base/"game"
        self.dest = self.base/"test project"
        for filename in ("src/campaign/battle_scene.gd", "content/fe4.prologue.json",
                         "hd_data/battle/motion.bin", "hd_data/battle/motion.json",
                         "tests/test_saga.gd", "validation/battle/rom.json",
                         "validation/battle/camera_controls.json", "tools/battle/outdated.gd",
                         "scenes/main.tscn", "hd_data/audio/bgm/unused"):
            path = self.game/filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("original")
        (self.game/"project.godot").write_text(
            '[application]\nconfig/name="Game"\nrun/main_scene="res://scenes/main.tscn"\n')

    def test_stages_own_tools_without_writing_through(self):
        battle.prepare(self.game, self.dest)
        project = (self.dest/"project.godot").read_text()
        self.assertIn("res://tools/battle/preview.tscn", project)
        self.assertIn('config/name="FE4-HD Battle Tools"', project)
        self.assertFalse((self.dest/"tools/battle/outdated.gd").exists())
        self.assertFalse((self.dest/"tools/field").exists())
        self.assertFalse((self.dest/"hd_data/audio/bgm").exists())
        for path in ("tools/battle/observe.c", "tests/test_camera_matrix.gd",
                     "validation/battle/camera_controls.json"):
            self.assertEqual((self.dest/path).read_bytes(), (battle.ROOT/path).read_bytes())
        (self.dest/"hd_data/battle/motion.bin").write_bytes(b"test")
        self.assertEqual((self.game/"hd_data/battle/motion.bin").read_text(), "original")
        with self.assertRaises(FileExistsError):
            battle.prepare(self.game, self.dest)
        self.assertEqual((self.dest/"hd_data/battle/motion.bin").read_bytes(), b"test")

    def test_rejects_nested_or_incomplete_project(self):
        for dest in (self.game/"child", battle.ROOT/"tools"/"child"):
            with self.assertRaises(ValueError):
                battle.prepare(self.game, dest)
        (self.game/"hd_data/battle/motion.bin").unlink()
        with self.assertRaisesRegex(ValueError, "motion.bin"):
            battle.prepare(self.game, self.dest)
        self.assertFalse(self.dest.exists())

    @patch("battle.subprocess.run")
    def test_camera_success_cannot_mask_broken_viewer(self, run):
        run.side_effect = [
            battle.subprocess.CompletedProcess([], 0, "CAMERA_CONTROLS conditions=48 frames=15009 failures=0"),
            battle.subprocess.CompletedProcess([], 0, "SCRIPT ERROR: invalid portrait\nVIEWER_REPLAYS 56 22442 digest"),
        ]
        with patch("builtins.print"), self.assertRaisesRegex(RuntimeError, "verify_viewer"):
            battle.check(self.game, "custom-godot")
        command = run.call_args_list[-1].args[0]
        self.assertEqual(command[0], "custom-godot")
        self.assertIn(battle.VIEWER, command)

    def test_reference(self):
        prefix = battle.ROOT/"validation/battle/camera_controls"
        meta = json.loads(prefix.with_suffix(".json").read_text())
        raw = zlib.decompress(prefix.with_suffix(".bin").read_bytes())
        self.assertEqual(hashlib.sha256(raw).hexdigest(), meta["references"])
        rows = json.loads(raw)
        self.assertEqual(len(rows), meta["cases"])
        self.assertEqual(len({r[0] for r in rows}), 48)
        self.assertEqual(sum(r[3] for r in rows), meta["native"])
        self.assertEqual(meta["failed"], 0)


if __name__ == "__main__":
    unittest.main()
