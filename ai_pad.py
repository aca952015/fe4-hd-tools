"""Replay the archived revision-3 controller route, in an isolated game project."""
import argparse
import io
from pathlib import Path
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory

import qa_runtime as qa

PAD = qa.ROOT / "tools/ai_pad"
CHAPTERS = "00 01 02 03 04 05 g1 06 g2 07 g3 08 09 10 11".split()
# Object IDs of the route's client. Tree IDs survive media-only history rewrites.
TREES = {"src": "3fea35570399eb242504767e9a3ef3fdfde1d5a1",
         "scenes": "ea1fc0318fd06c52e6ea967e9ffa444cbcc4508e",
         "content": "27a1920b759a7546d825a5ae12a80666425f55f3"}
FILES = {"project.godot": "8909758ae2c4867bbd68e6d0d599d3932f169f46",
         "default_bus_layout.tres": "f6bef4c7fb0e66567e3f76d1e33f78ebada9d1a5"}


def read_object(game, *cmd):
    try:
        return subprocess.check_output(["git", "--no-replace-objects", "-C", str(game), *cmd],
                                       stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as exc:
        raise ValueError("Missing revision-3 client. Use a full fe4-hd Git checkout with main history.") from exc


def extract(archive, folder):
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tar:
        for item in tar:
            if item.isdir():
                continue
            path = (folder / item.name).resolve()
            if not item.isfile() or not path.is_relative_to(folder.resolve()):
                raise ValueError(f"Unexpected Git archive member: {item.name}")
            path.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(item) as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst)


def prepare(game, dest):
    game = game.resolve()
    if not (game / "hd_data/audio/voice_mapping.json").is_file() or not (game / ".git").exists():
        raise ValueError("Expected a full FE4-HD checkout with audio assets")
    dest.mkdir(parents=True, exist_ok=False)
    for folder, tree in TREES.items():
        extract(read_object(game, "archive", "--format=tar", tree), dest / folder)
    for name, oid in FILES.items():
        (dest / name).write_bytes(read_object(game, "cat-file", "blob", oid))
    # Only the audio index reader needs the newer cast-variant schema.
    voice = Path("src/campaign/voice_bank.gd")
    shutil.copyfile(game / voice, dest / voice)
    try:
        (dest / "hd_data").symlink_to(game / "hd_data", target_is_directory=True)
    except OSError:  # Windows without permission to create symlinks
        shutil.copytree(game / "hd_data", dest / "hd_data")
    shutil.copytree(PAD, dest / "tools/ai_pad")


def chapter_range(only=None, start=None, end=None):
    if only and (start or end):
        raise ValueError("--only cannot be combined with --from or --to")
    first = CHAPTERS.index(only or start or CHAPTERS[0])
    last = CHAPTERS.index(only or end or CHAPTERS[-1])
    if first > last:
        raise ValueError("End chapter precedes start chapter")
    return CHAPTERS[first:last+1]


def run(args):
    selected = chapter_range(args.only, args.start, args.end)
    chapter = [f"--from={selected[0]}", f"--to={selected[-1]}"]
    if args.route:
        chapter.append(f"--route={args.route.resolve(strict=True)}")
    if args.trace:
        chapter.append("--trace")
    with TemporaryDirectory(prefix="fe4-pad-") as tmp:
        project = Path(tmp) / "game"
        prepare(args.game, project)
        script = "res://tools/ai_pad/run.gd"
        if args.command == "play":
            options = [f"--tempo={args.tempo}", *chapter]
            if args.silent:
                options.append("--silent")
            if args.clean:
                options.append("--clean")
            subprocess.run([qa.binary(args.godot), "--path", str(project), "--script", script,
                            "--", *options], check=True, cwd=tmp, env=qa.environment(tmp))
            return
        if args.smoke:
            script = "res://tools/ai_pad/tests/test_ai_pad.gd"
        log = qa.check(args.godot, project, script,
                       rf"PAD_PASS chapters={len(selected)} actions=[1-9]\d* .*",
                       ["--check", *chapter], timeout=1800)
        done = [line.split()[1] for line in log.splitlines() if line.startswith("PAD_OK ")]
        if done != selected:
            raise RuntimeError(f"Missing or out-of-order chapter result: {done}")
        if args.smoke:
            qa.report(log, 0, r"AI_PAD_TEST checks=[1-9]\d* failures=0")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--game", type=Path, default=qa.DEFAULT_GAME)
    sub = ap.add_subparsers(required=True, dest="command")
    check = sub.add_parser("check", help="Replay and compare all chapter-end saves")
    play = sub.add_parser("play", help="Open the game window and display inputs")
    for parser in (check, play):
        parser.add_argument("--godot", default="godot")
        parser.add_argument("--only", choices=CHAPTERS)
        parser.add_argument("--from", choices=CHAPTERS, dest="start")
        parser.add_argument("--to", choices=CHAPTERS, dest="end")
        parser.add_argument("--route", type=Path, help="Custom revision-3 route directory")
        parser.add_argument("--trace", action="store_true")
    check.add_argument("--smoke", action="store_true", help="Prologue only, with controller diagnostics")
    play.add_argument("--clean", action="store_true", help="Hide controller overlay")
    play.add_argument("--silent", action="store_true")
    play.add_argument("--tempo", type=float, default=1.0)
    args = ap.parse_args()
    if args.command == "check" and args.smoke:
        if args.only not in (None, "00") or args.start or args.end:
            ap.error("--smoke only supports chapter 00")
        args.only = "00"
    if args.command == "play" and not 0.5 <= args.tempo <= 2:
        ap.error("--tempo must be between 0.5 and 2")
    try:
        run(args)
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError, tarfile.TarError) as error:
        ap.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
