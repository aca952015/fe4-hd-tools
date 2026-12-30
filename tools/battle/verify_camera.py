"""Measure the screen origin and both actors directly on the supplied cartridge.

Only the pre-battle summary in WRAM changes. Hash signed coordinates at each
dispatcher tick so the in-game decoder can be checked without screenshots,
a core or cartridge. Keep a second clock for the terrain-dependent effects.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory

from capture import catalog, DISTANT, flags, MAGIC, RESULT
from capture_magic import BLADES
from replay import Replay, build_observer
from verify_terrain import ATTACK


def record(game, roles, p, q, distance, path, left=False, item=0, ground=25, chapter=0,
           first_only=False):
    actor, foe = roles[p][1], roles[q][1]
    if item:
        actor = (*actor[:3], item)
    words = [flags(q if k.islower() else p, distance) | int(left != k.islower()) | RESULT[k.upper()]
             for k in path]
    terrain = (ground, 25) if left else (25, ground)
    game.prepare(*((foe, actor) if left else (actor, foe)), distance, words, False,
                 terrain=terrain, left_initiator=left, chapter=chapter)
    start = None
    poses, events = [], []
    for i in range(4096):
        row, signals = game.sample()
        if any(name in ATTACK for name, _, _ in signals):
            if start is None:
                start = i
            elif first_only:
                break
        if start is None:
            continue
        for name, _, _ in signals:
            if name in ATTACK or name in ("spell", "shoot", "impact", "dodge"):
                events.append([i-start, name])
        # Runtime slots are in physical order, while WRAM is right first.
        x = [obj[1] if obj else -1000 for obj in row[:2]]
        poses.append([x[1], x[0], game.camera()])
        # The settle command itself has a visible, final OBJ list.
        if i > start and ("effect", 42, 0) in signals:
            break
    else:
        raise ValueError((p, q, path, item, ground))
    if not poses or not any(name in ("impact", "dodge") for _, name in events):
        raise ValueError((p, q, path, events))
    return events, poses


def clocks(game, roles, cache):
    table = 0x98a9f0 & 0x3fffff
    fields = {}
    for bank, chapter in enumerate((0, 4)):
        for terrain, scene in enumerate(game.rom[table+26*bank:table+26*(bank+1)]):
            fields.setdefault(scene, (terrain, chapter))
    if sorted(fields) != list(range(22)):
        raise ValueError("Missing scene index")
    result = {}
    profiles = [(i, p) for i in range(15, 20) for p in BLADES]
    profiles += [(i, p) for i in range(62, 85) for p in MAGIC]
    for item, pack in profiles:
        key = f"{pack:02x}.{item}"
        file = cache/(key+".json") if cache else None
        if file and file.exists():
            result[key] = json.loads(file.read_text())
            continue
        distance = 4 if item in DISTANT else 2
        times = []
        for scene in sorted(fields):
            events, frames = record(game, roles, pack, 0x36, distance, "AA",
                                    False, item, *fields[scene], first_only=True)
            launch, hit = [t for t, name in events if name in ("spell", "impact")]
            # First moving camera tick and the first tick of the
            # return pan after contact. At siege range use the first
            # appearance of the recipient on the second background.
            if distance > 2:
                pan = next((t for t, v in enumerate(frames) if v[0] != -1000), hit)
            else:
                pan = next((t for t, v in enumerate(frames[:hit]) if v[2] != frames[0][2]), hit)
            back = next((t for t in range(hit+1, len(frames))
                         if frames[t][2] > frames[t-1][2]), len(frames))
            times.append([launch, pan, hit, back, len(frames)])
        if len(set(t[0] for t in times)) != 1:
            raise ValueError("Unexpected launch delay")
        result[key] = times
        if file:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(json.dumps(times))
        print(key, len(set(tuple(x) for x in times)), times[2], times[12], flush=True)
    return result


def cameras(game, roles, varied=False):
    # One tile: caster vs six real melee spacings. Two tiles: the
    # attack has the same first camera move whether or not a reply
    # follows. Include a miss and a follow-up by the original caster.
    cases = [(p, q, 1, 62) for p in MAGIC for q in (0x00, 0x0e, 0x18, 0x21, 0x24, 0x36)]
    cases += [(0x36, 0x13, 1, 40), (0x0e, 0x36, 1, 1), (0x13, 0x3c, 1, 62)]
    cases += [(p, 0x37, 2, i) for p, i in ((4, 49), (2, 31), (0x37, 45), (0x13, 62), (0x3c, 72))]
    cases += [(0x80, 0x37, 2, i) for i in range(15, 20)]
    cases += [(0x04, 0x36, 2, 49), (0x80, 0x36, 2, 15), (0x3c, 0x36, 2, 62)]
    result = {}
    for p, q, distance, item in cases:
        if varied and not (p in MAGIC and q == 0x36 or p in (0x80, 0x04, 0x3c, 0x13) and distance == 2):
            continue
        actor = [*roles[p][1][:3], item]
        foe = list(roles[q][1])
        for left in (False, True):
            paths = ["A", "Aa"] if distance == 1 or q == 0x37 else ["A", "M"]
            if q == 0x36 and distance == 1 and p in MAGIC or distance == 2 and q == 0x37:
                paths += ["M", "Ma", "AA"]
            for path in paths:
                # Exercise the live battle path with a different terrain
                # on each side, including a winter season change.
                ground, chapter = 25, 0
                if varied:
                    ground, chapter = (4, 0) if q == 0x36 or item%2 else (3, 4)
                events, rows = record(game, roles, p, q, distance, path, left, item, ground, chapter)
                cuts = [t for t, event in events if event in ATTACK] + [len(rows)]
                if len(cuts) != len(path)+1:
                    raise ValueError((p, q, path, events))
                spans = []
                for a, b in zip(cuts, cuts[1:]):
                    release = next((t-a for t, e in events if a <= t < b and e in ("shoot", "spell")), -1)
                    marker = next(t-a for t, e in events if a <= t < b and e in ("impact", "dodge"))
                    # The three streams have separate hashes so a mismatch
                    # in actor placement cannot pass as a camera variation.
                    span = rows[a:b]
                    digest = [hashlib.sha256(struct.pack(f"<{len(x)}h", *x)).hexdigest()
                              for x in zip(*span)]
                    spans.append([b-a, release, marker, span[0], span[marker], *digest])
                tag = f"{p:02x}{q:02x}{distance}.{item}.{int(left)}.{path}"
                if varied:
                    tag += f".{ground}.{chapter}"
                result[tag] = [actor, foe, spans]
            print(hex(p), hex(q), item, left, len(result), flush=True)
    if varied:
        return result
    for left in (0, 1):
        solo = result[f"13361.62.{left}.A"][2][0]
        response = result[f"13361.62.{left}.Aa"][2][0]
        if [solo[1], response[1], solo[2], response[2]] != [71, 71, 172, 163]:
            raise ValueError("Close fire control changed")
        for item, pack in ((49, "04"), (15, "80")):
            a = result[f"{pack}362.{item}.{left}.A"][2][0]
            b = result[f"{pack}372.{item}.{left}.Aa"][2][0]
            if a[1:4] != b[1:4] or a[4][2] != b[4][2]:
                raise ValueError("Unexpected initial shot at two tiles")
    result.update(cameras(game, roles, varied=True))
    return result


def pack_clocks(trials):
    # Keep small signed differences in the game. A cast on the baseline
    # road (terrain 25, art 2) needs no translation at all.
    # Use contact as the origin. A counter, follow-up and critical do
    # not necessarily start their spell at the same time. In these
    # recordings the duration of the return pan itself is invariant.
    result = {}
    for key, rows in trials.items():
        base = rows[2]
        if any(row[4]-row[3] != base[4]-base[3] for row in rows):
            raise ValueError(f"Variable return speed for {key}")
        result[key] = [base[3]-base[2], [[row[i]-base[i] for i in range(1, 4)] for row in rows]]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("core", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--clocks", action="store_true")
    parser.add_argument("--cache", type=Path, help="resume an interrupted set of clock measurements")
    parser.add_argument("--runtime", type=Path, help="optional game-readable clock table")
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        game = Replay(args.sources, args.core.resolve(), build_observer(Path(temp)))
        try:
            roles, _ = catalog(args.sources)
            result = clocks(game, roles, args.cache) if args.clocks else cameras(game, roles)
            if args.clocks and args.runtime:
                args.runtime.write_text(json.dumps(pack_clocks(result), separators=(",", ":"))+"\n")
        finally:
            game.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("{\n" + ",\n".join(f'  "{k}": {json.dumps(v)}' for k, v in result.items()) + "\n}\n")


if __name__ == "__main__":
    main()
