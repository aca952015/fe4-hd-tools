"""Produce a smaller, offline FE4-HD main bundle from a full backup. No push."""
import argparse
from functools import lru_cache
from pathlib import Path
import os
import subprocess
from tempfile import TemporaryDirectory

MAIN = "refs/heads/main"


def media(path):
    return ((path.startswith(b"hd_data/audio/") and path.endswith(b".ogg"))
            or (path.startswith(b"hd_data/") and path.endswith((b".webp", b".bin"))))


def git(repo, *args, data=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.check_output(["git", "--no-replace-objects", "-C", str(repo), *args],
                                   input=data, env=env)


def files(repo, commit):
    for row in git(repo, "ls-tree", "-r", "-z", commit).split(b"\0")[:-1]:
        attrs, name = row.split(b"\t", 1)
        mode, kind, oid = attrs.split()
        if kind != b"blob":
            raise ValueError("Submodules are not supported")
        yield name, mode, oid


def retired_media(repo, head, order):
    # A blob used as source, a symlink, or in the final tree is always pinned,
    # even if its other occurrences are media under different filenames.
    pinned = {oid for _, _, oid in files(repo, head)}
    candidates = set()
    for commit in order:
        for name, mode, oid in files(repo, commit):
            if mode == b"100644" and media(name):
                candidates.add(oid)
            else:
                pinned.add(oid)
    return candidates - pinned


def rewrite(repo, order, retired):
    def store(kind, body):
        return git(repo, "hash-object", "-w", "-t", kind, "--stdin", data=body).strip()

    @lru_cache(None)
    def tree(oid):
        raw = git(repo, "cat-file", "tree", oid)
        offset = 0
        parts = []
        while offset < len(raw):
            end = raw.index(b"\0", offset) + 1
            entry = raw[offset:end]
            child = raw[end:end + 20].hex().encode()
            offset = end + 20
            if entry.startswith(b"40000 "):
                child = tree(child)
                if not child:
                    continue
            elif child in retired:
                continue
            parts.extend((entry, bytes.fromhex(child.decode())))
        result = b"".join(parts)
        if not result:
            return None
        return oid if raw == result else store("tree", result)

    mapping = {}
    for old in order:
        raw = git(repo, "cat-file", "commit", old)
        header, sep, message = raw.partition(b"\n\n")
        lines = []
        for line in header.split(b"\n"):
            if line.startswith((b"gpgsig ", b"gpgsig-sha256 ", b"mergetag ")):
                raise ValueError("Cannot rewrite signed history")
            if line.startswith(b"tree "):
                root = tree(line[5:]) or store("tree", b"")
                line = b"tree " + root
            elif line.startswith(b"parent "):
                line = b"parent " + mapping[line[7:]]
            lines.append(line)
        new = b"\n".join(lines) + sep + message
        mapping[old] = old if new == raw else store("commit", new)
    if len(set(mapping.values())) != len(order):
        raise ValueError("Rewrite would collapse distinct commits")
    return mapping


def build(backup, dest):
    backup, dest = backup.resolve(strict=True), dest.resolve()
    if not backup.is_file():
        raise ValueError("Input must be a full Git bundle")
    dest.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(dir=dest) as folder:
        repo = Path(folder)
        git(repo, "init", "-q", "--bare", "-b", "main", "--object-format=sha1")
        # Verification against an empty repository rejects incremental bundles.
        git(repo, "bundle", "verify", str(backup))
        git(repo, "fetch", "-q", "--no-tags", str(backup), MAIN + ":" + MAIN)
        head = git(repo, "rev-parse", MAIN).strip()
        order = git(repo, "rev-list", "--reverse", "--topo-order", MAIN).splitlines()
        retired = retired_media(repo, head, order)
        print(f"commits={len(order)} retired={len(retired)}", flush=True)
        mapping = rewrite(repo, order, retired)
        target = mapping[head]
        if git(repo, "rev-parse", head + b"^{tree}") != git(repo, "rev-parse", target + b"^{tree}"):
            raise RuntimeError("Final tree changed")
        for old, new in mapping.items():
            if old == new:
                continue
            expected = [r for r in files(repo, old) if r[2] not in retired]
            if expected != list(files(repo, new)):
                raise RuntimeError(f"Unexpected file change at {old.decode()}")
        git(repo, "update-ref", MAIN, target, head)
        git(repo, "fsck", "--full", "--strict", "--no-dangling")
        git(repo, "bundle", "create", "-q", str(repo / "main.bundle"), MAIN)
        git(repo, "bundle", "verify", str(repo / "main.bundle"))
        (dest / "commits.tsv").write_bytes(b"old\tnew\n" + b"".join(
            a + b"\t" + b + b"\n" for a, b in mapping.items()))
        (dest / "retired.txt").write_bytes(b"".join(oid + b"\n" for oid in sorted(retired)))
        (repo / "main.bundle").rename(dest / "main.bundle")
        print(f"main={target.decode()} bytes={(dest / 'main.bundle').stat().st_size}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path, help="Complete Git bundle containing refs/heads/main")
    parser.add_argument("output", type=Path, help="New output directory outside both repositories")
    args = parser.parse_args()
    try:
        build(args.backup, args.output)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
