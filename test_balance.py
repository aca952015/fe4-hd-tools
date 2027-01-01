import argparse
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import balance


def result(status, turn, losses=()):
    return {"status": status, "turn": turn, "orders": [["", -1, "end", "", -1]],
            "deaths": list(losses), "withdraw": []}


class BalanceTest(unittest.TestCase):
    def test_isolated_user_files(self):
        roots = []

        def godot(command, **kwargs):
            path = Path(command[-1])
            roots.append(path.parent)
            self.assertEqual(path.parent, Path(kwargs["env"]["HOME"]))
            self.assertNotEqual(kwargs["env"]["HOME"], os.environ.get("HOME"))
            self.assertEqual(json.loads(path.read_text())["id"], 4)
            page = result("lost", 6)
            return CompletedProcess(command, 0, "BALANCE " + json.dumps([page]))

        with patch("balance.subprocess.run", side_effect=godot):
            pages = balance.simulate(Path("game"), "godot", {"id": 4, "chapters": 2})
        self.assertEqual(pages[0]["status"], "lost")
        self.assertFalse(roots[0].exists())

    def test_archived_route_selects_recorded_revision(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "validation/extended/rev3"
            folder.mkdir(parents=True)
            for name in ("ch00", "ch01"):
                (folder / (name + ".json")).write_text("[]")
            with patch("balance.simulate", side_effect=RuntimeError("pause")) as run:
                with self.assertRaisesRegex(RuntimeError, "pause"):
                    balance.check(root, "godot")
                self.assertEqual(run.call_args.args[2]["mode"], "rev3")

    def test_missing_chapter_and_engine_diagnostics(self):
        payload = "BALANCE " + json.dumps([result("won", 18)])
        for output in [payload, "SCRIPT ERROR: failed\n" + payload, "", payload + "\n" + payload]:
            with self.subTest(output=output), patch("balance.subprocess.run",
                                                    return_value=CompletedProcess([], 0, output)):
                with self.assertRaises(RuntimeError):
                    balance.simulate(Path("game"), "godot", {"id": 4, "chapters": 2})

    def test_changed_result_rejected(self):
        record = {"mode": "extended", "id": 1, "pages": [result("won", 15)]}
        with patch("balance.simulate", return_value=[result("won", 16)]):
            with self.assertRaisesRegex(ValueError, "differs"):
                balance.replay(Path("game"), "godot", record)

    def test_denominators_and_limits(self):
        trials = [{"chapters": 2, "pages": pages} for pages in [
            [result("won", 18), result("won", 32)],
            [result("won", 16, [7]), result("playing", 52)],
            [result("lost", 5)],
        ]]
        output = io.StringIO()
        with redirect_stdout(output):
            balance.report(trials)
        self.assertIn("starts=3 won=2 lost=1 limit=0 no_losses=1 median_turns=17", output.getvalue())
        self.assertIn("starts=2 won=1 lost=0 limit=1", output.getvalue())
        self.assertIn("both=1/3 median_total=50", output.getvalue())

    def test_journal_never_overwrites(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            game = root / "game"
            game.mkdir()
            existing = root / "record.json"
            existing.write_text("untouched")
            for dest in [existing, game / "record.json"]:
                with self.assertRaises(ValueError):
                    balance.run_batch(argparse.Namespace(out=dest), game)
            self.assertEqual(existing.read_text(), "untouched")


if __name__ == "__main__":
    unittest.main()
