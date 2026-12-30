"""Stage the battle tools in an isolated Godot project or run the 48 controls."""
import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
CONTROL = "res://tests/test_camera_matrix.gd"


def prepare(game, destination):
    """Copy independent files. A builder must never write through to the game."""
    game = game.resolve()
    destination = destination.resolve()
    if game == destination or game in destination.parents:
        raise ValueError("Choose a new directory outside the game checkout.")
    for name in ("tools", "tests", "validation"):
        if ROOT/name in destination.parents:
            raise ValueError("Use a directory outside the copied tools, tests and validation folders.")
    if destination.exists():
        raise FileExistsError(f"Destination already exists: {destination}")
    necessary = ("project.godot", "tests/test_saga.gd", "src/campaign/battle_scene.gd",
                 "content/fe4.prologue.json", "hd_data/battle/motion.bin",
                 "hd_data/battle/motion.json", "validation/battle/rom.json")
    missing = [name for name in necessary if not (game/name).is_file()]
    if missing:
        raise ValueError(f"Missing {', '.join(missing)} in {game}. "
                         "Use --game with fe4-hd at 1df0cf7 or a compatible revision.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temp:
        target = Path(temp)/"project"
        target.mkdir()
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", ".godot", "bgm", "*.sfc", "*.smc")
        for name in ("src", "content", "scenes", "hd_data", "validation"):
            shutil.copytree(game/name, target/name, ignore=ignore)
        # The field scripts extend campaign-only tests absent from this preview.
        for name in ("tools/battle", "tools/map_tiles", "tests", "validation/battle"):
            shutil.copytree(ROOT/name, target/name, dirs_exist_ok=True, ignore=ignore)
        shutil.copyfile(game/"tests/test_saga.gd", target/"tests/test_saga.gd")
        # Keep the preview's user:// and default scene separate from the campaign.
        config = (game/"project.godot").read_text(encoding="utf-8").splitlines()
        config = [line for line in config if not line.startswith("; Keep the project name stable")]
        for i, line in enumerate(config):
            if line.startswith("config/name="):
                config[i] = 'config/name="FE4-HD Battle Tools"'
            elif line.startswith("config/description="):
                config[i] = 'config/description="FE4-HD battle preview and verification"'
            elif line.startswith("run/main_scene="):
                config[i] = 'run/main_scene="res://tools/battle/preview.tscn"'
        (target/"project.godot").write_text("\n".join(config)+"\n", encoding="utf-8")
        target.rename(destination)


def check(game, engine):
    with TemporaryDirectory() as temp:
        project = Path(temp)/"battle"
        prepare(game, project)
        run = subprocess.run([engine, "--headless", "--path", str(project),
                              "--script", CONTROL, "--", "--controls"],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        print(run.stdout, end="")
        if run.returncode or "ERROR:" in run.stdout or not any(
                line.startswith("CAMERA_CONTROLS conditions=48 ") and line.endswith(" failures=0")
                for line in run.stdout.splitlines()):
            raise RuntimeError("Battle camera controls did not pass.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, default=ROOT.parent/"fe4-hd",
                        help="compatible core project (default: sibling fe4-hd)")
    commands = parser.add_subparsers(dest="command", required=True)
    test = commands.add_parser("check", help="run the 48 controls in a temporary project")
    test.add_argument("--godot", default="godot")
    stage = commands.add_parser("prepare", help="create a project for building and previewing")
    stage.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "check":
            check(args.game, args.godot)
        else:
            prepare(args.game, args.destination)
            print("Prepared", args.destination.resolve())
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
