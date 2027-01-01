import hashlib
import io
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
import zipfile

import ai_pad


class PadTest(unittest.TestCase):
    def test_all_archives_and_checkpoints(self):
        folder = ai_pad.PAD / "route"
        data = json.loads((folder / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(data["extended_version"], 3)
        self.assertEqual([row["id"] for row in data["chapters"]], ai_pad.CHAPTERS)
        self.assertEqual(sum(row["commands"] for row in data["chapters"]), 10222)
        previous = ""
        for row in data["chapters"]:
            self.assertEqual(row["previous"], previous)
            previous = row["id"]
            archive = folder / (previous + ".zip")
            self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(), row["sha256"])
            with zipfile.ZipFile(archive) as z:
                self.assertEqual(sorted(z.namelist()), ["chapter-end.json", "checks.json", "commands.json",
                                                        "inspect.json", "timeline.json"])
                self.assertEqual(hashlib.sha256(z.read("chapter-end.json")).hexdigest(), row["save_sha256"])
                for name, count in (("timeline", "steps"), ("commands", "commands"),
                                    ("inspect", "inspections"), ("checks", "steps")):
                    self.assertEqual(len(json.loads(z.read(name + ".json"))), row[count])

    def test_ranges_include_side_stories(self):
        self.assertEqual(ai_pad.chapter_range(start="05", end="07"), ["05", "g1", "06", "g2", "07"])
        self.assertEqual(ai_pad.chapter_range(only="g3"), ["g3"])
        with self.assertRaises(ValueError):
            ai_pad.chapter_range(start="g1", end="05")
        with self.assertRaises(ValueError):
            ai_pad.chapter_range(only="00", start="00")

    def test_archive_cannot_escape(self):
        for name, kind in [("../oops", tarfile.REGTYPE), ("link", tarfile.SYMTYPE)]:
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode="w") as tar:
                row = tarfile.TarInfo(name)
                row.type = kind
                tar.addfile(row)
            with TemporaryDirectory() as tmp:
                with self.assertRaises(ValueError):
                    ai_pad.extract(stream.getvalue(), Path(tmp) / "game")
                self.assertFalse((Path(tmp) / "oops").exists())
