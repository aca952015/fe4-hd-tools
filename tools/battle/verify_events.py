"""Replay the workbook's controlled inputs and check its 486 time markers.

This checks the measurement source, independently of the compiled motion bank.
The workbook is a selection of events. Do not require unlisted markers to be
absent, especially after the last reported frame of a partial recording.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory

from openpyxl import load_workbook

from build_checks import CASES, subject
from build_figures import ROOT, one
from capture import STAFF, capture, case_id, catalog, signals
from replay import LABELS, Replay, build_observer
from verify_sprites import before_battle, characters

SLOTS = {"第一方": 0, "第二方": 1, "第一方投射物": 2, "第二方投射物": 3, "全局": 4}
ATTACK = ("normal", "crit", "crit2", "msword")


def load_cases(source):
    book = load_workbook(one(source, "FE4-Battle-ROM-Evidence*.xlsx"),
                         read_only=True, data_only=True)
    try:
        ranges = {row[0]: row[6] for row in list(book["实测案例"].values)[4:]}
        events = defaultdict(list)
        for row in list(book["时序事件"].values)[4:]:
            kind = LABELS[int(row[8][1:], 16)]
            value = None if row[6] == "—" else int(str(row[6]), 10 if kind == "impact" else 16)
            events[row[0]].append((row[3], kind, SLOTS[row[4]], value))
    finally:
        book.close()
    if set(ranges) != set(range(1, 45)) or set(events) != set(ranges):
        raise ValueError("Expected all 44 workbook cases")
    if sum(map(len, events.values())) != 486:
        raise ValueError("Incomplete workbook event list")
    return ranges, events


def observe(core, case, distance, expected, left=False):
    path = CASES[case-1][3]
    first = subject(case)
    second = (69, 38, 0, 45 if case == 9 else 40)
    # The log stores the command for normal, critical and skill markers.
    # Magic sword, staff and dance markers lack this field.
    words = []
    for _, kind, _, value in expected:
        if kind == "msword":
            words.append(0x1070 if case == 44 else 0x0e60)
        elif kind in ATTACK or kind == "skill":
            words.append(value)
    if case == 29:
        words = [0x0a02]
    elif case == 36:
        words = [0x0002]
    if left:
        # Replay the same number of observed ticks from the other side.
        # Preserve skill flags and leave the global command untouched.
        if path == "S":
            raise ValueError("There is no left opener for a support action")
        first, second = second, first
        words = [word if word & 255 == 0xfe else word ^ 1 for word in words]
    # The last two cases use the Pegasus. Its first layout can refer
    # to $30 and $31 in the character bank before any actor upload.
    # Preserve the unfiltered PPU hash alongside the character hash
    # whenever this leaves visible pixels from the preceding map.
    prior = before_battle(core, int(left), (0x30, 0x31)) if case in (43, 44) else {}
    core.prepare(first, second, distance, words, case == 36)
    observed = []
    frames = []
    sprites = hashlib.sha256()
    raw_display = hashlib.sha256()
    carry_ticks = 0

    def displayed():
        nonlocal carry_ticks
        actual = characters(core, case == 36)
        raw_display.update(actual)
        clean = characters(core, prior=prior) if prior else actual
        if actual != clean:
            carry_ticks += 1
        sprites.update(clean)

    origin = None
    active = 0
    for tick in range(1600):
        row, batch = core.sample(details=True)
        if origin is not None:
            displayed()
        frames.append(row)
        for kind, slot, value in batch:
            if kind in ATTACK:
                active = slot
                if origin is None:
                    origin = tick
            elif kind == "go" and path == "S" and origin is None and slot == 0:
                if value == (1 if case == 36 else 5):
                    origin = tick
            if kind in ("skill", "effect"):
                slot = SLOTS["全局"]
            elif kind == "impact":
                slot = active
            if kind in ("msword", "dodge", "aim", "hit"):
                value = None
            observed.append((tick, kind, slot, value))
        if origin is not None and tick - origin >= expected[-1][0]:
            break
    if origin is None:
        raise ValueError(f"No dispatch in case {case}")
    # The last recorded pose reaches the display on the following VBlank.
    core.sample()
    displayed()
    actual = Counter((t-origin, k, s, v) for t, k, s, v in observed)
    # A separate digest of raw object positions, layouts and flips. No
    # motion compiler, encoding offsets or timing information is reused.
    stream = hashlib.sha256()
    for row in frames[origin:]:
        if case == 36:
            # The synthetic partner was only needed for the field setup.
            # The single dancer uses the middle of the stage by herself.
            row[1] = None
        for obj in row:
            stream.update(struct.pack("<BhhB", *(obj or (255, 0, 0, 0))))
    result = [len(frames)-origin, stream.hexdigest(), sprites.hexdigest()]
    if carry_ticks:
        result.extend([raw_display.hexdigest(), carry_ticks])
    return actual, result


def prologue(core):
    """Continue straight from the supplied input route. No injected commands."""
    roster = json.loads((ROOT/"content/fe4.prologue.json").read_text())["actors"]
    roles = []
    for base in (0x4ebd, 0x4f1d):
        actor = core.word(base)
        roles.append({"actor": actor, "name": roster[str(actor)]["name"],
                      "job": "job_%02x" % core.word(base+2),
                      "sex": "F" if core.word(base+4)==1 else "M",
                      "item": core.word(base+32), "hp": core.word(base+8)})
    distance = core.word(0x4eab)
    orders = [core.word(0x4f85+2*i) for i in range(core.word(0x4f81, 1))]
    if orders != [0x1300, 0x0a01, 0x1110, 0xffff]:
        raise ValueError("Prologue inputs did not reach the expected encounter")
    core.run(119)
    core.watch.consume()
    approach = []
    strikes = []
    poses, health, palettes, sprites = [hashlib.sha256() for _ in range(4)]
    start = fall = None
    for tick in range(1000):
        row, batch = core.sample(True)
        for kind, slot, value in batch:
            if kind=="normal":
                if start is None:
                    start = tick
                    if len(approach)!=18 or any(p!=row for p in approach):
                        raise ValueError("Unexpected opening position")
                if value != orders[len(strikes)]:
                    raise ValueError("Strike did not match the original command")
                strikes.append([tick-start, value])
            elif kind=="impact":
                if value != strikes[-1][1] >> 8:
                    raise ValueError("Unexpected damage")
                strikes[-1].append(tick-start)
            elif kind=="effect" and slot==45:
                fall = tick-start
        if start is None:
            if any(row[:2]):
                approach.append(row)
            continue
        if tick > start:
            # The list submitted on the preceding tick is now on screen.
            sprites.update(characters(core))
        for obj in row:
            poses.update(struct.pack("<BhhB", *(obj or (255, 0, 0, 0))))
        health.update(bytes([core.word(0xd55, 1), core.word(0xd63, 1)]))
        for side in (0, 1):
            palettes.update(struct.pack("<15H", *core.body_palette(side)))
        if any(k=="effect" and s==42 for k, s, _ in batch):
            if fall is None or len(strikes)!=3 or tick-start!=fall+116:
                raise ValueError("Incomplete prologue encounter")
            core.sample()
            sprites.update(characters(core))
            return {"roles": roles, "distance": distance, "orders": strikes,
                    "entry": len(approach), "fall": fall, "ticks": tick-start+1,
                    "poses": poses.hexdigest(), "hp": health.hexdigest(),
                    "palettes": palettes.hexdigest(), "sprites": sprites.hexdigest()}
    raise ValueError("Missing end of the prologue encounter")


def check_counters(core):
    """Observe both live HP displays and the return to the text phase."""
    lord = (1, 6, 0, 1)
    sword = (19, 22, 1, 1)
    axe = (69, 38, 0, 40)
    # Actor, distance, commands, starting HP, actual gain, last tick
    # relative to impact. The injured sword user has 35 maximum HP.
    tests = [
        (lord, 1, [0], 35, 0, 13),
        (lord, 1, [0x02fe, 0], 35, 0, 32),
        (lord, 1, [0x1900], 35, 0, 31),
        (lord, 1, [0x1a00], 35, 0, 32),
        (lord, 1, [0x6300], 35, 0, 105),
        (sword, 1, [0x15fe, 0x1000], 5, 16, 70),
        (sword, 1, [0x15fe, 0x1e00], 5, 30, 126),
        (sword, 1, [0x15fe, 0x1e00], 30, 5, 36),
        ((10, 52, 0, 78), 2, [0x1060], 5, 16, 255),
        ((1, 6, 0, 16), 2, [0x1e60], 5, 30, 255),
    ]
    for role, distance, script, hp, gain, stop in tests:
        core.prepare(role, axe, distance, script, False, 99, hp)
        impact = None
        for tick in range(1200):
            _, batch = core.sample(True)
            if any(name=="impact" for name, _, _ in batch):
                impact = tick
            if impact is None:
                continue
            elapsed = tick-impact
            if any(name=="effect" and slot==42 for name, slot, _ in batch):
                if elapsed != stop:
                    raise ValueError(f"Unexpected settlement on {script}: {elapsed}")
                break
            actual = core.word(0xd55, 1), core.word(0xd63, 1)
            expected = hp+min(gain, (elapsed+1)//4), 99-min(script[-1]>>8, elapsed+1)
            if actual != expected:
                raise ValueError(f"HP on {script} at {elapsed}: {actual} expected {expected}")
        else:
            raise ValueError(f"Incomplete HP sequence for {script}")
    print(f"Verified both HP counters in {len(tests)} controlled battles")


def check_skills(core):
    # The skill events in the workbook are isolated. Observe the ordering
    # of three concurrent activations, plus a second blade without a seal.
    core.prepare((1, 6, 0, 21), (69, 38, 0, 40), 1, [0x13fe, 0x02fe, 0, 0x300], False)
    events = []
    starts = []
    for tick in range(600):
        _, batch = core.sample(True)
        for kind, slot, value in batch:
            if kind=="normal":
                starts.append(tick)
            elif kind=="skill" or (kind=="effect" and slot==75):
                events.append((tick, value))
        if len(starts)==2:
            break
    if len(starts)!=2 or [(tick-starts[0], v) for tick, v in events] != [
            (-97, 0x13fe), (-46, 0x02fe), (-41, 0x43)]:
        raise ValueError(f"Combined sword, shield and holy weapon order changed: {events}")
    print("Verified sword art, Pavise and holy weapon order")


def combined_attacks(core, source):
    """Record both real weapons together without consulting the bank.

    The last letter requests the next dispatch, which delimits the
    third attack. Include a spell on either side, two simultaneous
    spell loadouts, a pair of draining swords and two throwing axes.
    """
    roles, addresses = catalog(source)
    for p, q, n, first, other in [
            (0x13,0x0e,1,63,0), (0x02,0x13,2,0,63), (0x13,0x13,1,63,63),
            (0x13,0x8e,2,63,16), (0x8e,0x80,2,16,16),
            (0x0e,0x36,1,0,0), (0x37,0x03,2,0,0)]:
        scripts = ["AAaA", "AMaA", "MAaA", "MMaA", "MaaA", "MmaA", "AmmA",
                   "AmaA", "AamA", "AaaA", "MmAa", "MaMa", "AAMA", "MAMA"]
        if p == 0x0e:
            scripts = ["AMaA", "MAaA", "AadA", "MadA", "MmaA", "MMdA", "AMMA", "MAMA"]
        if q == 0x13:
            scripts += ["MbdA", "AadA", "MabA", "AMdA", "MAdA", "AAdA", "MMdA", "MmdA", "AabA"]
        for word in scripts:
            clips = capture(core, roles, addresses, p, q, n, word, "exchange", (first, other))
            if len(clips)!=3:
                raise ValueError(f"Expected three attacks for {word}")
            actions = []
            for clip in clips:
                event = signals(clip)
                digest = hashlib.sha256()
                for frame in clip["frames"]:
                    for obj in frame[:4]:
                        digest.update(struct.pack("<BhhB", *(obj or (255,0,0,0))))
                actions.append([len(clip["frames"]), event.get("impact",-1), event.get("dodge",-1),
                                event["request"], digest.hexdigest()])
            yield [case_id(p,q,n), first, other, word, actions]


def staff_scenes(core, source):
    """Measure every staff on Sigurd and four target-dependent variations.

    Warp on dragon riders and artillery skips complete object updates.
    Read the displayed OAM list independently of dispatch observations.
    """
    roles, _ = catalog(source)
    trials = [(pack, item, (1, 6, 0, 1)) for pack in STAFF for item in range(88, 103)]
    trials.extend((0x1b, 94, roles[target][1]) for target in (0x1c, 0x1d, 0x5c))
    trials.append((0x1b, 97, roles[0x1d][1]))
    for pack, item, patient in trials:
        caster = (*roles[pack][1][:3], item)
        amount = 1 if item == 98 else 3
        core.prepare(caster, patient, 1, [(amount << 8) | 2], False, 0 if item == 98 else 8)
        sprites, colors = hashlib.sha256(), hashlib.sha256()
        start = heal = None
        for tick in range(1400):
            _, events = core.sample(True)
            if start is None:
                if ("go", 0, 5) not in events:
                    continue
                start = tick
            else:
                sprites.update(characters(core, item == 92))
            colors.update(struct.pack("<15H", *core.body_palette(1)))
            if item in (88, 89, 90, 91, 98) and heal is None:
                if core.word(0xd67, 1) == (1 if item == 98 else 11):
                    heal = tick-start
            if ("effect", 42, 0) in events:
                core.sample()
                sprites.update(characters(core, item == 92))
                yield dict(pack=pack, caster=caster, target=patient, ticks=tick-start+1, heal=heal,
                           colors=colors.hexdigest(), sprites=sprites.hexdigest())
                break
        else:
            raise ValueError(f"Incomplete staff presentation {pack}/{item}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sources", type=Path)
    ap.add_argument("core", type=Path)
    ap.add_argument("--out", type=Path, help="write independent pose hashes for Godot tests")
    ap.add_argument("--left", type=Path, help="write independent hashes for all 42 left attacks")
    ap.add_argument("--duel", type=Path, help="write the unmodified prologue encounter")
    ap.add_argument("--joins", type=Path, help="write three-attack pose hashes for both weapons")
    ap.add_argument("--staves", type=Path, help="write independent staff palette and pixel hashes")
    args = ap.parse_args()
    ranges, events = load_cases(args.sources)
    missing = 0
    poses = []
    other_side = {}
    with TemporaryDirectory() as temp:
        observer = build_observer(Path(temp))
        for cold, cases in ((False, range(1, 17)), (True, range(17, 45))):
            core = Replay(args.sources, args.core.resolve(), observer, cold=cold)
            try:
                if cold:
                    core.third_turn()
                else:
                    duel = prologue(core)
                for case in cases:
                    actual, digest = observe(core, case, ranges[case], events[case])
                    diff = Counter(events[case]) - actual
                    poses.append(digest)
                    if args.left and CASES[case-1][3] != "S":
                        _, opposite = observe(core, case, ranges[case], events[case], left=True)
                        other_side[str(case)] = opposite
                    if diff:
                        print(f"Case {case} missing {list(diff.elements())}")
                        missing += sum(diff.values())
                if not cold:
                    check_counters(core)
                    check_skills(core)
                    if args.joins:
                        joins = list(combined_attacks(core, args.sources))
                    if args.staves:
                        staves = list(staff_scenes(core, args.sources))
            finally:
                core.close()
    print(f"Verified {486-missing}/486 markers across {len(events)} cases")
    if missing:
        raise SystemExit(1)
    print(f"Read {sum(row[0] for row in poses)} frames of poses and character pixels")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(poses, separators=(",", ":")) + "\n")
    if args.left:
        if len(other_side) != 42:
            raise ValueError("Incomplete left-opening sample")
        print(f"Read {sum(row[0] for row in other_side.values())} left-opening frames")
        args.left.parent.mkdir(parents=True, exist_ok=True)
        args.left.write_text(json.dumps(other_side, separators=(",", ":"))+"\n")
    if args.duel:
        args.duel.parent.mkdir(parents=True, exist_ok=True)
        args.duel.write_text(json.dumps(duel, indent=2, ensure_ascii=False)+"\n")
    if args.staves:
        args.staves.parent.mkdir(parents=True, exist_ok=True)
        args.staves.write_text(json.dumps(staves, separators=(",", ":"))+"\n")
        print("Staff tests", len(staves), "frames", sum(row["ticks"] for row in staves))
    if args.joins:
        args.joins.parent.mkdir(parents=True, exist_ok=True)
        args.joins.write_text(json.dumps(joins, separators=(",", ":"))+"\n")
        print("Three-attack tests", len(joins), "frames", sum(c[0] for row in joins for c in row[4]))


if __name__ == "__main__":
    main()
