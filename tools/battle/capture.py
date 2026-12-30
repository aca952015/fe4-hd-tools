"""Rebuild the controlled battle observations from the supplied sources.

A clip begins at the attack dispatcher. A following dummy command delimits
recovery. 'A', 'M', 'B', 'D' mean hit, miss, critical, lethal critical.
Lowercase selects the other fighter. A path is local to the first speaker.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import zipfile
import zlib

from build_figures import ROOT, one
from build_motion import EXCHANGE_SETS, NO_SIEGE_MISS_END, phase_change, read, signals
from replay import LeftOpening, Replay, build_observer

MAGIC = (0x13, 0x2a, 0x3c, 0x5d)
STAFF = (5, 18, 27, 41, 63)
DISTANT = (66, 71, 76, 82)
BOWS = (0x04, 0x22, 0x28, 0x34, 0x38, 0x5c)
DANCE = 0x5e
# A gender without a dedicated row can reach the last matching job
# entry. These three packs occur at distance one only with no weapon.
UNARMED = {0x10: (68, 6, 1, 0xffff), 0x1a: (68, 16, 0, 0xffff), 0x1e: (68, 18, 1, 0xffff)}
SPELLS = tuple(i for i in range(62, 85) if i not in DISTANT)
RESULT = {"A": 0x300, "B": 0x304, "D": 0x314, "M": 8}
SAMPLE_ITEM = {0: 1, 1: 28, 2: 40, 3: 49, 5: 31, 6: 45, 7: 62, 8: 88, 10: 13}


def catalog(source):
    available = {}
    addresses = {}
    for i in range(1, 7):
        with zipfile.ZipFile(one(source, f"FE4-0{i}-*.zip")) as archive:
            for path in archive.namelist():
                if path.startswith("data/M") and path.endswith(".json"):
                    addresses[int(path[6:8], 16)] = int(json.loads(archive.read(path))["rom"][1:], 16)
                if not path.endswith("/index.json"):
                    continue
                entry = json.loads(archive.read(path))
                role, mode = entry["figure"], entry["mode"]
                group, pack = int(mode["group"], 16), int(mode["pack"], 16)
                item = 58 if pack == 92 else SAMPLE_ITEM[group]
                # Zero invokes the unarmed fallback in the original.
                # Generic bowmen and artillery need a non-zero unit ID.
                available.setdefault(role["key"], {})[group] = (
                    pack, (int(role["person"] or "1", 16), int(role["job"], 16),
                           int(role["sex"] == "女"), item))
    selected = {}
    for key in sorted(available, key=lambda k: not k.startswith("person")):
        for group, (pack, role) in available[key].items():
            selected.setdefault((pack, group), role)
    roles = {}
    for (pack, group), role in sorted(selected.items()):
        roles.setdefault(pack, (group, role))
        if group == 0:
            roles[pack+128] = (0, (*role[:3], 15))
    return roles, addresses


def possible(roles, actor, distance):
    group = roles[actor][0]
    if actor >= 128:
        return distance == 2
    if group == 7:
        return distance <= 2
    if group == 3:
        return distance >= 3 if actor == 92 else distance == 2
    if group in (5, 6):
        return distance == 2
    return group < 3 and distance == 1


def matchups(roles):
    for n in (1, 2):
        for p, q in product(roles, repeat=2):
            if q == DANCE or not possible(roles, p, n):
                continue
            if n == 1 and (q >= 128 or roles[q][0] in (5, 6) and q not in UNARMED):
                continue
            yield p, q, n


def case_id(p, q, n):
    return f"{p:02x}{q:02x}{n}"


def flags(pack, distance):
    if pack >= 128 or pack in MAGIC:
        return 96
    return 32 if distance >= 2 else 0


def capture(core, roles, addresses, p, q, n, path, kind, item, damage=None, block=False, remaining=""):
    a, b = roles[p][1], roles[q][1]
    if n == 1 and q in UNARMED:
        b = UNARMED[q]
    ending = kind in ("settled", "fallen")
    if kind == "exchange" or ending:
        if item[0]:
            a = (*a[:3], item[0])
        if item[1]:
            b = (*b[:3], item[1])
    elif item:
        if kind == "return" or (kind == "extended" and path[-2].islower()):
            b = (*b[:3], item)
        else:
            a = (*a[:3], item)
    support = p in STAFF or p == DANCE
    special = kind in ("finish", "special", "siege")
    log = [int(c.islower()) | RESULT[c.upper()] | flags(q if c.islower() else p, n)
           for c in path+remaining]
    if damage is not None:
        pos = len(path)-(1 if ending else 2)
        log[pos] = (log[pos] & 255) | (damage << 8)
        if block:
            log.insert(pos, 0x02fe)
    if kind == "fallen":
        log[-1] |= 0x10
    if special:
        log = [0x302] if support else log+[0x300 | flags(p, n)]
    # The counter stops at zero. Leave exactly 99 points on the target
    # after earlier blows for a long counter measurement.
    target_hp, first_hp = (8 if p in STAFF else None), None
    if damage == 99:
        hp = 99 + sum(word >> 8 for word in log[:pos] if (word ^ log[pos]) & 1 == 0)
        if log[pos] & 1:
            first_hp = hp
        else:
            target_hp = hp
    core.prepare(a, b, n, log, p == DANCE, target_hp, first_hp)
    if not special and n < 3:
        if (core.word(0xb19, 3), core.word(0xb5c, 3)) != (addresses[p & 127], addresses[q & 127]):
            raise ValueError(f"Unexpected action pack in {case_id(p, q, n)}")
    result = []
    current = None
    last = [None, None]
    healing = False
    limit = len(path) if special or ending else len(path)-1
    for tick in range(119, 260+len(log)*1400):
        row, markers = core.sample()
        for name, slot, number in markers:
            start = name in ("normal", "crit", "crit2", "msword")
            if support:
                start = name == "go" and slot == 0 and number == (1 if p == DANCE else 5)
            if start:
                if current:
                    result.append(current)
                    if len(result) == limit:
                        if ending:
                            raise ValueError("Another attack was dispatched past the terminal command")
                        return result
                begin = tick
                current = dict(frames=[], camera=[], events=[], side=slot, kind=name)
            if current and name in ("go", "shoot", "spell", "aim", "hit", "impact", "dodge", "seq"):
                current["events"].append([tick-begin, name, slot, number])
            if current and name == "effect" and (support or (ending and len(result) == limit-1)):
                if slot == 42 and number == 0:
                    current["events"].append([tick-begin, "settle", 0, 0])
                elif ending and slot in (45, 54):
                    current["events"].append([tick-begin, "fall" if slot == 45 else "flash", slot, number])
        if current:
            if p in STAFF and not healing and core.word(0xd67, 1)==11:
                current["events"].append([tick-begin, "heal", 1, 3])
                healing = True
            if p == DANCE:
                row[1] = None
            if support and not markers and not any(row) and current["frames"]:
                # Warp on a dragon rider can skip a complete object
                # update. OAM still displays the previous list. An
                # individual actor leaving the stage is handled below.
                current["frames"].append(current["frames"][-1])
                current["camera"].append(current["camera"][-1])
                continue
            if special or n >= 3:
                # A ballista can show just one fighter at a time. Do not
                # carry poses across a cut between the two screens.
                # Some spells pan back only to prepare a subsequent attack.
                # Keep that camera channel even with no opposing response.
                scroll = core.word(0xaf9)-row[0][1] if row[0] and not support and n < 3 else 0
                current["frames"].append([*row, scroll])
                current["camera"].append(core.camera())
            else:
                for i in (0, 1):
                    row[i] = row[i] or last[i]
                if row[0] and row[1]:
                    current["frames"].append([*row, core.word(0xaf9)-row[0][1]])
                    current["camera"].append(core.camera())
            if (ending or support) and any(e[1] == "settle" for e in current["events"]):
                return [current] if ending else result+[current]
            if tick-begin >= (1400 if ending or support else 1100):
                if ending or support:
                    raise ValueError(f"No end event for {p:02x}{q:02x}{n} {kind} {path}")
                # A few airborne finishing strikes do not dispatch a
                # subsequent attack. Preserve their actual contact and fall.
                if kind == "finish" or (kind == "exchange" and len(result)+1 == limit
                                        and path[-2].upper() == "D" and "impact" in signals(current)):
                    current["frames"] = current["frames"][:signals(current)["impact"]+62]
                    return result+[current]
                if n >= 3 and p in BOWS and "dodge" in signals(current):
                    # Some normal bow packs never dispatch the dummy shot
                    # after a missed ballista on the target's screen.
                    rows = current["frames"]
                    last_move = max(i for i in range(1,len(rows)) if rows[i]!=rows[i-1])
                    current["frames"] = rows[:last_move+25]
                    return result+[current]
                break
        last = row[:2]
    return result


def patterns(p, q, n, reply):
    yield "normal", ("AaAa", "MaAa") if reply else ("AAAA", "MAAA")
    yield "extra", ("AAMAA", "DaA" if reply else "DAA", "BaA" if reply else "BAA")
    if reply:
        yield "reply", ("AmAa", "AbAa", "AdAa")
    yield "chain", ("AAAAAA", "AaaA", "MmmA", "MMAA") if reply else ("AAAAAA", "MMAA")
    more = ["AaAaAa", "AaMaA", "AmMA", "MmAa", "MaaA", "AaaAa", "AAaAa", "AMaA"] if reply else ["AMAA", "MMMA"]
    if reply and p < 128:
        more += ["AaBA", "AaDA", "AmBA", "AmDA"]
    if reply and q < 128:
        more += ["MbAA", "MdAA"]
    if p < 128:
        more += ["ABAA", "ADAA", "MBAA", "MDAA"]
    if n == 1 and p in (0x20, 0x21, 0x24, 0x39, 0x3a, 0x59):
        more += ["AAAAAAAAAAA", "MAAAAAA", "AMAAMA", "AAABAAA", "AAAADAA", "AAADAA"]
        if reply:
            more += ["AaAAAAAa", "AaaaaaA", "AmmmmmA"]
    yield "late", more


def base_tasks(roles):
    for p, q, n in matchups(roles):
        reply = possible(roles, q, n)
        for kind, paths in patterns(p, q, n, reply):
            yield p, q, n, kind, 0, paths
        if reply and flags(q, n) == 96:
            for item in (range(16, 20) if q >= 128 else SPELLS[1:]):
                yield p, q, n, "return", item, ("AaA", "AmA")


def link_tasks(roles):
    """Record changes of speaker after two hits, misses or mixed contacts."""
    for p, q, n in matchups(roles):
        paths = []
        if possible(roles, q, n):
            paths += ["MAAA", "AMAA", "MmaA", "AamA", "AadA", "MadA", "AmmA", "MMaA", "MMdA",
                      "AmaA", "MamA", "MAaA", "MAmA", "AAmA", "AMmA", "MMmA", "AabA", "MabA"]
            if q >= 128:
                paths.append("MbAA")
        if p >= 128:
            paths += ["ABAA", "MBAA"]
        if paths:
            yield p, q, n, "links", 0, paths


def supplements(roles):
    for p in MAGIC+(0x8e,):
        for n in ([2] if p >= 128 else [1, 2, 3]):
            for item in (range(15, 20) if p >= 128 else DISTANT if n == 3 else SPELLS):
                for path in ("AA", "MA"):
                    yield p, 54, n, "special", item, [path]
    for item in range(58, 62):
        for path in ("AA", "MA", "BA", "DA"):
            yield 92, 54, 3, "special", item, [path]
    # Staffs use the recipient's close-up model, even for distant
    # recovery. Return and Warp can differ by a tick between targets.
    for q, (group, _) in roles.items():
        if q >= 128 or q == DANCE or (group in (5, 6) and q not in UNARMED):
            continue
        for p in STAFF:
            for item in range(88, 103):
                yield p, q, 1, "special", item, ["A"]
    yield DANCE, 54, 1, "special", 13, ["A"]
    for item in (*DISTANT, 58):
        for p in (BOWS if item == 58 else MAGIC):
            for q in sorted(k for k in roles if k < 128 and k != DANCE):
                # Four bow animations end after a missed long-range shot.
                # In those clips the original controller never requests a
                # second critical, even with another attack in the log.
                paths = ["AA", "MA", "AM", "MM", "BA", "DA", "AB", "AD"]
                if p not in NO_SIEGE_MISS_END:
                    paths += ["MB", "MD"]
                for path in paths:
                    yield p, q, 3, "siege", item, [path]
    for p in (0x0e, 0x0f, 0x20, 0x21, 0x00, 0x01):
        for path in ("AaAaAa", "AmAaAa", "AAaAA", "AAAAaA", "AaMA", "AmMA", "AamA",
                     "AaDA", "AaBA", "AmBA", "AmDA", "AaaAA", "AaAAa", "ABAA", "ADAA"):
            yield p, 54, 1, "plays", 0, [path]


def extra_tasks(out):
    for path in sorted(out.glob("*.normal")):
        key = path.stem
        p, q, n = int(key[:2],16), int(key[2:4],16), int(key[4])
        if p not in MAGIC and p < 128:
            continue
        reply = "AaAa" in read(path)
        for item in (range(16, 20) if p >= 128 else SPELLS[1:]):
            for script in (("AaA", "MaA") if reply else ("AAA", "MAA")):
                yield p, q, n, "cast", item, [script]
    for f in sorted(out.glob("*.extra")):
        if not any(s.startswith("D") for s in read(f)):
            yield int(f.stem[:2], 16), int(f.stem[2:4], 16), int(f.stem[4]), "finish", 0, ["D"]


def spell_chains(roles):
    """Measure both actors in every pairing. Identical caster trajectories
    on a hit do not imply identical target poses or timing on an evade."""
    for p, q, n in matchups(roles):
        reply = possible(roles, q, n)
        scripts = []
        if p in MAGIC or p >= 128:
            scripts += ["AMA", "MMA"]
            if reply:
                scripts += ["AaMa", "AmMA", "AAAA", "MAA", "AaAa", "MaAa", "AmAa"]
            if p in MAGIC:
                scripts += ["BAA", "DAA", "ABA", "ADA"]
                if reply:
                    scripts += ["Ba", "Da", "AaBA", "AaDA", "AmBA", "AmDA"]
        if reply and (q in MAGIC or q >= 128):
            scripts += ["MaA", "MmA", "AaaA", "AamA", "MmmA"]
            if q in MAGIC:
                scripts += ["AbA", "AdA"]
        # Group the 121,552 distinct inputs into 11,432 files per side.
        # The last real speaker (before the dummy) determines the item.
        by_item = {}
        for script in scripts:
            source = q if script[-2].islower() else p
            for item in (range(16, 20) if source >= 128 else SPELLS[1:]):
                by_item.setdefault(item, []).append(script)
        for item, paths in by_item.items():
            yield p, q, n, "extended", item, tuple(sorted(paths))


def combinations(roles):
    """Complete the three-strike hit/miss combinations, including spells.

    In a double cast followed by an enemy response the opponents can
    start closer together than in a double cast with no possible reply.
    A miss also moves the target to a different starting position for
    the next action. Record these separately from the isolated casts.
    """
    for p, q, n in matchups(roles):
        reply = possible(roles, q, n)
        primary = range(16, 20) if p >= 128 else SPELLS[1:] if p in MAGIC else ()
        secondary = range(16, 20) if q >= 128 else SPELLS[1:] if q in MAGIC else ()
        common = ["AMMA", "MAMA"]
        if reply:
            common += ["MMMA", "MaMa", "MmMa", "AMdA", "MAdA", "AAdA", "MmdA"]
        yield p, q, n, "rhythm", 0, common
        for item in primary:
            spells = ["AAMA", "AMAA", "AMMA", "MAAA", "MAMA", "MMAA", "MMMA"]
            if reply:
                spells += ["AAa", "AMa", "MAa", "MMa", "MmAa", "MaMa", "MmMa"]
            else:
                spells.append("AAAA")
            if p in MAGIC:
                spells += ["MBA", "MDA", "BDA"]
            yield p, q, n, "caster", item, spells
        if reply:
            for item in secondary:
                replies = ["MaaA", "AmaA", "MmaA", "AmmA", "MamA", "AAaA", "AMaA",
                           "MAaA", "MMaA", "AAmA", "AMmA", "MAmA", "MMmA"]
                if q in MAGIC:
                    replies += ["MbA", "MdA", "AadA", "MadA", "AabA", "MabA",
                                "AAdA", "AMdA", "MAdA", "MMdA", "MmdA"]
                yield p, q, n, "counter", item, replies
        if reply and (p >= 128 or p in MAGIC) and (q >= 128 or q in MAGIC):
            # An Earth Sword or Nosferatu can leave a fractional camera
            # position. When both sides drain HP, record them together.
            words = []
            for a, b, c in product("AM", repeat=3):
                words += [a+b+c.lower()+"A", a+b.lower()+c.lower()+"A", a+b.lower()+c+"a"]
            yield p, q, n, "drains", 0, words


def combination(core, roles, addresses, task):
    p, q, n, kind, item, scripts = task
    gear = "return" if kind == "counter" else "cast"
    if kind == "drains":
        gear = "exchange"
        item = tuple(16 if actor >= 128 else 78 for actor in (p, q))
    table = {}
    for script in scripts:
        clips = capture(core, roles, addresses, p, q, n, script, gear, item)
        if len(clips) != len(script)-1:
            raise ValueError(f"Truncated combination {task}: {script}")
        if kind == "drains":
            if script[1].islower():
                branch = ("<" if script[2].islower() else "") + script[:2]
                if table.setdefault(branch, clips[1])["frames"] != clips[1]["frames"]:
                    raise ValueError(f"Inconsistent drain counter {task}: {script}")
            table[script[:-1]] = clips[-1]
        elif kind == "caster" and script[-1].islower() and script[1].isupper():
            # A pair of spells before a counter. Store the common
            # opening once and preserve both possible second attacks.
            prefix = ">" + script[0]
            if table.setdefault(prefix, clips[0])["frames"] != clips[0]["frames"]:
                raise ValueError(f"Inconsistent spell opening {task}: {script}")
            table["<" + script[:-1]] = clips[-1]
        else:
            table[script[:-1]] = clips[-1]
    return table


def full_exchanges():
    # Include concrete combinations of two non-default spells, and the
    # complete interleaving of a miss, a counter and any further actions.
    all_keys = set()
    for name in EXCHANGE_SETS:
        all_keys.update(json.loads((ROOT/f"validation/battle/{name}.json").read_text()))
    for key in sorted(all_keys):
        pair, first, second, path = key.split("_")
        yield (int(pair[:2], 16), int(pair[2:4], 16), int(pair[4]), "exchange",
               (int(first), int(second)), [path+"A"])


def single_tasks(roles):
    """A decision to end the duel can change the camera before contact.

    Sample a whole single attack for every legal attacking pack and every
    passive target pack, including the actual spell rather than a proxy.
    """
    for p, q, n in matchups(roles):
        items = range(15, 20) if p >= 128 else SPELLS if p in MAGIC else (0,)
        for item in items:
            yield p, q, n, "solo", item, ()
    for item in (*DISTANT, 58):
        for p in (BOWS if item == 58 else MAGIC):
            for q in sorted(k for k in roles if k < 128 and k != DANCE):
                yield p, q, 3, "solo", item, ()


def single_attack(core, roles, addresses, task):
    p, q, n, _, item, _ = task
    gear = (item, 0)
    data = {}
    # When used as a ballista, four ordinary archer scripts have no
    # return to the text phase on a miss. Keep their observed dodge from
    # the siege trials. Never claim a terminal event for those commands.
    for mark in ("ABD" if n == 3 and p in NO_SIEGE_MISS_END else "AMBD"):
        args = core, roles, addresses, p, q, n, mark
        cases = {}
        if mark != "D":
            cases["settled"] = capture(*args, "settled", gear)[0]
        if mark in "AD":
            cases["fallen"] = capture(*args, "fallen", gear)[0]
        if mark in "AB":
            cases["zero"] = capture(*args, "settled", gear, 0)[0]
            cases["block"] = capture(*args, "settled", gear, 0, True)[0]
        if mark != "M":
            cases["full"] = capture(*args, "fallen" if mark in "AD" else "settled", gear, 99)[0]
            if mark == "A" and phase_change(cases):
                cases["max_settled"] = capture(*args, "settled", gear, 99)[0]
        data[mark] = cases
    return data


def endings():
    # Without a dummy next command, observe the actual end of the action,
    # including the second camera pan after catching a returning axe.
    for p, q, n, _, items, words in full_exchanges():
        yield p, q, n, "ending", items, [words[0][:-1]]


def finish_pair(core, roles, addresses, task):
    p, q, n, _, items, words = task
    script = words[0]
    last = script[-1].upper()
    result = {}
    if last != "D":
        result["settled"] = capture(core, roles, addresses, p, q, n, script, "settled", items)[0]
    if last in ("A", "D"):
        result["fallen"] = capture(core, roles, addresses, p, q, n, script, "fallen", items)[0]
    return result


def recoveries():
    # Damage, zero damage and Pavise each have a different reaction.
    # Keep the rest of the exchange in the command buffer. Even a late
    # reply can change the starting distance of the first caster.
    for p, q, n, _, items, words in full_exchanges():
        path = words[0][:-1]
        for i, mark in enumerate(path):
            if mark.upper() != "M":
                yield p, q, n, "recovery", items, (path[:i+1], path[i+1:])


def recovery_pair(core, roles, addresses, task):
    p, q, n, _, items, (prefix, tail) = task
    mark = prefix[-1].upper()
    args = core, roles, addresses, p, q, n, prefix+tail[:1]
    rest = tail[1:]+"A" if tail else ""
    kind = "exchange" if tail else "settled"
    # At 99 points the HP counter can keep the next command waiting
    # past the end of nearly every weapon's own recovery.
    ending = "fallen" if not tail and mark in ("A", "D") else kind
    result = {"full": capture(*args, ending, items, 99, remaining=rest)[-1]}
    if mark != "D":
        result["zero"] = capture(*args, kind, items, 0, remaining=rest)[-1]
        result["block"] = capture(*args, kind, items, 0, True, rest)[-1]
    return result


def palette_curve(steps, base, samples, label):
    for tick, lookup in enumerate(steps):
        for old, new in zip(base, samples[tick]):
            for shift in (0, 5, 10):
                level, value = (old >> shift) & 31, (new >> shift) & 31
                if lookup[level] not in (None, value):
                    raise ValueError(f"Inconsistent {label} component at tick {tick}")
                lookup[level] = value


def measure_revival(core, roles):
    """The fallen unit reappears in silhouette, then recovers its palette."""
    curves = [[None]*32 for _ in range(881)]
    patients = [actor for pack, (group, actor) in roles.items()
                if pack < 128 and group in (0, 1, 2, 3, 7)]
    for pack in STAFF:
        caster = (*roles[pack][1][:3], 98)
        for actor in patients if pack == 63 else [roles[54][1]]:
            core.prepare(caster, actor, 1, [0x102], False, 0)
            appear = None
            samples = []
            for tick in range(1400):
                row, _ = core.sample()
                if row[1] and appear is None:
                    appear = tick
                if core.word(0xd67, 1) == 1:
                    break
                samples.append(core.body_palette(1))
            else:
                raise ValueError(f"Missing resurrection marker for {actor}")
            if appear != tick-397 or len(samples) <= len(curves):
                raise ValueError(f"Unexpected Valkyrie timing for {actor}")
            palette_curve(curves, samples[-len(curves)-1], samples[-len(curves):], "rise")
    return curves


def measure_tones(args, adapter, roles):
    """Measure the 5-bit component response, independent of the actor's colors."""
    core = Replay(args.sources, args.core, adapter)
    curves = {"hit": [[None]*32 for _ in range(26)], "fall": [[None]*32 for _ in range(116)]}
    lord, axe = (1, 6, 0, 1), (69, 38, 0, 40)
    tests = [(lord, axe, 1, [word]) for word in (0, 8, 0x300, 0x304, 0x314)]
    tests += [(lord, axe, 1, [0x02fe, 0]), ((10, 52, 0, 62), axe, 2, [0x370]),
              ((1, 6, 0, 19), axe, 2, [0x370]), ((440, 8, 0, 44), axe, 2, [0x330])]
    tests += [(lord, enemy, 1, [0x310]) for pack, (group, enemy) in roles.items()
              if pack < 128 and group in (0, 1, 2, 3, 7)]
    try:
        for first, second, distance, log in tests:
            core.prepare(first, second, distance, log, False)
            start = {}
            samples = []
            for tick in range(1200):
                _, events = core.sample()
                for name, slot, _ in events:
                    if name in ("impact", "dodge"):
                        start["hit"] = tick
                    elif name == "effect" and slot == 45:
                        start["fall"] = tick
                if start and any(k == "effect" and s == 42 for k, s, _ in events):
                    break
                samples.append(core.body_palette(1))
            else:
                raise ValueError(f"Missing color sequence for {second}")
            base = samples[start["hit"]-1]
            if log[-1] in (0, 8):  # zero, blocked, missed
                if any(p != base for p in samples[start["hit"]:]):
                    raise ValueError("Unexpected flash on a non-damaging action")
                continue
            for key, at in start.items():
                palette_curve(curves[key], base, samples[at:], key)
        curves["rise"] = measure_revival(core, roles)
    finally:
        core.close()
    maps = [list(range(32))]
    result = {"maps": maps}
    for key, steps in curves.items():
        result[key] = []
        for values in steps:
            if None in values:
                raise ValueError(f"Incomplete {key} palette coverage")
            if values not in maps:
                maps.append(values)
            result[key].append(maps.index(values))
    save_capture(args.out/"tones.colors", result)


