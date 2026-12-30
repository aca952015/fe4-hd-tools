"""Check body tiles in controlled replays against the pinned core's VRAM.

This optional calibration pass reads tile memory, never the framebuffer.
Slots left over from outside this combat are counted separately. These bytes
are deliberately not written to the figure bank.
"""
import argparse
from collections import Counter
import ctypes
import hashlib
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import zipfile

from build_figures import Source, number, one
from capture import DANCE, RESULT, SAMPLE_ITEM, STAFF, catalog, flags, possible
from replay import Replay, build_observer
from verify_sprites import before_battle, characters


def manifests(sources, roles):
    # Pick the very same character (and pre/post promotion body) as capture.
    records = {}
    layouts = {}
    named = {}
    for i in range(1, 7):
        with zipfile.ZipFile(one(sources, f"FE4-0{i}-*.zip")) as folder:
            for name in folder.namelist():
                if name.startswith("data/M") and name.endswith(".json"):
                    layouts[number(name[6:8])] = json.loads(folder.read(name))["frames"]
                if not name.endswith("/index.json"):
                    continue
                rec = json.loads(folder.read(name))
                role, mode = rec["figure"], rec["mode"]
                pack = number(mode["pack"])
                who = (number(role["person"] or "1"), number(role["job"]), int(role["sex"] == "女"))
                if role["person"]:
                    group = number(mode["group"])
                    distance = 2 if group in (3, 5, 6) else 1
                    named.setdefault(role["key"], [*who, SAMPLE_ITEM[group], distance,
                                                    len(mode["pal"]["words"])//16])
                group, selected = roles[pack]
                if group == number(mode["group"]) and who == selected[:3]:
                    records.setdefault(pack, rec)
    return records, layouts, named


def palette_samples(core, named):
    """Read the opening palette of each named appearance on both teams."""
    partner = (1, 6, 0, 1)
    digest = hashlib.sha256()
    rows = []
    for key, row in sorted(named.items()):
        actor, job, sex, item, distance, pages = row
        role = (actor, job, sex, item)
        for side in (0, 1):
            first, second = (partner, role) if side else (role, partner)
            command = 0x302 if item == 88 and not side else 0x300
            core.prepare(first, second, distance, [command], False)
            for _ in range(60):
                if all(core.sample()[0][:2]):
                    core.sample()  # Palette upload for these actors.
                    break
            else:
                raise ValueError(f"No paired opening for {key} on team {side}")
            for page in range(pages):
                digest.update(struct.pack("<15H", *core.body_palette(side, page)))
        rows.append(row)
    if len(rows) != 198:
        raise ValueError("Incomplete named palette set")
    # A player ID in a class without a personal sheet retains the
    # player class palette, even when assigned to the other side.
    # Read both teams for the same Sage study as workbook case 28.
    classes = list(range(1, 66))+[69, 93, 98, 440, 444, 470]
    swatches = hashlib.sha256()
    for actor in classes:
        role = (actor, 58, 1, 77)
        for side in (0, 1):
            first, second = (partner, role) if side else (role, partner)
            core.prepare(first, second, 2, [0x0360 | side], False)
            for _ in range(80):
                if all(core.sample()[0][:2]):
                    core.sample()
                    break
            else:
                raise ValueError(f"No Sage opening for {actor} on team {side}")
            swatches.update(struct.pack("<15H", *core.body_palette(side)))
    return {"actors": rows, "sha256": digest.hexdigest(),
            "sages": classes, "sage_sha256": swatches.hexdigest()}


def unarmed_samples(core, named, addresses):
    """Check the body selected with no ready weapon and its actual shield."""
    # All named appearances, each generic job in both gender slots, and
    # the remaining unarmed roles seen in the three campaign replays.
    people = {tuple(values[:3]) for values in named.values()}
    people.update((68, job, sex) for job in range(72) for sex in (0, 1))
    people.update([
        (96, 51, 0), (139, 57, 0), (205, 65, 0), (206, 65, 1), (217, 51, 1),
        (237, 51, 1), (247, 56, 0), (294, 51, 1), (315, 57, 0), (341, 56, 0),
        (371, 10, 1), (377, 5, 1), (382, 62, 0), (387, 66, 0), (388, 66, 1),
        (392, 61, 0), (394, 61, 0), (402, 56, 0), (405, 57, 0), (406, 66, 0),
        (407, 66, 1), (411, 57, 0), (412, 51, 1), (418, 61, 0), (425, 5, 1),
        (436, 61, 0), (442, 5, 1), (446, 5, 1), (476, 56, 0),
    ])
    by_address = {addr: pack for pack, addr in addresses.items()}
    partner = (49, 39, 0, 40)
    digest = hashlib.sha256()
    displayed = hashlib.sha256()
    carry = 0
    rows = []
    for actor, job, sex in sorted(people):
        role = (actor, job, sex, 0xffff)
        # The unused C0F entry can reference an uninitialized shield.
        # Pegasus poses can retain two cells from the previous field.
        slots = {15: (0x60, 0x61, 0x62, 0x63, 0x70, 0x71),
                 16: (0x30, 0x31), 17: (0x30, 0x31)}.get(job)
        for side in (0, 1):
            prior = before_battle(core, side, slots) if slots else {}
            first, second = (partner, role) if side else (role, partner)
            core.prepare(first, second, 1, [0x300 | (side ^ 1)], False)
            pack = by_address[core.word(0xb19+side*67, 3)]
            for _ in range(100):
                poses, markers = core.sample()
                if any(name == "normal" for name, _, _ in markers):
                    core.sample()  # VBlank submits the pose at dispatch.
                    break
            else:
                raise ValueError(f"No unarmed opening for {role}")
            layout, x, y, flip = poses[side]
            if (x, y, flip) != (192-128*side, 100, side):
                raise ValueError(f"Unexpected entry position for {role}")
            row = [actor, job, sex, pack, layout]
            if not side:
                rows.append(row)
            elif rows[-1] != row:
                raise ValueError(f"Unarmed dispatch differs by side for {role}")
            raw = characters(core)
            clean = characters(core, prior=prior) if prior else raw
            carry += raw != clean
            # Check only the half of the stage containing the defender.
            for pos in range(512*(1-side), len(raw), 1024):
                displayed.update(raw[pos:pos+512])
                digest.update(clean[pos:pos+512])
    return {"unarmed": rows, "unarmed_sha256": digest.hexdigest(),
            "unarmed_display": displayed.hexdigest(), "unarmed_carry": carry}


def sample(core, src, pack, actor, distance, script, record, layouts, totals):
    enemy = (69, 38, 0, 40 if distance == 1 else 45)
    log = [RESULT[c.upper()] | int(c.islower()) | flags(pack, distance) for c in script]
    if pack in STAFF or pack == DANCE:
        log = [0x302]
    core.prepare(actor, enemy, distance, log, pack == DANCE)
    if core.word(0xb19, 3) != number(record["packAddress"]):
        raise ValueError(f"Wrong first body for M{pack:02X}")
    dynamic = src.stream(number(record["dynamicSource"]))
    fixed = src.stream(number(record["fixedSource"]))
    vram = core.lib.retro_get_memory_data(3)
    if not vram or core.lib.retro_get_memory_size(3) != 65536:
        raise RuntimeError("Missing tile memory")
    entry = ctypes.string_at(vram+0x8000, 64*32)
    loaded = {}
    previous = upcoming = None
    for _ in range(700):
        # The layouts queued in one tick upload during the next VBlank.
        row, _ = core.sample()
        frame = upcoming
        upcoming = row[0][0] if row[0] else None
        if not frame or frame == previous:
            continue
        previous = frame
        totals["layouts"] += 1
        pose = layouts[f"{frame:02X}"]
        if pose["reads"]:
            start, size = pose["reads"][0]
            for slot in range(size//32):
                loaded[slot] = start + slot*32
        for *_, base, cells in pose["body"]:
            for n, (bank, offset, why) in enumerate(cells):
                slot = base + n%2 + 16*(n//2)
                if why in ("P", "D"):
                    if slot not in loaded:
                        if ctypes.string_at(vram+0x8000+slot*32, 32) != entry[slot*32:slot*32+32]:
                            raise ValueError("Unaccounted actor transfer on entry")
                        totals["no_prior_body"] += 1
                        continue
                    totals["retained"] += 1
                    offset = loaded[slot]
                pos = (offset-record["firstFixedTile"])*32 if bank else offset
                expected = (fixed if bank else dynamic)[pos:pos+32]
                actual = ctypes.string_at(vram+0x8000+slot*32, 32)
                if expected != actual:
                    raise ValueError(f"Tile mismatch M{pack:02X} F{frame:02X} slot {slot:02X}")
                totals["checked"] += 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("core", type=Path)
    parser.add_argument("--colors", type=Path, help="write both faction palette hashes for Godot")
    args = parser.parse_args()
    source = Source(one(args.sources, "*.sfc"))
    roles, addresses = catalog(args.sources)
    records, layouts, named = manifests(args.sources, roles)
    counts = Counter()
    with TemporaryDirectory() as temp:
        observer = build_observer(Path(temp))
        core = Replay(args.sources, args.core.resolve(), observer)
        try:
            for pack, (_, actor) in roles.items():
                if pack >= 128:
                    continue
                distance = 1 if pack in STAFF or pack == DANCE else next(
                    i for i in range(1, 4) if possible(roles, pack, i))
                # Exercise partial transfers for flyers plus several other
                # mounted and armored weapon sets across different branches.
                many = pack in (*range(24, 27), *range(28, 31), 0, 1, 2, 3, 36, 37)
                for script in (("AaAaA", "BMAAA", "DAAA", "MaAAA") if many else ("AAAA",)):
                    sample(core, source, pack, actor, distance, script, records[pack], layouts[pack], counts)
            if args.colors:
                colors = palette_samples(core, named)
                colors.update(unarmed_samples(core, named, addresses))
                args.colors.parent.mkdir(parents=True, exist_ok=True)
                args.colors.write_text(json.dumps(colors, separators=(",", ":"))+"\n")
                print("Measured", len(colors["actors"])*2, "named palettes and",
                      len(colors["sages"])*2, "Sage controls and",
                      len(colors["unarmed"])*2, "unarmed openings")
        finally:
            core.close()
    print("Battle tile transfers", dict(counts))


if __name__ == "__main__":
    main()
