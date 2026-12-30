"""Check runtime portraits, optionally comparing standalone ZIP/PCK builds."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
SCRIPT = ROOT / "tools/portraits/check.gd"
REPORT = re.compile(r"PORTRAITS main=[1-9]\d* side=[1-9]\d* aliases=\d+ "
                    r"actors=[1-9]\d* classes=[1-9]\d* speakers=[1-9]\d* sha256=[a-f0-9]{64} failures=0")


def checked_output(log, code):
    rows = [line for line in log.splitlines() if line.startswith("PORTRAITS ")]
    if (code or "ERROR:" in log or "PORTRAIT_ERROR" in log
            or len(rows) != 1 or not REPORT.fullmatch(rows[0])):
        raise RuntimeError(f"Portrait check failed (exit {code}).\n{log}")
    return rows[0]


def measure(engine, source, packed):
    with TemporaryDirectory() as tmp:
        project = "--main-pack" if packed else "--path"
        run = subprocess.run([engine, "--headless", project, str(source), "--quit-after", "120",
                              "--script", str(SCRIPT)], cwd=tmp, env={**os.environ, "HOME": tmp},
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    result = checked_output(run.stdout, run.returncode)
    print(source.name, result, flush=True)
    return result


def check(game, packs, engine):
    game = game.resolve()
    if not (game / "project.godot").is_file() or not (game / "hd_data/portraits/portraits.json").is_file():
        raise ValueError(f"Use --game to specify an FE4-HD project with portraits: {game}")
    for pack in packs:
        if not pack.is_file() or pack.suffix.lower() not in (".zip", ".pck"):
            raise ValueError(f"Expected an existing .zip or .pck release: {pack}")
    binary = shutil.which(engine)
    if not binary:
        raise ValueError(f"Godot not found: {engine}")
    path = str(Path(binary).resolve())
    reference = measure(path, game, False)
    for pack in packs:
        if measure(path, pack.resolve(), True) != reference:
            raise RuntimeError(f"Portrait pixels or bindings differ: {pack}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, default=ROOT.parent / "fe4-hd")
    test = parser.add_subparsers(dest="command", required=True).add_parser("check")
    test.add_argument("--godot", default="godot")
    test.add_argument("--pack", type=Path, action="append", default=[], help="ZIP/PCK to compare (repeatable)")
    args = parser.parse_args()
    try:
        check(args.game, args.pack, args.godot)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