def destination(out, task):
    p, q, n, kind, item, paths = task
    name = case_id(p, q, n)
    if kind in ("solo", "extended", "rhythm", "caster", "counter", "drains"):
        return out/f"{name}_{item}.{kind}"
    if kind in ("exchange", "ending", "recovery"):
        word = paths[0][:-1] if kind == "exchange" else paths[0]
        if kind == "recovery":
            word += "/"+paths[1]
        tag = word.encode("ascii").hex()
        return out/f"{name}_{item[0]}_{item[1]}_{tag}.{kind}"
    if kind in ("plays", "cast", "finish", "special", "siege", "return"):
        suffix = "reply" if kind == "return" else paths[0]
        if kind == "plays":
            # Script case is significant even on a case-insensitive volume.
            suffix = suffix.encode("ascii").hex()
        name += f"_{item}_" + suffix
    return out / (name+"."+kind)


def save_capture(dest, data):
    # Never treat a partially written run as a finished measurement.
    temp = dest.with_suffix(dest.suffix+".tmp")
    temp.write_bytes(zlib.compress(json.dumps(data, separators=(",", ":")).encode(), 3))
    temp.replace(dest)


def pending(out, task, repair):
    path = destination(out, task)
    if not path.exists():
        return True
    if not repair:
        return False
    if task[3] == "return":
        clips = read(path)
        return any(len(clips.get(script, [])) < 2 for script in task[5])
    if task[3] == "solo":
        cases = read(path)["A"]
        return "max_settled" not in cases and phase_change(cases)
    if task[3] == "special" and task[0] in STAFF+(DANCE,):
        return "settle" not in signals(read(path)["A"][0])
    return False


