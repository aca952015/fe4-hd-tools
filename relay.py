"""Verify companion combat and render reproducible intercepts and counters."""
import argparse
from pathlib import Path
import re

import qa_runtime as qa

SCRIPTS = qa.ROOT / "tools/relay"
# Each fixture asserts the role sequence before accepting the render.
PRESETS = {
    "guard": (31, ["only_guard"], "guard receive"),
    "counter": (1, [], "- counter receive"),
    "both": (31, [], "guard counter receive"),
    "evade": (49, [], "guard counter dodge"),
    "second-guard": (4, [], "- counter guard"),
    "map": (31, ["map"], "guard counter receive"),
    "lethal": (31, ["only_guard", "lethal"], "guard receive"),
    "brave": (22, ["brave"], "guard guard counter receive receive"),
}


def verify_render(folder, log, expected, movie):
    roles = re.findall(r"^CONTACT .* active=(\S+)$", log, re.MULTILINE)
    if roles != expected.split():
        raise RuntimeError(f"Expected {expected}, got {roles}")
    m = re.search(r"RELAY_RENDER frames=(\d+) shots=(\d+)", log)
    frames, shots = map(int, m.groups())
    for name in ("anchors", "sequence"):
        rows = (folder / (name + ".tsv")).read_text(encoding="utf-8").splitlines()
        if [int(row.split("\t")[0]) for row in rows[1:]] != list(range(frames)):
            raise RuntimeError(f"Incomplete timeline: {name}")
    images = sorted(folder.glob("*.jpg" if movie else "*.png"))
    if len(images) != shots or not all(p.stat().st_size for p in images):
        raise RuntimeError("Missing rendered frames")
    if movie and [p.name for p in images] != [f"{i:04}.jpg" for i in range(frames)]:
        raise RuntimeError("Incomplete frame sequence")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--game", type=Path, default=qa.DEFAULT_GAME)
    sub = ap.add_subparsers(dest="command", required=True)
    test = sub.add_parser("check")
    render = sub.add_parser("render")
    for parser in (test, render):
        parser.add_argument("--godot", default="godot")
    render.add_argument("preset", choices=PRESETS)
    render.add_argument("output", type=Path)
    render.add_argument("--all-frames", action="store_true", help="Save every frame as a 1080p JPG")
    args = ap.parse_args()
    try:
        if not (args.game / "src/campaign/battle_scene.gd").is_file():
            raise ValueError("Use --game with a companion-enabled FE4-HD source project")
        if args.command == "check":
            qa.check(args.godot, args.game, SCRIPTS / "check.gd",
                     r"RELAY people=63 roles=\d+ cases=16672 clips=[1-9]\d* .* checks=[1-9]\d* failures=0")
            return
        seed, flags, expected = PRESETS[args.preset]
        out = args.output.resolve()
        out.mkdir(parents=True, exist_ok=False)
        params = [out, "movie" if args.all_frames else "samples", seed, *flags]
        log = qa.check(args.godot, args.game, SCRIPTS / "render.gd",
                       r"RELAY_RENDER frames=[1-9]\d* shots=[1-9]\d* checks=[1-9]\d* failures=0",
                       params, display=True, timing=("--fixed-fps", "60", "--quit-after", "1800"))
        verify_render(out, log, expected, args.all_frames)
    except (ValueError, OSError, RuntimeError) as exc:
        ap.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
