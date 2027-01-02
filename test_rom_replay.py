"""Exercise the ROM recorder without a cartridge, emulator or display."""
import argparse
import ctypes as C
import hashlib
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.battle import rom_replay as replay


class ScreenTests(unittest.TestCase):
    def setUp(self):
        self.core = SimpleNamespace(input_tick=1)
        self.screen = replay.Screen(self.core)
        row = b"\x00\xf8" * replay.WIDTH
        self.pixels = C.create_string_buffer((row + b"pad!") * replay.HEIGHT)

    def draw(self):
        self.screen.callback(self.pixels, replay.WIDTH, replay.HEIGHT, replay.WIDTH*2+4)

    def test_copies_rows_before_the_core_reuses_the_buffer(self):
        self.draw()
        self.pixels[0] = b"x"
        self.assertEqual(self.screen.read(), b"\x00\xf8" * (replay.WIDTH * replay.HEIGHT))

    def test_duplicate_boot_callback_cannot_offset_the_recording(self):
        self.draw()
        self.draw()
        with self.assertRaisesRegex(ValueError, "Multiple"):
            self.screen.read()
        self.core.input_tick += 1
        self.draw()
        self.assertEqual(len(self.screen.read()), replay.FRAME_SIZE)
        self.core.input_tick += 1
        with self.assertRaisesRegex(ValueError, "Missing"):
            self.screen.read()

    def test_bad_frame_never_reuses_previous_pixels(self):
        self.draw()
        for pointer, width, height, pitch in [(None, 256, 224, 512), (self.pixels, 256, 224, 511),
                                               (self.pixels, 512, 224, 512), (-1, 256, 224, 512)]:
            self.core.input_tick += 1
            self.screen.callback(pointer, width, height, pitch)
            with self.assertRaisesRegex(ValueError, "Unexpected Snes9x"):
                self.screen.read()


class ComparisonTests(unittest.TestCase):
    def test_reference_does_not_include_translated_text(self):
        replay.verify(2, {"ticks": 668}, {"ticks": 668, "quote": "译文"})
        with self.assertRaisesRegex(ValueError, "03.*poses"):
            replay.verify(3, {"poses": "other"}, {"poses": "expected"})

    def test_compares_displayed_actors_and_current_hp(self):
        pair = [[7, 211, 100, 0], [4, 126, 100, 1]]
        frames = [dict(tick=t, hp=(25, 36), displayed=pair + [None, None], submitted=[None]*4)
                  for t in range(3)]
        report = dict(scene=3, frames=frames, encounter={"fall": 1})
        rows = [[t, pair, [25, 36]] for t in range(2)]
        self.assertEqual(replay.compare(report, rows), dict(compared=2, rom_only=1, differences=[]))
        rows[0][1] = pair[::-1]
        rows[1][2] = [24, 36]
        self.assertEqual([d["tick"] for d in replay.compare(report, rows)["differences"]], [0, 1])
        with self.assertRaisesRegex(ValueError, "duration"):
            replay.compare(report, rows[:1])
        rows[1][0] = 9
        with self.assertRaisesRegex(ValueError, "Nonconsecutive"):
            replay.compare(report, rows)


class CommandTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.out = self.root/"result"
        self.game = self.root/"game"
        ref = self.game/"validation"/"battle"/"routes.json"
        ref.parent.mkdir(parents=True)
        ref.write_text(json.dumps([{"ticks": 2}]*10))
        parser = argparse.ArgumentParser()
        replay.add_parser(parser.add_subparsers())
        self.args = parser.parse_args(["replay", "--source", "source", "--core", "core",
                                       "--out", str(self.out), "--scene", "3", "4", "--no-video"])
        self.args.game = self.game

    @patch.object(replay, "capture")
    def test_preflight_before_loading_rom(self, capture):
        for dest in (self.game/"frames", self.root):
            self.args.out = dest
            with self.assertRaisesRegex(ValueError, "outside"):
                replay.run(self.args)
        self.args.out = self.out
        self.args.frame = [2]
        with self.assertRaisesRegex(ValueError, "frame 0 to 1"):
            replay.run(self.args)
        capture.assert_not_called()
        self.assertFalse(self.out.exists())

    @patch.object(replay, "capture")
    def test_failure_does_not_publish_partial_output(self, capture):
        capture.return_value = {3: {}, 4: {}}
        with self.assertRaises(OSError):
            replay.run(self.args)
        self.assertFalse(self.out.exists())

    @unittest.skipUnless(find_spec("PIL"), "PNG export needs Pillow")
    def test_counted_native_png_and_digest(self):
        from PIL import Image
        pixels = b"\x00\xf8" * (replay.WIDTH * replay.HEIGHT)
        raw = self.root/"source.rgb"
        raw.write_bytes(bytes(replay.FRAME_SIZE) + pixels)
        replay.export(raw, self.out, {}, None, [1])
        self.assertFalse((self.out/"0000.png").exists())
        with Image.open(self.out/"0001.png") as image:
            self.assertEqual(image.size, (256, 224))
            self.assertEqual(image.getpixel((100, 95)), (255, 0, 0))
        digest = hashlib.sha256(raw.read_bytes()).hexdigest()
        self.assertEqual(json.loads((self.out/"replay.json").read_text())["rgb565le_sha256"], digest)


if __name__ == "__main__":
    unittest.main()