def batch(args, adapter, roles, addresses, tasks):
    core = Replay(args.sources, args.core, adapter)
    if args.left:
        core = LeftOpening(core)
    try:
        for idx, task in enumerate(tasks):
            if idx and idx % 500 == 0:
                print(idx, "/", len(tasks), task[3], flush=True)
            p, q, n, kind, item, paths = task
            if kind == "solo":
                save_capture(destination(args.out, task), single_attack(core, roles, addresses, task))
                continue
            if kind in ("rhythm", "caster", "counter", "drains"):
                save_capture(destination(args.out, task), combination(core, roles, addresses, task))
                continue
            if kind == "ending":
                save_capture(destination(args.out, task), finish_pair(core, roles, addresses, task))
                continue
            if kind == "recovery":
                save_capture(destination(args.out, task), recovery_pair(core, roles, addresses, task))
                continue
            data = {}
            for path in paths:
                result = capture(core, roles, addresses, p, q, n, path, kind, item)
                if kind == "exchange":
                    if len(result) != len(path)-1:
                        raise ValueError(f"Truncated exchange {task}: {len(result)}")
                    data[path[:-1]] = result
                elif kind == "links":
                    if len(result) != len(path)-1:
                        raise ValueError(f"Truncated continuation {task}: {path}")
                    data[path] = result
                elif kind == "extended":
                    if len(result) != len(path)-1:
                        raise ValueError(f"Truncated spell chain {task}: {len(result)}")
                    # Save only casts by the requested speaker. Drop prior
                    # hits which would otherwise mask a distinct opening.
                    keep = [len(result)-1]
                    if path in ("AAAA", "MAA", "BAA", "DAA"):
                        keep = range(len(result))
                    data[path] = {}
                    for pos in keep:
                        tag = path[:pos+1]
                        if pos == 0 and path[1].isupper():
                            tag = "!"+tag
                        data[path][tag] = result[pos]
                elif result:
                    data[path] = result
            if not data:
                raise ValueError(f"No complete clips for {task}")
            save_capture(destination(args.out, task), data)
    finally:
        core.close()
    return len(tasks)


