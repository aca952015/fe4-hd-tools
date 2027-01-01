import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import voice


class VoiceTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.metadata = self.root / voice.INDEX
        self.first = "voice/ch01/line.ogg"
        self.alt = "voice/ch01/line__sub_50.ogg"
        self.bank = self.root / voice.AUDIO
        (self.bank / "voice/ch01").mkdir(parents=True)
        (self.root / "content").mkdir()
        (self.root / voice.CREDITS).write_text("{}")
        for name in (self.first, self.alt):
            (self.bank / name).write_bytes(b"OggS" + name.encode())
        item = lambda name: dict(file=name, bytes=len(name)+4)
        story = {**item(self.first), "cast_variants": {"50": item(self.alt)}}
        total = len(self.first) + len(self.alt) + 8
        self.data = dict(schema_version=1, format="ogg_vorbis", story={"line": story},
                         unit_select={}, castle_sortie={}, battle_cutin={},
                         summary=dict(total_voice_ogg=2, total_bytes=total, cast_variant_files=1,
                                      story_lines=1, unit_select_barks=0, castle_sortie_barks=0,
                                      battle_cutin_barks=0, by_dir={"ch01": 2}))
        self.metadata.write_text(json.dumps(self.data))

    def test_inventory_and_unique_keys(self):
        kinds, manifest = voice.catalogue(self.root)
        self.assertEqual(kinds, {self.first: "story", self.alt: "story"})
        self.assertEqual(len(manifest), 4)
        self.metadata.write_text('{"story": {}, "story": {}}')
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            voice.catalogue(self.root)

    def test_malformed_or_escaping_entries(self):
        for key in ("voice/ch01/../line.ogg", self.alt, "voice/ch01/line.wav", "/etc/passwd"):
            self.data["story"]["line"]["file"] = key
            self.metadata.write_text(json.dumps(self.data))
            with self.assertRaises(ValueError):
                voice.catalogue(self.root)

    def test_orphan_corruption_and_totals(self):
        extra = self.bank / "voice/ch01/other.ogg"
        extra.write_bytes(b"OggS")
        with self.assertRaisesRegex(ValueError, "inventory"):
            voice.catalogue(self.root)
        extra.unlink()
        self.data["summary"]["by_dir"]["ch01"] -= 1
        self.metadata.write_text(json.dumps(self.data))
        with self.assertRaisesRegex(ValueError, "summary"):
            voice.catalogue(self.root)
        (self.bank / self.alt).write_bytes(b"OggS")
        with self.assertRaisesRegex(ValueError, "size"):
            voice.catalogue(self.root)

    def test_jobs_check_only_approved_changes(self):
        _, before = voice.catalogue(self.root)
        a, b = voice.AUDIO + self.first, voice.AUDIO + self.alt
        jobs = {"fix": [{"file": a, "sha256": before[a]}], "review": [{"file": b, "sha256": before[b]}]}
        new = hashlib.sha256(b"revision").hexdigest()
        after = {**before, a: new, voice.INDEX: new}
        self.assertEqual(voice.diff(before, after), {a, voice.INDEX})
        self.assertEqual(voice.job_keys(jobs, after, before), [self.first, self.alt])
        for wrong in (before, {**after, b: new}, {**after, voice.CREDITS: new},
                      {**after, voice.AUDIO + "voice/ch01/new.ogg": new}):
            with self.assertRaises(ValueError):
                voice.job_keys(jobs, wrong, before)
        with self.assertRaises(ValueError):
            voice.job_keys(jobs, after, {**before, a: new})
        with self.assertRaises(ValueError):
            voice.diff({"unrelated": "wrong"}, after)

    def test_never_overwrite(self):
        with self.assertRaises(FileExistsError):
            voice.write(self.metadata, {})
        self.assertEqual(voice.read(self.metadata), self.data)
