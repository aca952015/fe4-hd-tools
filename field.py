"""Run the prologue field comparisons against a local FE4-HD checkout."""
import argparse
from importlib.util import find_spec
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from tools.field.compare import compare, failures, summarize

ROOT = Path(__file__).resolve().parent
REFERENCE = ROOT / "validation/field/prologue.json"


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
                    encoding="utf-8")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def capture(game, godot, dest, video_mode, script="capture"):
    if not (game / "tests/campaign_input.gd").is_file() or not (game / "project.godot").is_file():
        raise ValueError(f"Missing FE4-HD project at {game}. Use --game with a complete fe4-hd main checkout.")
    flags = ["--windowed", "--resolution", "1280x720", "--disable-vsync"] if video_mode else ["--headless"]
    command = [godot, "--path", str(game), *flags, "--fixed-fps", "60", "--audio-driver", "Dummy",
               "--quit-after", "6000", "--script", str(ROOT / "tools/field" / (script + ".gd"))]
    # Godot must neither load existing preferences nor write to a player's saves.
    with TemporaryDirectory() as home:
        env = os.environ.copy()
        for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                    "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
            env[key] = home
        env.update(FE4_FIELD_OUT=str(dest), FE4_FIELD_VIDEO=video_mode)
        run = subprocess.run(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             env=env, timeout=600)
    print(run.stdout, end="")
    done = any(line.startswith("FIELD_" + script.upper() + " ") and line.endswith(" failures=0")
               for line in run.stdout.splitlines())
    if run.returncode or "ERROR:" in run.stdout or not done:
        raise RuntimeError(f"Godot {script} failed or timed out")


def run(args, scratch):
    game = args.game.resolve()
    ref = load(args.reference)
    if args.out:
        out = args.out.resolve()
        if args.out.is_symlink() or out.exists() or out == game or game in out.parents:
            raise ValueError("Choose a new output directory outside the game checkout.")
    if args.video:
        encoder = shutil.which(args.ffmpeg)
        if not encoder:
            raise ValueError("FFmpeg not found. Set --ffmpeg to a build with libx264.")
        encoder = str(Path(encoder).resolve())
        if args.command == "record" and find_spec("PIL") is None:
            raise ValueError("Install Pillow for the video labels: python3 -m pip install 'Pillow>=9.1'")
    if args.command == "record":
        from tools.field.original import record
        spans = []
        if args.video:
            (scratch / "sfc").mkdir()
            spans = [(a - 12, b + 24) for scene in ref["scenes"].values() for a, b in scene["windows"]]
        measured = record(game, args.rom, args.core, scratch / "sfc" if args.video else None, spans)
        if measured["rom"] != ref["rom"] or measured["scenes"] != ref["scenes"]:
            raise ValueError("Fresh SFC timing or motion differs from the reference. Check the ROM and core.")
        save(scratch / "reference.json", measured)
        print("SFC motion and turns reproduced. Core SHA-256:", measured["core"], flush=True)
        ref = measured
    if args.command == "compare":
        live = load(args.trace)
    else:
        capture(game, args.godot, scratch, args.command if args.video else "")
        live = load(scratch / "hd.json")
    report = compare(ref, live, scratch / "frames.csv" if args.out else None)
    summarize(report)
    problems = failures(report, args.strict)
    report.update(strict=args.strict, failures=problems, rom=ref["rom"], core=ref["core"])
    if args.out:
        save(scratch / "report.json", report)
        if args.command == "preview":
            from tools.field.movie import write_preview
            capture(game, args.godot, scratch, "preview", "preview")
            write_preview(scratch, report, encoder)
        elif args.video:
            from tools.field.movie import write_movie
            write_movie(scratch, report, encoder, ref, live)
        skip = ("clips",) if args.keep_frames else ("clips", "hd", "sfc")
        shutil.copytree(scratch, out, ignore=shutil.ignore_patterns(*skip))
        print("Results:", out)
    if problems:
        print("Outside limits:", ", ".join(problems))
        return 1
    print("Strict motion check passed." if args.strict else "Within 0e9d875 motion limits.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, default=ROOT.parent / "fe4-hd")
    parser.set_defaults(video=False, keep_frames=False, reference=REFERENCE)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="measure HD against the shipped SFC reference")
    record = commands.add_parser("record", help="measure both games and optionally make a video")
    preview = commands.add_parser("preview", help="HD deployment, reinforcements and recovery movie")
    preview.set_defaults(video=True)
    offline = commands.add_parser("compare", help="reprocess an hd.json without running either game")
    for cmd in (check, record, preview, offline):
        cmd.add_argument("--strict", action="store_true", help="fail on any paired position or timing error")
        if cmd in (check, offline):
            cmd.add_argument("--out", type=Path, help="new directory for the report and per-frame CSV")
            cmd.add_argument("--reference", type=Path, default=REFERENCE)
        else:
            cmd.add_argument("out", type=Path)
            cmd.add_argument("--keep-frames", action="store_true", help="retain local frames when rendering")
            cmd.add_argument("--ffmpeg", default="ffmpeg")
        if cmd is not offline:
            cmd.add_argument("--godot", default="godot")
    record.add_argument("--rom", type=Path, required=True)
    record.add_argument("--core", type=Path, required=True, help="local Snes9x libretro library")
    record.add_argument("--video", action="store_true", help="render a silent 60 fps side-by-side MP4")
    offline.add_argument("trace", type=Path)
    args = parser.parse_args(argv)
    if args.keep_frames and not args.video:
        parser.error("--keep-frames requires --video")
    try:
        with TemporaryDirectory() as folder:
            return run(args, Path(folder).resolve())
    except (OSError, ValueError, KeyError, TypeError, IndexError, ImportError,
            subprocess.SubprocessError, RuntimeError) as error:
        parser.exit(2, f"Field comparison failed: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
