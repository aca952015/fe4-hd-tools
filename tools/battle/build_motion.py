"""Pack the two actors' observed poses, camera movement and equipment tracks.

Input is the event log produced by capture.py. No render targets, audio,
CPU state, addresses, code or game saves are needed by the playback system.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import struct
import zlib

ROOT = Path(__file__).resolve().parents[2]
PAGE_SIZE = 1 << 16
POSE = struct.Struct("<HI")       # tick, layout:8 / flip:1 / x:10 / y:10 / dx:3
# Most of the movement during a camera pan is a fixed integral number
# of pixels per tick. Any other movement retains individual samples.
STEPS = (0, -3, 4, -4, 3, 2, 8, -2)
STEP_ID = {v: i for i, v in enumerate(STEPS)}
X_MASK = 1023 << 9
CLIP = struct.Struct("<HHhhBBBBH6I")  # clock, requests, hold, four objects, aim, field scroll
OFFSET = struct.Struct("<I")
# Four rows per matchup (AMBD). Two ending offsets, flash, collapse,
# HP threshold and hold index, followed by zero damage and shield offsets.
SINGLE = struct.Struct("<IIhhHHII")
HIDDEN = (255, 0, 0, 0)
ORDER = ("normal", "extra", "reply", "chain", "finish", "plays",
         "cast", "special", "siege", "return", "late", "links")
EXCHANGE_SETS = ("standard", "extended", "v13", "mounted", "ranged", "camera_paths", "v16", "camera_turns")
NO_SIEGE_MISS_END = (0x04, 0x28, 0x34, 0x38)


def read(path):
    return json.loads(zlib.decompress(path.read_bytes()))


def encoded(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True).encode()


def unpack_bank(packed, meta):
    """Read back every page, including the final partial page."""
    offsets = meta["pages"]
    if meta["version"] != 10 or meta["page_bytes"] != PAGE_SIZE or offsets[-1] != len(packed):
        raise ValueError("Invalid motion bank index")
    directory = zlib.decompress(packed[:offsets[0]])
    raw = bytearray()
    for start, end in zip(offsets, offsets[1:]):
        page = zlib.decompress(packed[start:end])
        if len(page) != min(PAGE_SIZE, meta["size"]-len(raw)):
            raise ValueError(f"Truncated page at {start}")
        raw.extend(page)
    if OFFSET.unpack_from(raw)[0] != len(raw) or len(directory) != meta["directory_bytes"]:
        raise ValueError("Invalid motion bank length")
    return bytes(raw), json.loads(directory)


def signals(d):
    events = {}
    for tick, name, slot, value in d["events"]:
        if name == "go" and slot == d["side"]:
            events.setdefault("request" if "request" not in events else "secondary", value)
        elif name == "go":
            events.setdefault("response", value)
        elif name in ("shoot", "spell", "aim", "impact", "hit", "dodge", "heal", "settle", "flash", "fall"):
            events.setdefault(name, tick)
    return events


def canonical(mark):
    return mark.translate(str.maketrans("BDbd", "AAaa"))


def phase_change(cases):
    # A spell can cross a tick boundary before impact or while the effect
    # finishes. In either case preserve the whole maximum-HP trial.
    events = {name: signals(c) for name, c in cases.items()}
    if len({e["impact"] for e in events.values()}) > 1:
        return True
    base = events.get("fallen", events.get("settled"))
    end = base["flash"]-3 if "flash" in base else base["settle"]-6
    return events["full"]["settle"]-base["settle"] != max(0, 99-(end-base["impact"]))


def final_pose(rows, contact, camera):
    """Remove only the final pan preparing a subsequent speaker.

    After a counter the next speaker can be on *either* side. A dodge can
    also move the first actor without moving the camera. Walk backwards
    through a rigid pan of both actors at three columns per tick, stopping
    at the catch of a returning axe or any independent character motion.
    The clamp can shorten the last stride or leave one stationary tick.
    """
    last = len(rows)-1
    pos = last
    if pos > contact and camera[pos] == camera[pos-1]:
        pos -= 1
    direction = 0
    while pos > contact:
        step = camera[pos]-camera[pos-1]
        if not step or abs(step) > 3 or (direction and step != direction):
            break
        a, b = rows[pos-1], rows[pos]
        if any(a[2:4]) or any(b[2:4]):
            break
        if any(not old or not new or old[1]-new[1] != step for old, new in zip(a[:2], b[:2])):
            break
        direction = 3 if step > 0 else -3
        pos -= 1
    return pos if direction else last


def segments(changes):
    """Collapse only exact arithmetic runs with identical y, flip and layout.

    Always emit the end point. A later seek, or a staff action waiting for
    the HP counter, must see a stationary final pose.
    """
    out = bytearray()
    i = 0
    while i < len(changes):
        tick, data = changes[i]
        code = 0
        end = i + 1
        if end + 1 < len(changes):
            t, next_data = changes[end]
            delta = next_data - data
            if t == tick + 1 and not (data ^ next_data) & ~X_MASK:
                code = STEP_ID.get(delta >> 9, 0)
                if code:
                    while end + 1 < len(changes):
                        at, value = changes[end + 1]
                        if (at != t + 1 or value != next_data + delta or
                                (data ^ value) & ~X_MASK):
                            break
                        end += 1
                        t, next_data = at, value
                    if end == i + 1:
                        code = 0
        out.extend(POSE.pack(tick, data | (code << 29)))
        i = end
    return struct.pack("<H", len(out)//POSE.size) + bytes(out)


def verify_track(value, rows, obj):
    """Independently decode every tick, including invisible projectiles."""
    pos = 0
    state = None
    step = 0
    for at, packed in POSE.iter_unpack(value[2:]):
        for i in range(pos, at):
            if rows[i][obj] != state:
                raise ValueError(f"Track {obj} mismatch at tick {i}")
            if step:
                state[1] += step
        frame, flip = packed & 255, (packed >> 8) & 1
        x, y = ((packed >> 9) & 1023)-256, ((packed >> 19) & 1023)-256
        state = None if frame == 255 else [frame, x, y, flip]
        step = STEPS[packed >> 29]
        pos = at
    if step or any(row[obj] != state for row in rows[pos:]):
        raise ValueError("Track tail mismatch")


def dodge_offsets(rows, camera, evade, victim):
    """Track the world point vacated by a dodge through any camera pan."""
    before = max(0, evade-1)
    if not rows[before][victim]:
        before = evade
    initial = rows[before][victim]
    world_x = initial[1] + camera[before]
    offsets = [[None] for _ in range(evade)]
    for tick,row in enumerate(rows[evade:],evade):
        actor = row[victim]
        delta = None
        if actor:
            dx = world_x - camera[tick] - actor[1]
            dy = initial[2] - actor[2]
            if dx or dy:
                delta = [0, dx, dy, 0]
        offsets.append([delta])
    return offsets


# Pre-camera captures stored world X minus OBJ X, which includes the
# first actor's local displacement. These are the two dodge scripts
# that also move the reference point, measured in first-speaker order.
_FOOT_HIT = (0x20, 0x21, 0x22, 0x39, 0x3a, 0x3c, 0x59, 0x5d)
_CASTER_DODGE = {
    0x3c: (3, (5, 10, 14, 18, 11, 24)),
    0x5d: (9, (2, 2, -2, -2, 2, 4, -2, -6, 2, 8, -2, -10, 2, 12, -2, -14,
               2, 16, -2, -18, 0, 18, 0, -20, 0, 20, 2, -18, -2, 18, 2, -16,
               -2, 14, 2, -12, -2, 10, 4, -6, -4, 4, 0, -4)),
}


def legacy_camera(pair, tag, rows, events):
    """Recover the field origin for archived one- and two-tile clips.

    New measurements always use the independent scroll word. In the older
    ones, avoid applying recoil to both the sprite and the landscape.
    """
    actor, foe = int(pair[:2], 16) & 127, int(pair[2:4], 16)
    rest = 2 if actor in (0x39, 0x59) else -2 if actor in _FOOT_HIT else 3
    bias = rest if any(c in "abd" for c in tag[:-1]) else 0
    raw = [r[4] % 256 for r in rows]
    pan = [x-bias for x in raw]
    if tag[-1] in "abd" and "impact" in events:
        hit = events["impact"]
        direction = -1 if rows[hit][0][1] < rows[hit][1][1] else 1
        recoil = (-3, -3, -3, 3, 3, 3) + ((-2, -2) if actor in _FOOT_HIT else ())
        # A melee blow or a spell updates the victim on the following tick.
        start = hit + int(pair[4]=="1" or foe in (0x13, 0x2a, 0x3c, 0x5d) or foe>=128)
        for i in range(start, len(rows)):
            step = recoil[i-start] if i-start < len(recoil) else rest
            pan[i] = raw[i]-direction*step
    if tag[-1]=="m" and actor in _CASTER_DODGE:
        delay, track = _CASTER_DODGE[actor]
        first = events["dodge"]+1
        for i, delta in enumerate(track, events["dodge"]+delay):
            if i >= len(rows):
                break
            if actor==0x3c:
                # The backstep stops at world column 400. The fifth
                # drawing moves the local anchor ten columns forward.
                room = 400-rows[first][0][1]-raw[first]-(10 if i==first+6 else 0)
                delta = min(delta, max(0, room))
            if actor==0x5d and i==len(rows)-1 and rows[i][0][0]==1:
                delta = 0
            pan[i] = raw[i]-delta
    if tag[-1]=="D" and actor in (0x21, 0x39, 0x59) and pair[4]=="1":
        # These finishing lunges move the attacker past the opponent.
        # The opponent is stationary in world space up to contact.
        target = pan[0]+rows[0][1][1]
        for i in range(events["impact"]):
            pan[i] = target-rows[i][1][1]
    return [min(192, max(64, x)) for x in pan]


class Writer:
    def __init__(self, shared=None):
        # The directions have separate lookup rows but can reference
        # identical tracks and clips. Keep a single paged address space.
        self.raw = shared.raw if shared else bytearray(4)
        self.left = None
        self.tables = defaultdict(dict)
        self.exchanges = {}
        self.endings = {}
        self.recovery = {}
        self.reactions_by_turn = {}
        self.singles = {}
        self.phases = {}
        self.pan_right = []
        self.tones = {}
        self.demos = {}
        self.cache = shared.cache if shared else {}
        self.checks = Counter()
        self.layouts = shared.layouts if shared else defaultdict(set)

    def emit(self, value):
        if value not in self.cache:
            # Index entries, clips, per-attack records and entire object
            # tracks are indivisible. One read always needs just one page.
            if len(value) > PAGE_SIZE:
                raise ValueError("One motion record exceeds a page")
            remaining = PAGE_SIZE-len(self.raw)%PAGE_SIZE
            if len(value) > remaining:
                self.raw.extend(bytes(remaining))
            self.cache[value] = len(self.raw)
            self.raw.extend(value)
        return self.cache[value]

    def track(self, rows, obj, pack, metric="aim_ticks"):
        changes = []
        last = None
        for tick, row in enumerate(rows):
            current = row[obj]
            if current == last:
                continue
            layout, x, y, flip = current or HIDDEN
            if current and not (0 <= layout < 255 and flip in (0, 1)):
                raise ValueError(f"Invalid pose {current}")
            if current and pack is not None:
                self.layouts[pack].add(layout)
            if not (-256 <= x <= 512 and -256 <= y <= 512):
                raise ValueError(f"Out of range coordinates {x}, {y}")
            packed = layout | (flip << 8) | ((x+256) << 9) | ((y+256) << 19)
            changes.append((tick, packed))
            last = current
        if not changes:
            return 0
        value = segments(changes)
        verify_track(value, rows, obj)
        self.checks["object_ticks" if pack is not None else metric] += len(rows)
        return self.emit(value)

    def add(self, pair, tag, d, match, register=True, closing=False):
        rows = d["frames"]
        e = signals(d)
        release = e.get("spell", e.get("shoot", -1))
        contact = e.get("impact", e.get("hit", -1))
        evade = e.get("dodge", -1)
        if pair[4]=="3" and evade>=0:
            # An extended archer can trigger a second evade *after* the cut.
            # Record the visible reaction on the target's screen.
            evade = max(t for t, event, *_ in d["events"] if event=="dodge")
            for tick, event, slot, value in d["events"]:
                if tick == evade and event == "go" and slot != d["side"]:
                    e["response"] = value
        if tag == "S":  # performance without an attack log entry
            # Stop when the effect controller returns to the text phase.
            # Healing writes the target HP at a different tick for each rod.
            # For other effects follow the caster's second sequence, or
            # the final pose of the dancer's one uninterrupted sequence.
            rows = rows[:e["settle"]+1]
            last = max(t for t in range(1, len(rows)) if rows[t][0] != rows[t-1][0])
            transition = next((t for t, kind, slot, _ in d["events"]
                               if kind=="seq" and slot==0 and t>1), last)
            contact = e.get("heal", transition)
            if int(pair.split(".")[1]) in (88, 89, 90, 91, 98) and "heal" not in e:
                raise ValueError(f"Missing healing marker {pair}")
        elif contact < 0 and evade >= 0:
            # There is no damage event on a missed projectile. Project the
            # successful flight to its intended contact, without a second hit.
            hit = signals(match) if match else {}
            flight = hit.get("impact", -1) - hit.get("spell", hit.get("shoot", -1))
            contact = max(evade, release + flight if flight > 0 else evade)
        if not rows or contact < 0 or "request" not in e:
            raise ValueError(f"Missing event {pair} {tag}: {e} ({len(rows)} ticks)")
        contact = min(contact, len(rows)-1)
        if tag != "S":
            if d["side"] != int(tag[-1].islower()):
                raise ValueError(f"Wrong speaker in {pair} {tag}")
            miss = tag[-1].upper() == "M"
            if miss != (evade >= 0) or miss == ("impact" in e):
                raise ValueError(f"Wrong hit or evade event in {pair} {tag}")
            if miss and (not e.get("response") or not rows[evade][1-d["side"]]):
                raise ValueError(f"Missing evade pose in {pair} {tag}")
            if release > contact or not rows[contact][1-d["side"]]:
                raise ValueError(f"Missing target at contact in {pair} {tag}")
        packs = [int(pair[:2], 16)&127, int(pair[2:4], 16)&127]
        offsets = [self.track(rows, i, packs[i%2]) for i in range(4)]
        aim = 0
        lead = 0
        if len(tag.lstrip("!")) == 1 and pair[4] == "1":
            lead = {0x18: 0x37, 0x19: 0x3b, 0x1c: 0x37, 0x1d: 0x3b}.get(int(pair[:2], 16), 0)
        stop = len(rows)-1
        scroll = 0
        if tag != "S":
            # New captures store $7FE198 directly in first-speaker order.
            # Earlier observations also contain the lead unit's world X
            # minus its screen X. A mirrored world has origin 256-X.
            camera = d.get("camera")
            if camera is None:
                if pair[4] == "3":
                    raise ValueError(f"Recapture siege camera for {pair} {tag}")
                camera = legacy_camera(pair, tag, rows, e)
            if len(camera) < len(rows):
                raise ValueError(f"Missing camera ticks in {pair} {tag}")
            if release >= 0 and not closing:
                stop = final_pose(rows, contact, camera)
            # Keep the projectile on the point vacated by the target.
            # Even a return sweep or a moving OBJ pivot cannot steer it.
            if evade >= 0 and ("spell" in e or pair[4] == "2"):
                aim = self.track(dodge_offsets(rows, camera, evade, 1-d["side"]), 0, None)
            if any(x != 128 for x in camera):
                samples = [[[0, x, 0, 0]] for x in camera[:len(rows)]]
                scroll = self.track(samples, 0, None, "camera_ticks")
        raw = CLIP.pack(len(rows), contact, release, evade, e["request"], e.get("response", 0),
                        e.get("secondary", 0), lead, stop, *offsets, aim, scroll)
        offset = self.emit(raw)
        if register:
            self.tables[pair][tag] = offset
        self.checks["clips"] += 1
        self.checks["ticks"] += len(rows)
        return offset

    def demo(self, name, data):
        rows = data["poses"]
        packs = data["packs"]
        slots = [self.track(rows, i, packs[i%2]) for i in range(4)]
        clip = CLIP.pack(len(rows), 0, -1, -1, 0, 0, 0, 0, len(rows)-1, *slots, 0, 0)
        self.demos[name] = {"offset":self.emit(clip), "actors":data["roles"],
                            "actions":data["actions"]}
        self.checks["demo_ticks"] += len(rows)

    def check_layouts(self):
        bank = json.loads((ROOT/"hd_data/battle/figures.json").read_text())
        variants = defaultdict(set)
        for groups in [*bank["actors"].values(), bank["casting"]]:
            for pack, _, sheet, *_ in groups.values():
                variants[pack].add(sheet)
        for groups in bank["compatible"].values():
            for pack, sheet in groups.values():
                variants[pack].add(sheet)
        for pack, poses in self.layouts.items():
            if not variants[pack]:
                raise ValueError(f"No body for pack {pack:#x}")
            for sheet in variants[pack]:
                layouts = bank["sheets"][sheet]
                for pose in poses:
                    if pose >= len(layouts) or layouts[pose][0] >= layouts[pose][1]:
                        raise ValueError(f"Missing layout {pose:#x} on {pack:#x}/{sheet}")
        self.checks["layouts"] = sum(map(len, self.layouts.values()))

    def direction(self):
        tags = sorted({tag for row in self.tables.values() for tag in row})
        ids, forms = {}, {}
        # Spell variants commonly use fewer than ten of the possible
        # sequences. Index only present paths and share the column maps.
        for pair, row in sorted(self.tables.items()):
            columns = tuple(sorted(row))
            form = forms.setdefault(columns, len(forms))
            values = b"".join(OFFSET.pack(row[t]) for t in columns)
            ids[pair] = self.emit(struct.pack("<H", form) + values)
        paths = [{key: 2+4*i for i, key in enumerate(cols)} for cols in forms]
        table = {"cases": ids, "tags": paths, "exchanges": self.exchanges,
                 "endings": self.endings, "recovery": self.recovery,
                 "reactions_by_turn": self.reactions_by_turn,
                 "singles": self.singles, "phases": self.phases}
        if self.pan_right:
            table["pan_right"] = dict.fromkeys(self.pan_right, True)
        counts = {"pairs": sum("." not in p for p in ids),
                  "turn_reactions": len(self.reactions_by_turn),
                  "profiles": len(ids), "paths": len(tags), "forms": len(forms),
                  "exchanges": len(self.exchanges), "endings": len(self.endings),
                  "reactions": len(self.recovery), "singles": len(self.singles),
                  "phases": len(self.phases), **self.checks}
        if "pan_right" in table:
            counts["mirrored_pairs"] = len(self.pan_right)
        return table, counts

    def write(self, directory):
        self.check_layouts()
        if len(self.tones.get("maps", ())) != 101 or len(self.tones.get("rise", ())) != 881:
            raise ValueError("Missing resurrection colors, run the capture step first")
        table, counts = self.direction()
        if self.left:
            table["left"], counts["left"] = self.left.direction()
        index = encoded({**table, "steps": STEPS, "tones": self.tones, "demos": self.demos})
        # Open the small directory first. Loading the entire archive at
        # the first attack would stall the presentation for several frames.
        OFFSET.pack_into(self.raw, 0, len(self.raw))
        if len(self.raw) > 192*1024*1024:
            raise ValueError("Motion bank exceeds the playback limit")
        pages = []
        data = bytearray(zlib.compress(index, 9))
        for start in range(0, len(self.raw), PAGE_SIZE):
            pages.append(len(data))
            data.extend(zlib.compress(self.raw[start:start+PAGE_SIZE], 9))
        pages.append(len(data))
        manifest = {"version": 10, "fps": 60.0988, "size": len(self.raw),
                    "directory_bytes": len(index), "page_bytes": PAGE_SIZE,
                    "sha256": hashlib.sha256(data).hexdigest(),
                    **counts}
        manifest["pages"] = pages
        raw, decoded = unpack_bank(data, manifest)
        if raw != self.raw or decoded != json.loads(index):
            raise ValueError("Paged archive did not round-trip")
        (directory / "motion.bin").write_bytes(data)
        (directory / "motion.json").write_text(json.dumps(manifest, indent=2)+"\n")
        print({**manifest, "pages": len(pages)-1}, "packed", len(data))


class Snapshot:
    """Select the checked-in edition, also when given a later, larger capture.

    Keep complete base sets together. A partial set can mix the two camera
    limits even on a single attack. Additional observations (e.g. a specific
    single blow or a campaign exchange) are independent of those sets.
    """
    def __init__(self, folder, left, spec):
        self.name = folder.name
        self.files = {}
        primary = ("normal", "extra", "chain", "late", "reply")
        sets = set(" ".join(spec["pairs"]).split())
        orders = folder/"orders" if (folder/"orders").is_dir() else folder
        for ext in (*ORDER, "turn3", "exchange", "ending", "recovery", "solo", "extended", *spec["orders"]):
            if ext in spec["orders"]:
                lines = spec.get("left_orders", {}).get(ext, []) if left else spec["orders"][ext]
                paths = [orders/(s+"."+ext) for s in " ".join(lines).split()]
            elif left and ext in spec["supplements"]:
                paths = [folder/(s+"."+ext) for s in " ".join(spec["supplements"][ext]).split()]
            elif left and ext not in (*primary, "exchange", "ending", "recovery", "turn3"):
                paths = []
            else:
                paths = list(folder.glob("*."+ext))
                if left and ext in primary:
                    paths = [p for p in paths if p.stem in sets]
                # Three unarmed recipients have only the opening, extra
                # outcomes and follow-up. Later passes also cover the rest.
                if not left and ext not in ("normal", "extra", "chain"):
                    paths = [p for p in paths if p.name[2:5] not in ("101", "1a1", "1e1")]
            self.files["*."+ext] = paths
        names = sorted(p.name for group in self.files.values() for p in group)
        expected = spec["left_sha256" if left else "right_sha256"]
        if hashlib.sha256(("\n".join(names)+"\n").encode()).hexdigest() != expected:
            raise ValueError(f"Unexpected input list for snapshot in {folder}")
        for paths in self.files.values():
            for path in paths:
                if not path.is_file():
                    raise ValueError(f"Missing snapshot input {path}")

    def glob(self, pattern):
        return self.files[pattern]


def check_inventory(folder, left):
    # A stopped/resumed capture must not silently produce a playable
    # partial bank. These totals refer to the pinned inputs and patterns.
    expected = {"turn3": 3, "normal": 2080, "extra": 2080, "chain": 2080, "late": 2080,
                "reply": 1184, "finish": 12, "plays": 90, "special": 2913,
                "siege": 8480, "cast": 16096, "return": 4576, "extended": 11648,
                "solo": 11008, "links": 1404, "rhythm": 2080,
                "caster": 8048, "counter": 4576, "drains": 212}
    if left:
        expected["special"] -= 2551  # Staves and dance do not attack from the left.
    actual = Counter(f.suffix[1:] for f in folder.iterdir())
    for name, count in expected.items():
        if actual[name] != count:
            raise ValueError(f"Expected {count} {name} records, got {actual[name]}")
    opening = {p.stem for p in folder.glob("*.normal")}
    for suffix in ("late", "extra", "chain"):
        if {p.stem for p in folder.glob("*."+suffix)} != opening:
            raise ValueError(f"Unmatched {suffix} captures")


def sources(folder):
    buckets = defaultdict(list)
    for ext in ORDER:
        for f in sorted(folder.glob("*." + ext)):
            bits = f.stem.split("_")
            name = bits[0]
            if len(bits) > 1 and int(bits[1]):
                name += (".r" if ext == "return" else ".") + bits[1]
            buckets[name].append(f)
    return buckets


def choose(paths):
    pool = {}
    next_actor = {}
    for f in paths:
        for script, clips in read(f).items():
            for pos, d in enumerate(clips):
                tag = script[:pos+1]
                if f.suffix == ".return" and not d["side"]:
                    continue
                if f.suffix == ".cast" and d["side"]:
                    continue
                if d["kind"] == "go":
                    tag = "S"
                e = signals(d)
                if tag != "S" and not any(k in e for k in ("dodge", "impact", "hit")):
                    raise ValueError(f"Truncated playback {f.name} {tag}")
                if len(tag) == 1 and len(script) > 1 and script[1].isupper():
                    # A close-range caster may stand further away when the
                    # target has no reply. Keep this complete opening too.
                    pool.setdefault("!" + tag, d)
                pool.setdefault(tag, d)
                if (f.suffix in (".normal", ".extra", ".reply", ".chain", ".late", ".plays", ".links")
                        and pos+1 < len(script)):
                    # The very same hit can start or end on another side of
                    # the stage. Preserve the camera for the next speaker.
                    branch = ("!" if script.isupper() else ">" if script[pos+1].isupper() else "<") + tag
                    old = next_actor.setdefault(branch, d)
                    if old["frames"] != d["frames"]:
                        raise ValueError(f"Ambiguous continuation {branch} in {f.name}")
    for branch, d in next_actor.items():
        if pool[branch[1:]]["frames"] != d["frames"]:
            pool[branch] = d
    return pool


def reference(out, pair, tag):
    # A miss has no impact. The corresponding hit supplies the flight
    # duration for the HUD. The target's dodge itself is always observed.
    if tag[-1] not in "Mm":
        return None
    ending = "a" if tag[-1].islower() else "A"
    pool = out.tables.get(pair, {})
    for key in [tag[:-1]+ending, canonical(tag[:-1])+ending, "Aa" if ending=="a" else "A"]:
        if key in pool:
            _, hit, release, *_ = CLIP.unpack_from(out.raw, pool[key])
            return {"side":int(ending=="a"),"events":[[hit,"impact",0,0],[release,"spell",0,0]]}
    return None


def counter_interval(file, clip, cases, stop=None):
    """Find the stationary interval where HP can hold up a new action.

    A long counter must not stretch the swing, move a spell's contact or
    shorten a returning axe's second pan. Require identical object tracks
    on both sides of the wait. Blocks and zero damage have their own poses.
    """
    e = signals(clip)
    fallen = "fall" in e
    for trial in cases.values():
        if signals(trial)["impact"] != e["impact"]:
            raise ValueError(f"Contact changed with damage for {file.name}")
    base = clip["frames"]
    full = cases["full"]["frames"]
    delay = len(full)-len(base)
    # Equality is exact, including both projectiles, visibility and scroll.
    pos = next((i for i, (a,b) in enumerate(zip(base,full)) if a!=b),len(base))
    if not 0 <= delay <= 74 or pos<=e["impact"] or base[:pos]+[base[pos-1]]*delay+base[pos:] != full:
        raise ValueError(f"Unmatched wait for {file.name}")
    if fallen and signals(cases["full"])["fall"] != e["fall"]+delay:
        raise ValueError(f"Defeat began before the HP counter stopped for {file.name}")
    threshold = 99-delay
    if stop is None:
        # A drain can last more than 99 ticks. The flash command starts
        # three ticks after recovery, or settlement starts six ticks after.
        threshold = (e["flash"]-3 if fallen else e["settle"]-6)-e["impact"]
        if delay != max(0, 99-threshold):
            raise ValueError(f"End of counter disagrees for {file.name}")
        if not delay and fallen:
            pos = e["flash"]+1
    elif not delay:
        pos = min(pos, stop+1)
        threshold = max(99, pos-e["impact"])
    return threshold, pos


def spell_phase(clip, trial):
    """A long spell can start its impact one VBlank earlier on a block
    or maximum-HP replay. Accept only a single repeated frame before the
    hit. Compare both OBJ and the hardware camera, including the tail."""
    a, b = signals(clip), signals(trial)
    if ('spell' not in a or a.get("spell")!=b.get("spell") or
            abs(a["impact"]-b["impact"])!=1 or not clip.get("camera") or not trial.get("camera")):
        return False
    longer, shorter = (clip,trial) if a["impact"]>b["impact"] else (trial,clip)
    x = list(zip(longer["frames"],longer["camera"]))
    y = list(zip(shorter["frames"],shorter["camera"]))
    if len(x)!=len(y)+1 or len(y)<min(a["impact"],b["impact"])+99:
        return False
    at = next((i for i,(u,v) in enumerate(zip(x,y)) if u!=v),len(y))
    # A stationary shot can be shortened without an observable pan.
    start, end = a["spell"]+1, min(at,min(a["impact"],b["impact"]))
    return any(x[i]==x[i-1] and x[:i]+x[i+1:]==y for i in range(end,start-1,-1))


def add_recovery(out, source, tag, tail, profile, clip, normal, fallen=0):
    if tag[-1].upper() == "M":
        return
    code = (tag+"/"+tail).encode("ascii").hex()
    file = source.with_name(source.stem.rsplit("_", 1)[0]+"_"+code+".recovery")
    cases = read(file)
    stop = CLIP.unpack_from(out.raw, normal)[8] if tail else None
    if not tail and len(tag)==1:
        trials = {**read(source.with_suffix(".ending")), **cases}
        if phase_change(trials):
            # The single-attack index carries the whole maximum-HP
            # animation. Share it only if both sets of timings, including
            # zero damage and shield, have identical object traces.
            pair, item, *_ = source.stem.split("_")
            single = read(source.with_name(f"{pair}_{item}.solo"))[tag]
            if any(single[k]!=v for k, v in trials.items()):
                raise ValueError(f"Different spell phase in {file.name}")
            return
    # A VBlank crossed before contact is not an HP hold. Keep the
    # independently measured track, normalising just the counter test.
    normalized = cases.copy()
    shifted = set()
    if tail and "spell" in signals(clip):
        for name,trial in cases.items():
            if signals(trial)["impact"]!=signals(clip)["impact"] and spell_phase(clip,trial):
                normalized[name] = clip
                shifted.add(name)
    threshold, pos = counter_interval(file, clip, normalized, stop)
    for offset in (normal, fallen):
        if not offset:
            continue
        ticks, *_ = CLIP.unpack_from(out.raw, offset)
        # A surviving unit has no second pan. Its final pose holds
        # through the three ticks where the other branch starts scrolling.
        cursor = ticks if offset==normal and not tail else min(pos,ticks)
        clock = [threshold, cursor, 0, 0]
        if offset==normal:
            for mode, name in enumerate(("zero", "block"), 2):
                clock[mode] = out.add(profile, tag, cases[name], None, register=False, closing=not tail)
            if "full" in shifted:
                clock.append(out.add(profile, tag, cases["full"], None, register=False))
        # Identical normal tracks can have different block / HP variants.
        # Keep the distinction on the exact exchange and command, never
        # on the sprite or the deduplicated normal track alone.
        if shifted or out.recovery.setdefault(offset, clock)!=clock:
            name = source.stem.rsplit("_",1)[0]+"_"+tag+tail
            slot = f"{name}.{len(tag)}.{offset}"
            if out.reactions_by_turn.setdefault(slot,clock)!=clock:
                raise ValueError(f"Ambiguous reaction for {file.name}")


def add_endings(out, key, profile, path, match, closures, count):
    final = path[-1].upper()
    if (("settled" in closures) != (final != "D") or
            ("fallen" in closures) != (final in ("A", "D"))):
        raise ValueError(f"Missing terminal observation for {key}")
    ends = [0, 0, -1, -1]
    for slot, mode in enumerate(("settled", "fallen")):
        if mode not in closures:
            continue
        terminal = closures[mode]
        e = signals(terminal)
        if len(terminal["frames"]) != e["settle"]+1:
            raise ValueError(f"Terminal frame missing for {key}")
        if slot:
            if not (e["impact"] < e["flash"] < e["fall"] == e["settle"]-116):
                raise ValueError(f"Defeat timing mismatch for {key}")
            if ends[0]:
                settled = closures["settled"]
                change = e["impact"] - signals(settled)["impact"]
                allowance = 1 if count in ("single_clips", "phase_clips") else 0
                if abs(e["flash"]+4-len(settled["frames"])-change)>allowance:
                    raise ValueError(f"End of normal action differs for {key}")
            ends[2:] = [e["flash"], e["fall"]]
        ends[slot] = out.add(profile, path, terminal, match, register=False, closing=True)
        out.checks[count] += 1
    return ends


def add_singles(out, source):
    """Index the attack itself, independently of any following commands.

    A passive opponent needs no counter weapon. Preserve the attacking
    spell, both action packs and the actual range, including siege weapons.
    """
    for file in sorted(source.glob("*.solo")):
        pair, item = file.stem.split("_")
        key = pair+"."+item if int(item) else pair
        trials = read(file)
        # Ordinary bows without a ballista miss exit have three commands.
        missing = pair[4] == "3" and int(pair[:2], 16) in NO_SIEGE_MISS_END
        if set(trials) != set("ABD" if missing else "AMBD"):
            raise ValueError(f"Missing command in {file.name}")
        row = bytearray()
        for mark in "AMBD":
            if mark not in trials:
                row.extend(bytes(SINGLE.size))
                continue
            cases = trials[mark]
            match = trials["A"]["settled"] if mark == "M" else None
            ends = add_endings(out, key, key, mark, match, cases, "single_clips")
            clock = [0, 0, 0, 0]
            if mark != "M":
                main = cases.get("fallen", cases.get("settled"))
                if phase_change(cases):
                    # The spell outlasts the HP display. Its total time
                    # changes before impact rather than during recovery.
                    maximum = {}
                    if mark != "D":
                        maximum["settled"] = cases["max_settled"] if mark=="A" else cases["full"]
                    if mark != "B":
                        maximum["fallen"] = cases["full"]
                    out.phases[key+mark] = add_endings(out, key, key, mark, None, maximum, "phase_clips")
                    times = [signals(trial) for trial in cases.values()]
                    if max(t["impact"] for t in times)-min(t["impact"] for t in times)>1:
                        raise ValueError(f"Unexpected change of spell timing in {key}")
                    end = signals(main)
                    threshold = (end["flash"]-3 if "flash" in end else end["settle"]-6)-end["impact"]
                    diff = signals(cases["full"])["settle"]-end["settle"]-max(0,99-threshold)
                    if abs(diff)>1:
                        raise ValueError(f"Unexpected change of spell duration in {key}")
                    clock[:2] = threshold, end.get("flash", end["settle"])+1
                else:
                    clock[:2] = counter_interval(file, main, cases)
                if mark != "D":
                    for mode, name in enumerate(("zero", "block"), 2):
                        trial = cases[name]
                        if len(trial["frames"]) != signals(trial)["settle"]+1:
                            raise ValueError(f"Missing {name} settlement in {file.name}")
                        clock[mode] = out.add(key, mark, trial, None, register=False, closing=True)
            row.extend(SINGLE.pack(*ends, *clock))
        out.singles[key] = out.emit(bytes(row))


def add_exchanges(out, source):
    expected = set()
    for name in EXCHANGE_SETS:
        expected.update(json.loads((ROOT/f"validation/battle/{name}.json").read_text()))
    for file in sorted(source.glob("*.exchange")):
        pair, a, b, word = file.stem.split("_")
        path = bytes.fromhex(word).decode("ascii")
        key = "_".join([pair, a, b, path])
        if key not in expected:
            continue
        clips = read(file)[path]
        if len(clips)!=len(path):
            raise ValueError(f"Truncated exchange {key}")
        row = []
        for index, clip in enumerate(clips):
            tag = path[:index+1]
            item = (a,b)[clip["side"]]
            suffix = ".r" if clip["side"] else "."
            if pair[4] == "3" and int(item) in (59, 60, 61):
                # All four ballistae use the same flight time on a miss.
                item = "58"
            profile = pair+suffix+item if int(item) else pair
            match = reference(out, profile, tag) or reference(out, pair, tag)
            row.append(out.add(profile, tag, clip, match, register=False))
            if tag!=path:
                add_recovery(out, file, tag, path[index+1:], profile, clip, row[-1])
        out.exchanges[key] = row
        # The next command changes the end of an exchange. Keep both
        # actual terminal tracks, including the camera returning to a
        # defeated target after a thrown weapon has been caught.
        closures = read(file.with_suffix(".ending"))
        ends = add_endings(out, key, profile, path, match, closures, "terminal_clips")
        # A different path may arrive at precisely the same four object
        # tracks and events. Use the closing action there too, even for a
        # new combination of skills not present in the campaign catalog.
        known = out.endings.setdefault(row[-1], [0, 0, -1, -1])
        for i, value in enumerate(ends):
            if value>0:
                if known[i]>0 and known[i]!=value:
                    raise ValueError(f"Ambiguous terminal action for {key}")
                known[i] = value
        add_recovery(out, file, path, "", profile, closures.get("fallen",closures.get("settled")), *ends[:2])
    if out.exchanges.keys()!=expected:
        raise ValueError(f"Missing {len(expected-out.exchanges.keys())} complete exchanges")


def add_chains(out, source):
    for file in sorted(source.glob("*.extended")):
        base, item = file.stem.split("_")
        # Preserve the ordering of the input paths. A spell miss borrows
        # only its estimated landing tick from the corresponding hit.
        for script, casts in sorted(read(file).items()):
            suffix = (".r" if script[-2].islower() else ".") + item
            if not casts or (script[:-1] not in casts and "!"+script[:-1] not in casts):
                raise ValueError(f"Missing final cast in {file.name} {script}")
            for tag, clip in casts.items():
                if not script.startswith(tag.lstrip("!")):
                    raise ValueError(f"Wrong path for {file.name}")
                match = reference(out, base+suffix, tag)
                out.add(base+suffix, tag, clip, match)
            out.checks["spell_inputs"] += 1


def add_profile(out, pair, pool):
    for tag, d in pool.items():
        path = tag.lstrip("<>")
        target = path[:-1]+("a" if path[-1].islower() else "A")
        match = pool.get(tag[:-1]+target[-1]) or pool.get(target)
        offset = out.add(pair, path, d, match or pool.get(canonical(path)), register=False)
        out.tables[pair][tag] = offset
        if tag != path:
            out.checks["continuations"] += 1


def add_combinations(out, source):
    # Short mixed sequences are measured last. The opening and the
    # second attack can each have a distinct recovery, so index the
    # next speaker as well as the current one.
    for extension in ("rhythm", "caster", "counter", "drains"):
        for file in sorted(source.glob("*."+extension)):
            base, item = file.stem.split("_")
            if int(item):
                base += (".r" if extension == "counter" else ".") + item
            if base not in out.tables:
                raise ValueError(f"Unknown matchup {file.name}")
            pool = read(file)
            for tag, clip in pool.items():
                key = "&"+tag if extension == "drains" else tag
                if key in out.tables[base]:
                    raise ValueError(f"Duplicate combination {file.name} {tag}")
                path = tag.lstrip("<>")
                other = "a" if path[-1].islower() else "A"
                match = pool.get(tag[:-1]+other) or reference(out, base, path)
                pos = out.add(base, path, clip, match, register=False)
                out.tables[base][key] = pos
                out.checks["combinations"] += 1


def add_direction(out, source, spell_inputs):
    paths = sources(source)
    for pair, files in sorted(paths.items()):
        add_profile(out, pair, choose(files))
    add_chains(out, source)
    if out.checks["spell_inputs"] != spell_inputs:
        raise ValueError(f"Incomplete spell inputs in {source.name}")
    add_combinations(out, source)
    # More specific controlled measurements come after the first-turn captures, but
    # never replace a complete two-character campaign exchange.
    for file in sorted(source.glob("*.turn3")):
        pair = file.stem.replace("_", ".")
        pool = choose([file])
        for tag, d in pool.items():
            out.add(pair, tag, d, pool.get(tag[:-1]+"A"))
    add_exchanges(out, source)
    add_singles(out, source)
    print("Compiled", source.name, dict(out.checks), "bytes", len(out.raw), flush=True)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("source", type=Path)
    args.add_argument("--out", type=Path, default=ROOT / "hd_data/battle")
    args.add_argument("--snapshot", action="store_true",
                      help="reproduce the published subset of the observations")
    opts = args.parse_args()
    right, left = opts.source, opts.source/"left"
    if opts.snapshot:
        spec = json.loads((ROOT/"validation/battle/snapshot.json").read_text())
        right, left = Snapshot(right, False, spec), Snapshot(left, True, spec)
    else:
        check_inventory(right, False)
        check_inventory(left, True)
    out = Writer()
    out.tones = read(opts.source/"tones.colors")
    add_direction(out, right, 121552 if opts.snapshot else 122848)
    out.left = Writer(out)
    if opts.snapshot:
        # Reuse the normalized right tracks unless there is a left
        # measurement. Never share whole exchanges or their HP endings.
        native = {p.stem for p in left.glob("*.normal")}
        out.left.pan_right = sorted(p.stem for p in right.glob("*.normal") if p.stem not in native)
        # A complete left-side rhythm has its own branch tags. Inheriting
        # a right-only "<" or ">" here would override its neutral track.
        # Separate drain and longer scripts still use the original fallback.
        measured = {p.stem.split("_")[0] for p in left.glob("*.rhythm")}
        if not measured.issubset(native):
            raise ValueError("Missing left opening for measured rhythm")
        for key, row in out.tables.items():
            if key in measured:
                row = {tag: pos for tag, pos in row.items()
                       if tag.startswith("&") or len(tag.lstrip("<>!")) > 3}
            out.left.tables[key] = row.copy()
    add_direction(out.left, left, 1769 if opts.snapshot else 122848)
    if opts.snapshot:
        for key, phase in out.phases.items():
            if key[:-1] not in out.left.singles:
                out.left.phases[key] = phase
        out.left.singles = {**out.singles, **out.left.singles}
    for name in ("swords","magic"):
        out.demo(name, read(opts.source/(name+".demo")))
    opts.out.mkdir(parents=True, exist_ok=True)
    out.write(opts.out)


if __name__ == "__main__":
    main()
