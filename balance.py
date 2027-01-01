"""Reproduce FE4-HD opening difficulty measurements against the live game."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import statistics
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
SCRIPT = ROOT / "tools/balance/simulate.gd"
MODES = ("extended", "prior", "rev3", "standard")
VERSION = "fe4-hd.balance.1"


def simulate(game, godot, job):
    """Run one isolated player. A successful process must also validate its journal."""
    with TemporaryDirectory(prefix="fe4-balance-") as home:
        env = os.environ.copy()
        for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                    "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME"):
            env[key] = home
        request = Path(home) / "job.json"
        request.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
        command = [godot, "--path", str(game), "--headless", "--audio-driver", "Dummy",
                   "--quit-after", "30", "--script", str(SCRIPT), "--", str(request)]
        proc = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", env=env, timeout=900)
    payload = [s[8:] for s in proc.stdout.splitlines() if s.startswith("BALANCE ")]
    if proc.returncode or "ERROR:" in proc.stdout or len(payload) != 1:
        raise RuntimeError(f"Strategy {job['id']} failed\n{proc.stdout[:1600]}")
    pages = json.loads(payload[0])
    if not isinstance(pages, list) or not pages or len(pages) > job["chapters"] or (
            len(pages) < job["chapters"] and pages[-1]["status"] == "won"):
        raise RuntimeError(f"Missing chapter result for strategy {job['id']}")
    if any(not isinstance(page, dict) or page.get("status") not in ("won", "lost", "playing")
           for page in pages):
        raise RuntimeError("Invalid chapter result")
    return pages


def replay(game, godot, trial):
    pages = trial["pages"]
    if trial["mode"] not in MODES or len(pages) not in (1, 2):
        raise ValueError("Unknown campaign or chapter count")
    records = [page["orders"] for page in pages]
    if any(not rows or any(not isinstance(row, list) or len(row) != 5 for row in rows)
           for rows in records):
        raise ValueError("Missing or invalid field orders")
    actual = simulate(game, godot, {"id": trial["id"], "mode": trial["mode"],
                                    "chapters": len(pages), "records": records})
    if actual != pages:
        raise ValueError(f"Replay differs from strategy {trial['id']}")
    return actual


def check(game, godot):
    folder = game / "validation/extended/rev3"
    records = [json.loads((folder / f"ch{c:02}.json").read_text(encoding="utf-8")) for c in range(2)]
    pages = simulate(game, godot, {"mode": "rev3", "chapters": 2, "id": 0, "records": records})
    for n, (count, turn, party, villages) in enumerate([(206, 18, 10, 5), (454, 32, 15, 3)]):
        p = pages[n]
        if (p["orders"] != records[n] or len(p["orders"]) != count or p["turn"] != turn
                or p["status"] != "won" or p["villages"] != villages or len(p["active"]) != party
                or p["deaths"] or p["withdraw"]):
            raise RuntimeError(f"Reference route changed in chapter {n}")
    if not {11, 19}.issubset(pages[1]["active"]):
        raise RuntimeError("Missing Jamke or Ayra")
    print("BALANCE_CHECK chapters=2 orders=660 turns=50 party=15 villages=8 failures=0")


def report(trials):
    for chapter in range(2):
        rows = [t["pages"][chapter] for t in trials if len(t["pages"]) > chapter]
        if not rows:
            continue
        status = Counter(x["status"] for x in rows)
        wins = [x for x in rows if x["status"] == "won"]
        median = statistics.median(x["turn"] for x in wins) if wins else "-"
        clean = sum(not x["deaths"] and not x["withdraw"] for x in wins)
        print(f"chapter={chapter} starts={len(rows)} won={len(wins)} lost={status['lost']} "
              f"limit={status['playing']} no_losses={clean} median_turns={median}")
    if trials[0]["chapters"] == 2:
        victories = [t for t in trials if len(t["pages"]) == 2 and t["pages"][-1]["status"] == "won"]
        totals = [sum(p["turn"] for p in t["pages"]) for t in victories]
        print(f"both={len(totals)}/{len(trials)} median_total={statistics.median(totals) if totals else '-'}")


def run_batch(args, game):
    game = game.resolve()
    dest = args.out.resolve() if args.out else None
    if dest and (dest.exists() or args.out.is_symlink() or game in dest.parents):
        raise ValueError("Choose a new JSON file outside the game checkout")
    if min(args.start, args.count, args.jobs, args.candidates) < 1:
        raise ValueError("Start, count, jobs and candidates must be positive")
    settings = dict(mode=args.mode, chapters=1 if args.prologue_only else 2,
                    candidates=args.candidates, protect=args.protect,
                    weapon={"auto": -1, "steel": 0, "lance": 1}[args.weapon])

    def play(number):
        job = dict(settings, id=number)
        return dict(job, pages=simulate(game, args.godot, job))

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        trials = list(pool.map(play, range(args.start, args.start + args.count)))
    if dest:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("x", encoding="utf-8") as f:
            json.dump({"format": VERSION, "trials": trials}, f, ensure_ascii=False, separators=(",", ":"))
            f.write("\n")
    report(trials)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, default=ROOT.parent / "fe4-hd")
    parser.add_argument("--godot", default="godot")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="verify the 660-order no-loss reference route")
    run = commands.add_parser("run", help="compare numbered player strategies")
    run.add_argument("--mode", choices=MODES, default="extended")
    run.add_argument("--start", type=int, default=1)
    run.add_argument("--count", type=int, default=1)
    run.add_argument("--jobs", type=int, default=1)
    run.add_argument("--candidates", type=int, default=4)
    run.add_argument("--prologue-only", action="store_true")
    run.add_argument("--protect", choices=("none", "lord", "mage", "both"), default="none")
    run.add_argument("--weapon", choices=("auto", "steel", "lance"), default="auto")
    run.add_argument("--out", type=Path, help="write all results and orders to a new JSON file")
    verify = commands.add_parser("replay", help="replay one recorded strategy and compare all results")
    verify.add_argument("file", type=Path)
    verify.add_argument("--id", type=int, required=True)
    args = parser.parse_args()
    game = args.game.resolve()
    try:
        if not (game / "project.godot").is_file() or not (game / "validation/extended/rev3/ch01.json").is_file():
            raise ValueError("Use --game with a FE4-HD project containing validation/extended/rev3.")
        if args.command == "check":
            check(game, args.godot)
        elif args.command == "run":
            run_batch(args, game)
        else:
            data = json.loads(args.file.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("format") != VERSION:
                raise ValueError("Unsupported balance journal")
            found = [trial for trial in data["trials"] if trial["id"] == args.id]
            if len(found) != 1:
                raise ValueError("Strategy number must match exactly one trial")
            replay(game, args.godot, found[0])
            report(found)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
