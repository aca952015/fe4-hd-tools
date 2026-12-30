"""Check FE4-HD's runtime growth rates against observed cartridge results."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from tools.growth.original import SHA256, execute

ROOT = Path(__file__).resolve().parent
REF = ROOT / "validation/growth/reference.json"
STATS = ("hp", "str", "magic", "skill", "speed", "def", "res", "luck")
MODES = ("easy", "standard", "extended")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, obj):
    path.write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n", encoding="utf-8")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def grade(bits, slot):
    # $84A5C0 reads both binary 10 and 11 as major. The original 11 survives
    # in the pre-birth combined grades, e.g. Coirpre with Claud as his father.
    return min(2, (bits >> (2 * slot)) & 3)


def normalized(bits):
    return sum(grade(bits, i) << (2 * i) for i in range(13))


def reference(data, bloods):
    require(data["sha"] == SHA256, "Incorrect source image")
    require(len(bloods) == len(data["bloods"]) == 13, "Expected all bloodlines")
    for i, line in enumerate(data["bloods"]):
        require(line["id"] == i and bloods[i]["id"] == f"blood_{i:02x}", f"Bloodline index {i}")
        require([bloods[i]["growth"][k] for k in STATS] == line["growth"], f"Bloodline rates {i}")
    cases = {(c["actor"], c["father"]): c for c in data["cases"]}
    require(len(data["cases"]) == len(cases) == 284, "Expected 99 static and 185 child records")
    require(sum(father != 0 for _, father in cases) == 185, "Missing parent combinations")
    rates = {str(g) for row in cases.values() for g in row["total"]}
    require(set(data["rolls"]) == rates and len(rates) == 40, "Incomplete growth-rate sweep")
    for n, values in data["rolls"].items():
        require(len(values) == 100 and sum(values) == int(n), f"Unexpected roll coverage at {n}%")
    return cases


def compare(data, bloods, live):
    cases = reference(data, bloods)
    require(live["failures"] == 0, "Godot reported a failed runtime check")
    require(live["observed"] == data["rolls"], "A level-up roll produced a different result")
    require(set(live["modes"]) == set(MODES), "Missing mode")
    for mode, roster in live["modes"].items():
        seen, subs = set(), set()
        require(len(roster) == 298, f"Incomplete roster in {mode}")
        for ident, row in roster.items():
            key = row["actor"], row["father"]
            loc = f"{mode} {ident} {row['name']}"
            require(key in cases, f"Unexpected actor {loc}")
            expected = cases[key]
            if row["kind"] == "substitute":
                subs.add(row["actor"])
            else:
                seen.add(key)
                require(expected["mother"] == row["mother"], f"Mother {loc}")
            require(expected["personal"] == row["personal"], f"Personal growth {loc}")
            require(normalized(expected["blood"]) == row["blood"], f"Final blood {loc}")
            if row["father"]:
                require(row["combined"] == expected["preBlood"], f"Raw inheritance {loc}")
                require(row["preBlood"] == normalized(expected["preBlood"]), f"Birth blood {loc}")
                require(row["preTotal"] == expected["preTotal"], f"Birth growth {loc}")
            bonus = [sum(grade(expected["blood"], i) * b["growth"][k]
                         for i, b in enumerate(data["bloods"])) for k in range(8)]
            require(bonus == row["bonus"], f"Holy blood bonus {loc}")
            require(row["total"] == expected["total"], f"Total {loc}: {row['total']} != {expected['total']}")
        require(seen == set(cases) and len(subs) == 14, f"Missing templates or substitutes in {mode}")
    return dict(modes=len(MODES), cases_per_mode=298, rates=298 * 8 * len(MODES),
                attribute_rolls=298 * 8 * len(MODES) * 100, checks=live["checks"], failures=0)


def capture(game, godot, scratch):
    output = scratch / "live.json"
    env = os.environ.copy()
    for var in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        env[var] = str(scratch)
    cmd = [godot, "--headless", "--path", str(game), "--script",
           str(ROOT / "tools/growth/capture.gd"), "--", str(REF), str(output)]
    proc = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, timeout=180)
    print(proc.stdout, end="")
    if proc.returncode or "ERROR:" in proc.stdout or not output.is_file():
        raise RuntimeError("Runtime growth capture failed")
    return read(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check"])
    parser.add_argument("--game", type=Path, default=ROOT.parent / "fe4-hd")
    parser.add_argument("--rom", type=Path)
    parser.add_argument("--core", type=Path)
    parser.add_argument("--godot", default="godot")
    parser.add_argument("--out", type=Path, help="New directory to receive numeric observations")
    args = parser.parse_args()
    if bool(args.rom) != bool(args.core):
        parser.error("Supply both --rom and --core, or neither")
    game = args.game.resolve()
    if not (game / "project.godot").is_file():
        parser.error("Use --game to point to the FE4-HD source project")
    if args.out:
        out = args.out.resolve()
        if out.exists() or args.out.is_symlink() or out == game or game in out.parents:
            parser.error("Choose a new output directory outside the game checkout")
    observed = read(REF)
    bloods = read(game / "content/fe4.progression.json")["bloodlines"]
    reference(observed, bloods)
    if args.rom:
        rebuilt = execute(game, args.rom, args.core)
        require(rebuilt == observed, "Re-executed ROM observations differ from the stored reference")
        print("ROM 284 cases and 4,000 rolls match the reference")
    with TemporaryDirectory() as temp:
        live = capture(game, args.godot, Path(temp))
    result = compare(observed, bloods, live)
    if args.core:
        result["core_sha256"] = hashlib.sha256(args.core.read_bytes()).hexdigest()
    if args.out:
        out.mkdir(parents=True, exist_ok=False)
        for key, value in [("rom", observed), ("hd", live), ("result", result)]:
            save(out / f"{key}.json", value)
    print("GROWTH", json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
