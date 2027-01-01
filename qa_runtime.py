"""Run FE4-HD checks with fresh Godot preferences and a mandatory success marker."""
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
DEFAULT_GAME = ROOT.parent / "fe4-hd"


def environment(home):
    env = os.environ.copy()
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME"):
        env[key] = str(home)
    return env


def binary(name):
    path = shutil.which(name)
    if not path:
        raise ValueError(f"Godot not found: {name}")
    return str(Path(path).resolve())


def report(log, code, pattern):
    rows = [line for line in log.splitlines() if re.fullmatch(pattern, line)]
    if (code or len(rows) != 1 or any(token in log for token in
            ("ERROR:", "WARNING:", "Parse Error", "Leaked", "PAD_STOP", "FAIL ", "MISSED "))):
        raise RuntimeError(f"Check failed (exit {code}, expected {pattern}).\n{log[-3500:]}")
    return rows[0]


def check(engine, source, script, pattern, args=(), *, packed=False, display=False,
          timing=("--fixed-fps", "60"), timeout=240):
    source = source.resolve(strict=True)
    with TemporaryDirectory(prefix="fe4-godot-") as home:
        screen = ["--audio-driver", "Dummy", "--windowed", "--resolution", "1920x1080"] if display else ["--headless"]
        cmd = [binary(engine), *screen, "--main-pack" if packed else "--path", str(source),
               *timing, "--script", str(script), "--", *map(str, args)]
        try:
            run = subprocess.run(cmd, cwd=home, env=environment(home), timeout=timeout,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"{script} timed out after {timeout}s") from exc
        message = report(run.stdout, run.returncode, pattern)
        print(message, flush=True)
        return run.stdout
