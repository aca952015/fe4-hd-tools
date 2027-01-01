"""Offline media rewrite should keep source, merges, metadata and the live tree."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import history


class HistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "game"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main", "--object-format=sha1")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args):
        return history.git(self.repo, *args).strip()

    def commit(self, title, files):
        for key, value in files.items():
            path = self.repo / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value)
        self.git("add", ".")
        self.git("commit", "-q", "-m", title)
        return self.git("rev-parse", "HEAD")

    def test_bundle(self):
        old = self.commit("first", {"hd_data/audio/voice/old.ogg": b"old",
                                    "hd_data/a.webp": b"pinned", "hd_data/m.bin": b"model",
                                    "hd_data/shared.webp": b"text", "source.gd": b"program",
                                    "hd_data/readme.json": b"{}", "docs/old.webp": b"doc"})
        self.git("switch", "-q", "-c", "branch")
        self.commit("side", {"src/shared.gd": b"text"})
        self.git("switch", "-q", "main")
        self.commit("second", {"hd_data/audio/voice/old.ogg": b"now",
                               "hd_data/m.bin": b"mesh", "hd_data/a.webp": b"new",
                               "hd_data/shared.webp": b"newer", "hd_data/other.webp": b"pinned",
                               "source.gd": b"new program", "hd_data/readme.json": b"[]"})
        self.git("merge", "-q", "--no-ff", "branch", "-m", "keep merge")
        before = self.git("show-ref")
        archive = self.root / "all.bundle"
        self.git("bundle", "create", "-q", str(archive), "--branches")
        result = self.root / "out"
        history.build(archive, result)
        self.assertEqual(self.git("show-ref"), before)
        self.assertEqual(len((result / "retired.txt").read_text().splitlines()), 2)
        mapping = dict(line.split() for line in (result / "commits.tsv").read_bytes().splitlines()[1:])
        self.assertEqual(len(mapping), 4)
        new = self.root / "copy"
        new.mkdir()
        history.git(new, "init", "-q", "--bare", "-b", "main", "--object-format=sha1")
        history.git(new, "fetch", "-q", str(result / "main.bundle"), "refs/heads/main:refs/heads/main")
        self.assertEqual(self.git("rev-parse", "HEAD^{tree}"), history.git(new, "rev-parse", "HEAD^{tree}").strip())
        self.assertEqual(history.git(new, "branch", "--format=%(refname:short)").strip(), b"main")
        self.assertEqual(history.git(new, "rev-list", "--count", "--merges", "main").strip(), b"1")
        old_paths = {path for path, *_ in history.files(new, mapping[old])}
        self.assertEqual(old_paths, {b"hd_data/a.webp", b"hd_data/shared.webp", b"source.gd",
                                     b"hd_data/readme.json", b"docs/old.webp"})
        for a, b in mapping.items():
            fmt = "--format=%an %ae %at %cn %ce %ct %B"
            self.assertEqual(self.git("show", "-s", fmt, a), history.git(new, "show", "-s", fmt, b).strip())
        with self.assertRaises(FileExistsError):
            history.build(archive, result)

    def test_boundaries(self):
        for key in (b"hd_data/audio/voice/a.ogg", b"hd_data/battle/motion.bin", b"hd_data/pics/a.webp"):
            self.assertTrue(history.media(key))
        for key in (b"src/hd_data/a.webp", b"hd_data/audio/mapping.json", b"docs/example.ogg",
                    b"validation/battle/test.bin", b"hd_data/audio/a.ogg.gd"):
            self.assertFalse(history.media(key))