def attract(sources, library, adapter, addresses, out):
    """Read the two title-screen fights from a zero-input cold boot."""
    core = Replay(sources, library, adapter, cold=True)
    try:
        previous = 0
        for name, begin, length, packs in (("swords", 8684, 672, [0x21,0x25]),
                                            ("magic", 12031, 910, [0x1c,0x3c])):
            core.run(begin-previous)
            core.watch.consume()
            if [core.word(i, 3) for i in (0xb19,0xb5c)] != [addresses[i] for i in packs]:
                raise ValueError(f"Unexpected opening packs: {name}")
            roles = [[core.word(field+side) for field in (0x4ebf,0x4ec1,0x4edd,0x4ec5)]
                     for side in (0,0x60)]
            poses = []
            actions = []
            for tick in range(length):
                row, markers = core.sample()
                poses.append(row)
                for kind, slot, value in markers:
                    if kind in ("normal","crit","crit2","msword"):
                        actions.append(dict(start=tick, slot=slot, damage=value>>8,
                                            critical=kind.startswith("crit"), release=-1))
                    elif kind in ("spell","shoot"):
                        actions[-1]["release"] = tick
                    elif kind in ("impact","dodge"):
                        actions[-1].update(contact=tick, hit=kind=="impact")
            if not all("contact" in a for a in actions):
                raise ValueError(f"Missing title markers: {name}")
            data = dict(packs=packs, roles=roles, poses=poses, actions=actions)
            save_capture(out/(name+".demo"), data)
            previous = begin+length
    finally:
        core.close()


