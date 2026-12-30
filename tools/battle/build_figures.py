"""Compile the supplied character frame sets into a shared indexed sprite bank.

Only the build machine needs the source files. The game reads the resulting
parts, not the cartridge, CPU instructions, emulator or any screen captures.
"""
import argparse
import hashlib
import io
import json
import struct
import sys
import zipfile
import zlib
from functools import lru_cache
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/map_tiles"))
from codec import expand

ORIGINAL = "d942514647a0249fbb827a0e292d0fcf8df7fef2b74fbcc31376c70f7d112df1"
TS30 = "fdc118ad5d1b0e127786c1a2e33f33ea2f753cf121558c2dfad6e57a8d734f8e"
AX, AY = 64, 108
CELL = struct.Struct("<BBHBB")  # x, y, tile / slot, palette | bank << 2, flip
LOCAL, WEAPON, SHIELD, TRIM = range(4)
EMPTY = bytes(64)


def number(tag):
    return int(tag.lstrip("$"), 16)


def one(src, pattern):
    paths = list(src.glob(pattern))
    if len(paths) != 1:
        raise ValueError(f"Expected one {pattern} in the source directory")
    return paths[0]


def encoded(v):
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def rgb(word):
    return tuple((((word >> i) & 31) * 255 + 15) // 31 for i in (0, 5, 10))


@lru_cache(None)
def decode(buf):
    """One native 4bpp cell, leftmost bit first, no interpolation."""
    if len(buf) != 32:
        raise ValueError("short 4bpp tile")
    return bytes(sum(((buf[y*2 + (p//2)*16 + p%2] >> x) & 1) << p
                     for p in range(4)) for y in range(8) for x in range(7, -1, -1))


class Source:
    def __init__(self, path):
        self.rom = path.read_bytes()
        if hashlib.sha256(self.rom).hexdigest() != ORIGINAL:
            raise ValueError("Unexpected source image. Use the headerless FE4 research baseline.")

    def read(self, address, length=2, signed=False):
        start = address & 0x3fffff
        return int.from_bytes(self.rom[start:start+length], "little", signed=signed)

    def colors(self, address, count):
        return [0] + [self.read(address + i*2) for i in range(count)]

    @lru_cache(None)
    def stream(self, address):
        # The graphics streams end at a terminator. Determine their actual size
        # using the project's bounded decoder, without guessing a tile count.
        offset = address & 0x3fffff
        try:
            return expand(self.rom, offset, 65536)[0]
        except ValueError as exc:
            if ": got " not in str(exc):
                raise
            size = int(str(exc).split(": got ")[1].split(",")[0])
            return expand(self.rom, offset, size)[0]

    def gear(self, item):
        entry = 0x998725 + 2*item
        image = self.read(entry, 1)
        if image == 255:
            return None
        palette = self.read(entry+1, 1)
        return self.read(0x99881f+image*3, 3), self.colors(0xe00f30+palette*30, 15)

    def unarmed(self, job, sex):
        # Group 9 accepts the first matching row in ROM order ($95:A334).
        # A change of job returns the previous row if its gender did
        # not match. Reaching the end uses entry zero ($95:A39B).
        previous = -1
        for row in range(0x9788c9, 0x978f39, 8):
            if self.read(row, 1) != job:
                if previous >= 0:
                    return previous
                continue
            previous = self.read(row+1, 1)
            if self.read(row+3, 1) == sex and self.read(row+2, 1) == 0:
                return previous
        return -1

    def shield(self, job, actor):
        # $95:881F matches the job first, then the individual or its default.
        base = 0x998194
        for row in range(base, 0x9982ad, 3):
            if self.read(row) == 0xffff:
                break
            if self.read(row, 1) != job:
                continue
            offset = self.read(row+1)
            if offset == 0xffff:
                break
            for pos in range(base+offset, 0x9982ad, 4):
                if self.read(pos) in (actor, 0xffff):
                    tile = self.read(pos+2, 1)
                    color = self.read(pos+3, 1)
                    return self.read(0x9982ad+tile*3, 3), self.colors(0xe01368+color*18, 9)
        return None

    def overlays(self, pack):
        """Include shadows, thrown weapons and the two sword flash layouts."""
        a = number(pack["rom"])
        table = self.read(a+2)
        end = self.read(a+self.read(a))
        for i in range((end-table)//2):
            if f"{i:02X}" in pack["frames"]:
                continue
            frame = a+self.read(a+table+2*i)
            pieces = []
            for j in range(self.read(frame+1)):
                pos = frame+3+5*j
                x = self.read(pos) & 511
                attr = self.read(pos+3)
                tile = attr & 511
                kind = "equip" if 64 <= tile < 96 else "overlay"
                pieces.append([j+1, x-512 if x >= 256 else x, self.read(pos+2, 1, True),
                               16 if self.read(pos) & 0x8000 else 8,
                               attr >> 14, (attr >> 9) & 7, tile, kind])
            if pieces:
                yield i, pieces


class Bank:
    def __init__(self, source):
        self.source = source
        self.tiles = {EMPTY: 0}
        self.parts = bytearray()
        self.sheets = []
        self.by_source = {}
        self.colors = []
        self.color_keys = {}
        self.figures = {}
        self.actor_sex = {}
        self.friendly = {}
        self.accents = {}
        self.ts = {}
        self.compatible = {}
        self.retained = {}
        self.accessories = []
        self.slots = {}
        self.packs = {}
        self.actions = {}
        self.body_checks = 0
        self.ts_checks = 0

    def palette(self, colors):
        key = tuple(colors)
        if key not in self.color_keys:
            self.color_keys[key] = len(self.colors)
            self.colors.append(colors)
        return self.color_keys[key]

    def actor_palette(self, who, palette):
        # The regular enemy page follows the friendly one. Both use
        # the same personal 3-color override. Unique palettes and the
        # player's own palette remain unchanged when the sides swap.
        address = number(palette["source"])
        length = len(palette["words"])-1
        colors = self.source.colors(address, length)
        accent = None
        if palette["mask"] != "—":
            accent = self.source.colors(number(palette["mask"]), 3)[1:]
            colors[12:15] = accent
        if colors != palette["words"]:
            raise ValueError("Unexpected actor colors for "+who["key"])
        if who["person"]:
            for actor in [who["person"], *who["aliases"]]:
                key = f"person_{number(actor):02x}"
                if accent and self.accents.setdefault(key, accent) != accent:
                    raise ValueError("Ambiguous palette mask for "+key)
                if palette["second"]:
                    friendly = self.source.colors(address-2*length, length)
                    if accent:
                        friendly[12:15] = accent
                    self.friendly[key+"_job_"+who["job"].lower()] = self.palette(friendly)
        return self.palette(colors)

    def tile(self, pixels):
        return self.tiles.setdefault(pixels, len(self.tiles))

    def accessory(self, descriptor):
        if not descriptor:
            return -1
        address, colors = descriptor
        key = (address, tuple(colors))
        if key not in self.slots:
            buf = self.source.stream(address)
            tiles = [self.tile(decode(buf[k:k+32])) for k in range(0, len(buf), 32)]
            self.slots[key] = len(self.accessories)
            self.accessories.append([self.palette(colors), tiles])
        return self.slots[key]

    def cell(self, x, y, tile, bank, page, flip):
        if tile == 0 and bank in (LOCAL, TRIM):
            return
        if not (0 <= AX+x <= 120 and 0 <= AY+y <= 124 and 0 <= page <= 3):
            raise ValueError(f"Out of bounds part ({x}, {y}) on palette {page}")
        self.parts.extend(CELL.pack(AX+x, AY+y, tile, bank*4 + page, flip))

    def pieces(self, entries, body, fixed, first, single, retained=None):
        # Keep the actual object order. In a single pose one end of a sword
        # can be behind the rider while its other end crosses the near arm.
        for _, x, y, size, flip, page, tile, src in sorted(entries, reverse=True):
            for n in range((size//8)**2):
                col, row = n % 2, n // 2
                tx = x + (size - 8 - col*8 if flip & 1 else col*8)
                ty = y + (size - 8 - row*8 if flip & 2 else row*8)
                slot = tile + col + 16*row
                if src == "equip":
                    self.cell(tx, ty, slot-64, WEAPON, page, flip)
                elif src == "aux":
                    self.cell(tx, ty, slot-96, SHIELD, page, flip)
                else:
                    if isinstance(src, list):
                        bank, offset, note = src[n]
                        if retained and note in ("P", "D"):
                            offset = retained[slot]
                            if offset is None:
                                continue
                    else:
                        # Fixed sword trails and the ballista chassis share the
                        # native tile bank with the operator. Some chassis parts
                        # come from the per-frame transfer instead.
                        bank, offset = (1, slot) if slot >= first else (0, body[1][slot])
                    if bank:
                        pos = (offset-first)*32
                        buf = fixed
                    else:
                        pos, buf = offset, body[0]
                    if not 0 <= pos <= len(buf)-32:
                        raise ValueError(f"Unmapped character part {tile}, {src}, {pos}")
                    native = self.tile(decode(buf[pos:pos+32]))
                    if isinstance(src, list):
                        self.cell(tx, ty, native, LOCAL, 0 if single else page & 1, flip)
                    else:
                        self.cell(tx, ty, native, TRIM, page, flip)

    def retained_frames(self, rec, frames, pack, body, fixed):
        """P and D flag subtiles not replaced by the current transfer.

        A Pegasus may reuse slots $30 and $31. A Wyvern may reuse $35
        or $36. Keep all original PNG layouts, plus an alternative for
        each preceding character DMA that actually wrote the slot(s).
        Nothing from a previous map, scene or framebuffer is imported.
        """
        history = {}
        for key, layout in pack["frames"].items():
            if not set(layout["flags"]).intersection(("P", "D")):
                continue
            slots = [piece[6] + i%2 + 16*(i//2)
                     for piece in layout["body"] for i, (_, _, note) in enumerate(piece[-1])
                     if note in ("P", "D")]
            alternatives = {}
            # At entry the remaining cells can still contain field graphics.
            # Omit only those cells until an actor transfer replaces them.
            # The original archive pose remains separately addressable.
            begin = len(self.parts)
            self.pieces(layout["body"]+layout["omit"], (body, {}), fixed,
                        rec["firstFixedTile"], False, dict.fromkeys(slots))
            initial = max(frames)+1
            frames[initial] = [begin, len(self.parts)]
            aliases = {-1: initial}
            for prev, previous in pack["frames"].items():
                if not previous["reads"]:
                    continue
                start, length = previous["reads"][0]
                if length < 32*(max(slots)+1):
                    continue
                # Multiple firing poses can refer to the same transfer.
                if start not in alternatives:
                    offsets = {slot: start+slot*32 for slot in slots}
                    begin = len(self.parts)
                    self.pieces(layout["body"]+layout["omit"], (body, {}), fixed,
                                rec["firstFixedTile"], False, offsets)
                    frame = max(frames)+1
                    frames[frame] = [begin, len(self.parts)]
                    alternatives[start] = frame
                aliases[number(prev)] = alternatives[start]
            history[number(key)] = aliases
        if history:
            tag = number(rec["mode"]["pack"])
            if self.retained.setdefault(tag, history) != history:
                raise ValueError("Inconsistent flying layouts")

    def sheet(self, rec):
        mode = rec["mode"]
        identity = (mode["pack"], rec["dynamicSource"], rec["fixedSource"],
                    rec["firstFixedTile"], len(mode["pal"]["words"]))
        if identity in self.by_source:
            return self.by_source[identity]
        pack = self.packs[mode["pack"]]
        body = self.source.stream(number(rec["dynamicSource"]))
        fixed = self.source.stream(number(rec["fixedSource"]))
        frames = {}
        for k, layout in pack["frames"].items():
            reads = {}
            dst = 0
            for origin, length in layout["reads"]:
                for j in range(length//32):
                    reads[dst+j] = origin + 32*j
                dst = (dst+length//32+15)//16*16
            start = len(self.parts)
            self.pieces(layout["body"] + layout["omit"], (body, reads), fixed,
                        rec["firstFixedTile"], len(mode["pal"]["words"]) == 16)
            frames[int(k, 16)] = [start, len(self.parts)]
        for i, parts in self.source.overlays(pack):
            start = len(self.parts)
            self.pieces(parts, None, fixed, rec["firstFixedTile"], False)
            frames[i] = [start, len(self.parts)]
        self.retained_frames(rec, frames, pack, body, fixed)
        self.by_source[identity] = len(self.sheets)
        self.sheets.append([frames.get(i, [0, 0]) for i in range(max(frames)+1)])
        return self.by_source[identity]

    def body_pixels(self, sheet, frame):
        """Compose body-only indices for independent comparison to the PNGs."""
        start, end = self.sheets[sheet][frame]
        output = bytearray(128*128)
        for x, y, tile, attr, flip in CELL.iter_unpack(self.parts[start:end]):
            if attr >= 4:
                continue
            data = self.reverse[tile]
            for k, v in enumerate(data):
                if not v:
                    continue
                u = k ^ (7 if flip & 1 else 0) ^ (56 if flip & 2 else 0)
                output[(y+u//8)*128 + x+u%8] = v + attr*16
        return bytes(output)

    def verify_body(self, archive, folder, rec, sheet):
        colors = rec["mode"]["pal"]["words"]
        for k in rec["ids"]:
            buf = archive.read(folder + "/frames/F" + k + ".png")
            if hashlib.sha256(buf).hexdigest() != rec["sha256"][k]:
                raise ValueError(f"Frame checksum mismatch in {folder}, {k}")
            with Image.open(io.BytesIO(buf)) as im:
                pixels = self.cached_body(sheet, int(k, 16))
                palette = im.getpalette()
                if im.mode != "P" or im.tobytes() != pixels:
                    raise ValueError(f"Character part mismatch in {folder}, {k}")
                for j in set(pixels):
                    if j and tuple(palette[j*3:j*3+3]) != rgb(colors[j]):
                        raise ValueError(f"Palette mismatch in {folder}, {k}")
            self.body_checks += 1

    def original(self, archives):
        pending = []
        for z in archives:
            if json.loads(z.read("data/schema.json"))["fingerprint"] != ORIGINAL:
                raise ValueError("Wrong original frame set")
            for path in z.namelist():
                if path.startswith("data/M") and path.endswith(".json"):
                    self.packs[path[6:8]] = json.loads(z.read(path))
            for path in z.namelist():
                if not path.endswith("/index.json"):
                    continue
                rec = json.loads(z.read(path))
                who, mode = rec["figure"], rec["mode"]
                if rec["pivot"] != [AX, AY] or rec["romSHA256"] != ORIGINAL:
                    raise ValueError(f"Unexpected image or pivot for {path}")
                sheet = self.sheet(rec)
                pack = self.actions.setdefault(number(mode["pack"]), {})
                for action in rec["actions"]:
                    steps = [[number(f), t, number(s), dx or 0] for f,t,s,dx in action["steps"]]
                    events = [[n, number(op), v] for n,op,v,_ in action["events"]]
                    for requests in [action["requests"]] + [a[1] for a in action["aliases"]]:
                        pack.setdefault(number(requests[0]), [steps, events])
                key = who["key"]
                job = number(who["job"])
                actor = number(who["person"] or "0")
                if actor:
                    self.actor_sex[key] = "f" if who["sex"] == "女" else "m"
                parts = self.figures.setdefault(key, {})
                group = int(mode["group"], 16)
                shield = None if group == 3 else self.source.shield(job, actor)
                parts[group] = [number(mode["pack"]), number(mode["motion"]), sheet,
                                self.actor_palette(who, mode["pal"]), self.accessory(shield)]
                for alias in who["aliases"]:
                    other = f"person_{number(alias):02x}_job_{job:02x}"
                    self.figures[other] = parts
                    self.actor_sex[other] = self.actor_sex[key]
                pending.append((z, path.rsplit("/", 1)[0], rec, sheet))
        self.extra_poses(pending)
        self.reverse = list(self.tiles)
        self.cached_body = lru_cache(128)(self.body_pixels)
        for values in pending:
            self.verify_body(*values)
        if len(self.packs) != 41 or self.body_checks != 22255:
            raise ValueError(f"Incomplete source, got {len(self.packs)} packs and {self.body_checks} frames")

    def has_body(self, sheet, frame):
        start, end = self.sheets[sheet][frame]
        return any(attr < 4 for _, _, _, attr, _ in CELL.iter_unpack(self.parts[start:end]))

    def extra_poses(self, pending):
        """Look up compatible transfer layouts for inherited weapons only.

        A pack is interchangeable only within a matching body format. Reuse
        the rider or caster's own dynamic/fixed streams wherever possible.
        Native actor entries and the TS30 M13 sheet always take precedence.
        """
        records = {rec["figure"]["key"]: rec for _, _, rec, _ in pending
                   if rec["mode"]["group"] in ("00", "01", "02")}
        small = {0: 0, 1: 1, 2: 0, 5: 2, 6: 3, 7: 5, 8: 5}
        large = {0: 14, 1: 15, 2: 14, 5: 16, 6: 17, 7: 19, 8: 18}
        for _, _, rec, base in pending:
            job = number(rec["figure"]["job"])
            group = number(rec["mode"]["group"])
            if job <= 14 and (group in (0, 1, 2) or job in (2, 11)):
                # Archers have a much shorter tile stream. Use the matching
                # non-bow horse, retaining the individual's two palettes.
                if job == 2:
                    rec = records["class_00_m_0"]
                elif job == 11:
                    rec = records["class_09_m_0"]
                targets = small if job <= 5 else large
            elif job == 0x10 and group == 0:
                targets = {8: 0x1b}
            elif group in (7, 8) and rec["mode"]["pack"] in ("3C", "3F"):
                # Some casters have a full-size stream with unused, blank
                # layouts. Do not substitute a bare staff or lose a priest
                # while casting. Only use bodies present in the source.
                required = (6, 7, 8, 9, 10, 12, 13, 17) if group == 8 else (14,)
                if any(f"{i:02X}" not in rec["ids"] or
                       not self.has_body(base, i) for i in required):
                    continue
                targets = {7: 0x3c, 8: 0x3f}
            else:
                continue
            if base in self.compatible:
                continue
            entries = {}
            for target, pack in targets.items():
                if target == group or (target == 7 and job == 6):
                    continue
                pose = dict(rec, mode=dict(rec["mode"], pack=f"{pack:02X}"))
                sheet = self.sheet(pose)
                if pack == 5 and target == 7:
                    # The smaller mount has one extra gallop at F06. Its
                    # F07 idle and F08–F14 cast align with M13 at F06–F13.
                    frames = self.sheets[sheet]
                    remapped = frames[:6] + frames[7:]
                    if remapped not in self.sheets:
                        self.sheets.append(remapped)
                    pack, sheet = 0x13, self.sheets.index(remapped)
                entries[target] = [pack, sheet]
            self.compatible[base] = entries

    def ts_magic(self, z):
        """TS supplied a complete body for each M13 layout, without a hand prop."""
        sheets = {}
        script = json.loads(z.read("M13.json"))["data"]
        if script["sequences"] != self.packs["13"]["sequences"]:
            raise ValueError("Incompatible M13 casting sequences")
        for path in z.namelist():
            if not path.endswith("/index.json"):
                continue
            rec = json.loads(z.read(path))
            if (rec["source"] != TS30 or rec["pivot"] != [AX, AY] or
                    rec["group"]["motion"] != "13" or len(rec["steps"]) != 13):
                raise ValueError(f"Unexpected TS30 M13 record for {path}")
            role = rec["role"].lower().split("_")
            if len(role) == 2:
                actor, job = (int(v[1:], 16) for v in role)
                key = f"person_{actor:02x}_job_{job:02x}"
            else:
                actor, job = 0, int(role[0][1:], 16)
                key = "class_" + "_".join([role[0][1:], *role[1:]])
            colors = rec["group"]["pal"]["words"]
            body = rec["group"]["body"]
            # TS keeps the ground shadow of the original M13 mount.
            stand = self.figures["class_0d_m_0"][7][2]
            frames = [self.sheets[stand][0]]
            for k in rec["entries"]:
                with Image.open(io.BytesIO(z.read(path[:-10]+"布局/F"+k+".png"))) as im:
                    if im.mode != "P" or im.size != (128, 128):
                        raise ValueError(f"Unexpected TS30 format for {key} F{k}")
                    pixels = im.tobytes()
                    palette = im.getpalette()
                for j in set(pixels):
                    if j and tuple(palette[j*3:j*3+3]) != rgb(colors[j]):
                        raise ValueError("Unexpected TS palette at "+key)
                if body not in sheets:
                    start = len(self.parts)
                    # Preserve the mount and rider together. The native shield
                    # runs behind these poses and has its own palette.
                    extras = [p for p in script["frames"][k]["omit"] if p[-1] == "aux"]
                    self.pieces(extras, None, None, 0, False)
                    for y in range(0, 128, 8):
                        for x in range(0, 128, 8):
                            cell = b"".join(pixels[row*128+x:row*128+x+8] for row in range(y, y+8))
                            for page in (0, 1):
                                layer = bytes(v & 15 if v >> 4 == page else 0 for v in cell)
                                self.cell(x-AX, y-AY, self.tile(layer), LOCAL, page, 0)
                    frames.append([start, len(self.parts)])
                else:
                    if self.body_pixels(sheets[body], number(k)) != pixels:
                        raise ValueError("Mismatched TS body "+body)
                self.ts_checks += 1
            if body not in sheets:
                self.reverse = list(self.tiles)
                sheets[body] = len(self.sheets)
                self.sheets.append(frames)
            shield = self.accessory(self.source.shield(job, actor))
            self.ts[key] = [19, 19, sheets[body], self.palette(colors), shield]
        if len(self.ts) != 39 or self.ts_checks != 819:
            raise ValueError("Incomplete TS30 casting data")

    def write(self, out):
        weapons = [self.accessory(self.source.gear(i)) for i in range(105)]
        # The skill and weapon rules live in Campaign. The family codes here
        # only select poses, including which weapons can actually be thrown.
        groups = [self.source.read(0x9983ba+i, 1) >> 4 for i in range(105)]
        sex = [int(self.source.read(0x99847f+c, 1) == 1) for c in range(72)]
        no_staff = []
        pos = 0x998f91
        while self.source.read(pos) != 0xffff:
            no_staff.append(self.source.read(pos))
            pos += 2
        # Store byte offsets into a single deduplicated, bounded block.
        bitmaps = b"".join(self.tiles)
        data = bitmaps + self.parts
        out.mkdir(parents=True, exist_ok=True)
        packed = zlib.compress(data, 9)
        (out / "figures.bin").write_bytes(packed)
        manifest = dict(version=3, source=ORIGINAL, ts_source=TS30,
                        size=len(data), sha256=hashlib.sha256(packed).hexdigest(),
                        parts=len(bitmaps), palettes=self.colors,
                        slots=self.accessories, gear=weapons, groups=groups, sex=sex,
                        unarmed=[[self.source.unarmed(j, s) for s in range(2)] for j in range(len(sex))],
                        actors=self.figures, actor_sex=self.actor_sex, casting=self.ts, friendly=self.friendly, accents=self.accents,
                        compatible=self.compatible, sheets=self.sheets,
                        actions=self.actions, retained=self.retained, no_staff=no_staff)
        (out / "figures.json").write_text(encoded(manifest)+"\n", encoding="utf-8")
        print(f"Body comparisons {self.body_checks}, TS30 {self.ts_checks}, "
              f"{len(self.sheets)} sheets, {len(self.tiles)} unique tiles")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sources", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "hd_data/battle")
    args = ap.parse_args()
    bank = Bank(Source(one(args.sources, "*.sfc")))
    archives = [zipfile.ZipFile(one(args.sources, f"FE4-0{i}-*.zip")) for i in range(1, 7)]
    try:
        bank.original(archives)
    finally:
        for z in archives:
            z.close()
    with zipfile.ZipFile(one(args.sources, "FE4-TS30-Mounted-Magic*.zip")) as ts:
        bank.ts_magic(ts)
    bank.write(args.out)


if __name__ == "__main__":
    main()
