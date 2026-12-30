"""Offline field checks. No engine, original media or emulator needed."""
import csv
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import field
from tools.field.compare import COLUMNS, EVENTS, compare, expand, failures


def exact_trace(reference):
    """Use ROM coordinates as a perfect synthetic HD trace with dialogue cut."""
    scenes = {}
    for pc, (actors, labels) in EVENTS.items():
        rom = reference["scenes"][pc]
        paths = {uid: expand(rom["tracks"][uid]) for uid in actors}
        camera = expand(rom["camera"])
        tracks = {uid: {"points": [[0, *path[0][1:3], 0]]} for uid, path in rom["tracks"].items()}
        first = rom["windows"][0][0]
        for t, face in rom.get("turns", []):
            uid = "T3181B8"
            tracks[uid]["points"].extend([[t - first + i, *paths[uid][t], face] for i in (0, 4)])
        frames, lines = {}, {}
        for (_, line), (a, b) in zip(labels, rom["windows"]):
            for n in range(a, b + 1):
                row = {uid: {"xy": list(series[n]), "state": "idle", "frame": 0, "flip": False}
                       for uid, series in paths.items() if n in series}
                frames[str(len(frames))] = {"actors": row, "camera": camera[n],
                                            "pivot": [0, 0], "pitch": 1}
            lines[line] = len(frames)
        scenes[pc] = {"tracks": tracks, "frames": frames, "lines": lines}
    return {"format": 1, "scenes": scenes}


class FieldTests(unittest.TestCase):
    def setUp(self):
        self.rom = field.load(field.REFERENCE)
        self.live = exact_trace(self.rom)
        self.gate = self.live["scenes"]["318168"]

    def test_exact_motion_and_timings(self):
        result = compare(self.rom, self.live)
        self.assertFalse(failures(result, strict=True))
        self.assertEqual(len(result["legs"]), 6)
        gate, road, bridge, south, turn2, turn3 = result["legs"]
        self.assertEqual([leg["actors"]["T3181B8"]["hd_motion"][0] - 1
                          for leg in (gate, road, bridge, south)], [43, 4, 3, 3])
        self.assertEqual(road["actors"]["T3181B8"]["paired"], 453)
        self.assertEqual(turn2["actors"]["D014"]["hd_motion"], [23, 102])
        self.assertEqual(turn3["actors"]["D017"]["hd_motion"], [57, 104])
        self.assertEqual(result["turns"]["sfc_executed"],
                         [[8115, "N"], [8155, "E"], [8195, "E"], [8245, "E"]])

    def test_no_independent_realign_or_missing_data(self):
        actor = "T3181B8"
        self.gate["frames"]["44"]["actors"][actor]["xy"][1] -= 1
        result = compare(self.rom, self.live)
        self.assertIn("gate T3181B8 timing", failures(result))
        self.assertEqual(result["legs"][0]["actors"][actor]["first_diff"], 44)
        del self.gate["frames"]["65"]["actors"][actor]
        with self.assertRaisesRegex(ValueError, "interrupted"):
            compare(self.rom, self.live)

    def test_frame_gap_and_nonintegral_reference_fail(self):
        del self.gate["frames"]["144"]
        with self.assertRaisesRegex(ValueError, "contiguous"):
            compare(self.rom, self.live)
        for segment in ([[5, 1, 0], [5, 1, 0]], [[1, 0, 0], [3, 1, 0]]):
            with self.assertRaisesRegex(ValueError, "lossless"):
                expand(segment)

    def test_direction_loss_detected_with_exact_positions(self):
        self.gate["tracks"]["T3181B8"]["points"][1][3] = 0
        self.assertIn("gate T3181B8 direction commands", failures(compare(self.rom, self.live)))

    def test_known_limits_are_local(self):
        self.gate["frames"]["50"]["actors"]["T3181B8"]["xy"][0] += 1
        report = compare(self.rom, self.live)
        self.assertFalse(failures(report))
        self.assertIn("gate T3181B8 position", failures(report, strict=True))
        self.gate["frames"]["300"]["actors"]["T3181B8"]["xy"][1] += 1
        self.assertIn("road T3181B8 position", failures(compare(self.rom, self.live)))

    def test_reprocess_and_protect_earlier_output(self):
        with TemporaryDirectory() as base, redirect_stdout(io.StringIO()):
            trace, target = Path(base) / "input.json", Path(base) / "output with spaces"
            field.save(trace, self.live)
            cmd = ["compare", str(trace), "--out", str(target), "--strict"]
            self.assertEqual(field.main(cmd), 0)
            report = json.loads((target / "report.json").read_text())
            self.assertEqual(report["failures"], [])
            with (target / "frames.csv").open() as stream:
                rows = list(csv.reader(stream))
            self.assertEqual(tuple(rows[0]), COLUMNS)
            self.assertEqual(len(rows), 3783)
            self.assertTrue(all(len(row) == len(COLUMNS) for row in rows))
            with redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit) as refusal:
                field.main(cmd)
            self.assertEqual(refusal.exception.code, 2)
            self.assertIn("new output directory", errors.getvalue())
            self.assertEqual(report, field.load(target / "report.json"))


if __name__ == "__main__":
    unittest.main()
