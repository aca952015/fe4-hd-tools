"""Audit FE4-HD voice assets, runtime routing and release builds."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import qa_runtime as qa

SCRIPTS = qa.ROOT / "tools/voice"
AUDIO = "hd_data/audio/"
INDEX = AUDIO + "voice_mapping.json"
CREDITS = "content/fe4.voices.json"
TOKEN = re.compile(r"voice/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+\.ogg")
HASH = re.compile(r"[0-9a-f]{64}")


def unique(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"Duplicate JSON key: {key}")
        data[key] = value
    return data


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def write(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("x", encoding="utf-8") as out:
        json.dump(data, out, indent=2, ensure_ascii=False, allow_nan=False)
        out.write("\n")


def rows(data):
    for item in data["story"].values():
        yield "story", item
        for variant in item.get("cast_variants", {}).values():
            yield "cast", variant
    for kind in ("unit_select", "castle_sortie"):
        for items in data[kind].values():
            for item in items:
                yield kind, item
    for item in data["battle_cutin"].values():
        yield "battle_cutin", item


def catalogue(game):
    data = read(game / INDEX)
    if data["schema_version"] != 1 or data["format"] != "ogg_vorbis":
        raise ValueError("Unsupported voice index")
    root = game / AUDIO
    directory = (root / "voice").resolve(strict=True)
    categories, counts, folders = {}, Counter(), Counter()
    manifest = {key: hashlib.sha256((game / key).read_bytes()).hexdigest() for key in (INDEX, CREDITS)}
    total = 0
    for kind, row in rows(data):
        key = row["file"]
        if not TOKEN.fullmatch(key) or key in categories:
            raise ValueError(f"Invalid or duplicate voice path: {key}")
        path = root / key
        if not path.resolve(strict=True).is_relative_to(directory):
            raise ValueError(f"Path outside voice folder: {key}")
        raw = path.read_bytes()
        if len(raw) != row["bytes"] or not raw.startswith(b"OggS"):
            raise ValueError(f"Invalid recording or size: {key}")
        manifest[AUDIO + key] = hashlib.sha256(raw).hexdigest()
        total += len(raw)
        categories[key] = "story" if kind == "cast" else kind
        counts[kind] += 1
        folders[key.split("/")[1]] += 1
    found = {p.relative_to(root).as_posix() for p in (root / "voice").rglob("*")
             if p.suffix.lower() == ".ogg" and p.is_file()}
    if not found or found != categories.keys():
        raise ValueError(f"Unexpected voice inventory: {sorted(found ^ categories.keys())[:5]}")
    summary = {"total_voice_ogg": len(categories), "total_bytes": total,
               "story_lines": counts["story"], "cast_variant_files": counts["cast"],
               "by_dir": dict(folders)}
    for kind in ("unit_select", "castle_sortie", "battle_cutin"):
        summary[kind + "_barks"] = counts[kind]
    for key, value in summary.items():
        if data["summary"].get(key) != value:
            raise ValueError(f"Index summary mismatch: {key}")
    return categories, manifest


def voice_key(path):
    key = path.removeprefix(AUDIO)
    if not TOKEN.fullmatch(key):
        raise ValueError(f"Expected a voice/*.ogg path, got {path}")
    return key


def diff(before, after):
    if (not isinstance(before, dict) or INDEX not in before or CREDITS not in before
            or any(not isinstance(h, str) or not HASH.fullmatch(h) for h in before.values())):
        raise ValueError("Invalid baseline, expected the SHA-256 manifest from 'check --out'")
    for key in before:
        if key not in (INDEX, CREDITS) and (not key.startswith(AUDIO) or not TOKEN.fullmatch(key[len(AUDIO):])):
            raise ValueError(f"Invalid baseline path: {key}")
    return {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}


def job_keys(jobs, manifest, before=None):
    selected, fixes = [], set()
    for kind in ("fix", "review"):
        for entry in jobs.get(kind, []):
            key = voice_key(entry["file"])
            file = AUDIO + key
            if key in selected or file not in manifest or not HASH.fullmatch(entry["sha256"]):
                raise ValueError(f"Invalid or duplicated job: {key}")
            if before is not None and before.get(file) != entry["sha256"]:
                raise ValueError(f"Job does not match baseline: {key}")
            if (manifest[file] == entry["sha256"]) != (kind == "review"):
                raise ValueError(f"Unexpected file change status in {kind}: {key}")
            selected.append(key)
            if kind == "fix":
                fixes.add(file)
    if not selected:
        raise ValueError("No fix or review jobs supplied")
    if before is not None:
        unexpected = diff(before, manifest) - {INDEX}
        if unexpected != fixes:
            raise ValueError(f"Changes outside approved jobs: {sorted(unexpected ^ fixes)[:5]}")
    return selected


def check(args, manifest, count):
    with TemporaryDirectory(prefix="fe4-voice-") as tmp:
        path = Path(tmp) / "manifest.json"
        write(path, manifest)
        sources = [(args.game, False)] + [(pack, True) for pack in args.pack]
        for source, packed in sources:
            if packed and (not source.is_file() or source.suffix.lower() not in (".zip", ".pck")):
                raise ValueError(f"Expected a ZIP or PCK build: {source}")
            print(source.name, flush=True)
            qa.check(args.godot, source, SCRIPTS / "bank.gd",
                     f"VOICE_BANK takes={count} tables=2 failures=0", [path], packed=packed)
        qa.check(args.godot, args.game, SCRIPTS / "cast.gd",
                 r"CAST_MATRIX recordings=[1-9]\d* interactions=[1-9]\d* checks=[1-9]\d* failures=0",
                 timing=("--max-fps", "60"))
    if args.out:
        write(args.out, manifest)


def live(args, categories, keys):
    with TemporaryDirectory(prefix="fe4-live-") as tmp:
        rows = "".join(f"{args.level}\t{key}\t{categories[key]}\n" for key in keys)
        (Path(tmp) / "live.tsv").write_text(rows, encoding="utf-8")
        log = qa.check(args.godot, args.game, SCRIPTS / "live.gd",
                       f"LIVE_MIX started={len(keys)} ended={len(keys)} over=0 failures=0",
                       [tmp], timing=("--max-fps", "60"), timeout=120 + 90 * len(keys))
        lines = [line for line in log.splitlines() if line.startswith("LIVE_CLIP ")]
        if [line.split("\t")[1] for line in lines] != keys:
            raise RuntimeError("Playback observations out of order")
        print("\n".join(lines))


def run(args):
    args.game = args.game.resolve()
    categories, manifest = catalogue(args.game)
    baseline = read(args.baseline) if args.baseline else None
    changes = diff(baseline, manifest) if args.baseline else set()
    if args.baseline:
        print(f"DELTA takes={len(changes - {INDEX, CREDITS})} tables={len(changes & {INDEX, CREDITS})}")
        for path in sorted(changes)[:20]:
            print(path)
    if args.jobs:
        keys = job_keys(read(args.jobs)["jobs"], manifest, baseline)
        print(f"JOBS verified={len(keys)}")
    if args.command == "check":
        check(args, manifest, len(categories))
        return
    if not args.jobs:
        if args.file:
            keys = list(dict.fromkeys(voice_key(file) for file in args.file))
        elif getattr(args, "all", False):
            keys = list(categories)
        elif args.baseline:
            keys = sorted(voice_key(path) for path in changes & manifest.keys() - {INDEX, CREDITS})
        else:
            raise ValueError("Select recordings with --file, --jobs or --baseline")
    if not keys or not set(keys).issubset(categories):
        raise ValueError("Selection is empty or contains unknown recordings")
    if args.command == "live":
        live(args, categories, keys)
    else:
        from tools.voice.meter import measure
        if not math.isfinite(args.max_dbtp):
            raise ValueError("Expected a finite peak limit")
        result = measure(args.game, keys, args.godot)
        if args.out:
            write(args.out, result)
        peaks = {key: max(value["peaks"].values()) for key, value in result.items()}
        bad = [k for k, v in peaks.items() if v > args.max_dbtp]
        print(f"MEASURE takes={len(result)} max_dbtp={max(peaks.values()):.4f} over={len(bad)}")
        if bad:
            raise ValueError(f"Over {args.max_dbtp} dBTP: {bad[:10]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, default=qa.DEFAULT_GAME)
    commands = parser.add_subparsers(dest="command", required=True)
    for action in ("check", "measure", "live"):
        cmd = commands.add_parser(action)
        cmd.add_argument("--godot", default="godot")
        cmd.add_argument("--baseline", type=Path, help="Previous check SHA-256 manifest")
        selection = cmd.add_mutually_exclusive_group()
        selection.add_argument("--jobs", type=Path, help="Check jobs.fix changes and jobs.review stability")
        if action != "check":
            selection.add_argument("--file", action="append", help="Relative OGG path, repeatable")
        if action != "live":
            cmd.add_argument("--out", type=Path, help="New JSON manifest (check) or measurements (measure)")
        if action == "check":
            cmd.add_argument("--pack", type=Path, action="append", default=[])
        elif action == "live":
            cmd.add_argument("--level", type=int, choices=range(1, 11), default=9)
        else:
            cmd.add_argument("--max-dbtp", type=float, default=-1.05)
            selection.add_argument("--all", action="store_true")
    args = parser.parse_args()
    try:
        run(args)
    except ImportError as exc:
        parser.exit(1, f"{exc}. Install tools/voice/requirements.txt for the meter.\n")
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