def third_turn(args, adapter, roles, addresses):
    """Repeat the three time-sensitive spell studies at their original turn."""
    studies = [(0x3c, (10,52,0,67)), (0x3c, (10,52,0,68)), (0x98, (470,17,1,16))]
    if all((args.out/f"{p:02x}362_{role[-1]}.turn3").exists() for p,role in studies):
        return
    core = Replay(args.sources, args.core, adapter, cold=True)
    try:
        core.third_turn()
        if args.left:
            core = LeftOpening(core)
        for pack, actor in studies:
            fighters = {**roles, pack:(roles[pack][0],actor), 54:(2,(69,38,0,40))}
            scripts = ["AAAA", "MAA", "AMA", "MMA"]
            if pack in MAGIC:
                scripts += ["BAA","DAA","ABA","ADA"]
            data = {}
            for word in scripts:
                clips = capture(core, fighters, addresses, pack, 54, 2, word, "cast", actor[-1])
                if len(clips)!=len(word)-1:
                    raise ValueError(f"Incomplete third-turn sequence {pack}:{word}")
                data[word] = clips
            output = args.out/f"{pack:02x}362_{actor[-1]}.turn3"
            save_capture(output, data)
    finally:
        core.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sources", type=Path)
    ap.add_argument("core", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--probe", action="store_true", help="measure a small cross-section only")
    ap.add_argument("--repair", action="store_true", help="recheck incomplete response sequences")
    ap.add_argument("--side", choices=("both", "left", "right"), default="both",
                    help="measure the opening from either side or both")
    args = ap.parse_args()
    args.core = args.core.resolve()
    if args.workers < 1 or ROOT in args.out.resolve().parents or args.out.resolve() == ROOT:
        ap.error("Use at least one worker and an output directory outside the repository")
    args.out.mkdir(parents=True, exist_ok=True)
    roles, addresses = catalog(args.sources)
    if sum(1 for _ in matchups(roles)) != 2080:
        raise ValueError("Expected 2080 near and mid-range matchups")
    for left in (False, True):
        if args.side != "both" and left != (args.side == "left"):
            continue
        run = argparse.Namespace(**vars(args), left=left)
        if left:
            run.out = args.out/"left"
            run.out.mkdir(exist_ok=True)
        measure(run, roles, addresses)


def measure(args, roles, addresses):
    tasks = list(base_tasks(roles)) + list(supplements(roles)) + list(link_tasks(roles))
    if args.left:
        # Staves and dance have no left-attack command in the battle log.
        tasks = [t for t in tasks if t[0] not in STAFF+(DANCE,)]
    if args.probe:
        tasks = [t for t in tasks if (t[:3] in [(14,54,1), (32,54,1), (16,55,2)]
                 and t[3] in ("normal","reply","chain")) or
                 (t[3] == "special" and t[1] == 54 and t[0] in (60,63,94) and t[4] in (13,62,88))]
    with TemporaryDirectory() as temp:
        adapter = build_observer(Path(temp))
        if not args.probe and not args.left and (not (args.out/"swords.demo").exists() or not (args.out/"magic.demo").exists()):
            attract(args.sources, args.core, adapter, addresses, args.out)
        if not args.probe:
            third_turn(args, adapter, roles, addresses)
            if not args.left and (not (args.out/"tones.colors").exists() or "rise" not in read(args.out/"tones.colors")):
                measure_tones(args, adapter, roles)
        for stage in range(1 if args.probe else 8):
            if stage == 1:
                tasks = list(extra_tasks(args.out))
            elif stage == 2:
                tasks = list(spell_chains(roles))
            elif stage == 3:
                tasks = list(full_exchanges())
            elif stage == 4:
                tasks = list(endings())
            elif stage == 5:
                tasks = list(recoveries())
            elif stage == 6:
                tasks = list(single_tasks(roles))
            elif stage == 7:
                tasks = list(combinations(roles))
            remaining = [t for t in tasks if pending(args.out, t, args.repair)]
            if not remaining:
                continue
            print("Measuring", len(remaining), "matchup files",flush=True)
            count = min(args.workers, len(remaining))
            run = partial(batch, args, adapter, roles, addresses)
            with ProcessPoolExecutor(count) as pool:
                parts = [remaining[k::count] for k in range(count)]
                print("Measured", sum(pool.map(run, parts)), "matchup files", flush=True)


if __name__ == "__main__":
    main()
