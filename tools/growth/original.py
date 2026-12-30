"""Run the supplied cartridge's growth routines. No ROM, audio or frames are saved."""
import hashlib
from pathlib import Path
import struct
import sys

ACTORS = 0x3ADF5
LINEAGES = 0x389C9
FAMILIES = 0x38993
# HP, Str, Mag, Skl, Spd, Def, Res, Lck. Each of these calls $84A649.
READERS = (0x84A464, 0x84A48E, 0x84A4B2, 0x84A4D6, 0x84A4FA, 0x84A51E, 0x84A542, 0x84A566)
SHA256 = "d942514647a0249fbb827a0e292d0fcf8df7fef2b74fbcc31376c70f7d112df1"


def word(data, offset):
    return struct.unpack_from("<H", data, offset)[0]


def record(data, table, index):
    return table + word(data, table + 2 * index)


def u16(value):
    return struct.pack("<H", value)


class Diagnostic:
    """Small in-memory 65816 caller. Arithmetic, inheritance and rolls run in the game."""

    def __init__(self):
        # SEI; native mode; 16-bit registers; stack at the end of the WRAM mirror.
        self.code = bytearray.fromhex("78 18 fb c2 30 a2 ff 1f 9a")

    def save(self, dest):
        self.code += b"\x8d" + u16(dest)

    def write(self, dest, value):
        self.code += b"\xa9" + u16(value)
        self.save(dest)

    def call(self, address):
        self.code += b"\x22" + address.to_bytes(3, "little")

    def bridge(self, address):
        # The local subroutines in bank 84 use RTS. Put JSR/RTL in mirrored WRAM.
        self.write(0x1800, 0x20 | ((address & 255) << 8))
        self.write(0x1802, 0x6B00 | (address >> 8))

    def finish(self):
        self.write(0x1500, 0x5AA5)
        self.code += b"\x80\xfe"
        return self.code

    def link(self, profile):
        self.write(0x1017, profile & 0xFFFF)
        self.write(0x1019, profile >> 16)

    def growth(self, dest):
        for i, reader in enumerate(READERS):
            self.call(reader)
            self.save(dest + 2 * i)


def fixed(image, actor):
    start = record(image, ACTORS, actor - 1)
    if image[start] not in (0, 2) or word(image, start + 13) != actor:
        raise ValueError(f"Unexpected fixed actor {actor}")
    return start + 13


def measure(image, run, actor, mother=0, father=0):
    start = record(image, ACTORS, actor - 1)
    d = Diagnostic()
    d.write(0x56F, 0x1010)
    d.write(0x1010, 0)
    d.write(0x1014, 0x1100)
    d.write(0x1016, 0x7E)
    if mother:
        # The same two expanded records as $848F83. Source both parents from ROM.
        for parent, dest in ((mother, 0xEB84), (father, 0xEC12)):
            d.link(0x800000 + fixed(image, parent))
            d.write(0x58D, dest)
            d.write(0x58F, 0x7F)
            d.call(0x84A1BA)
        d.write(0x1010, 1)
        d.link(0x7E1180)
        d.code += b"\xa0" + u16(start & 0xFFFF)
        d.call(0x87A869)
        d.growth(0x1400)
        # Keep the birth profile separately before the story fixes Seliph's lineage.
        d.code += bytes.fromhex("a2 14 00 bd 80 11 9d c0 11 ca ca 10 f6")
        if actor == 25:
            d.bridge(0x835E)
            d.call(0x841800)
    else:
        base = fixed(image, actor)
        d.link(0x800000 + base)
        d.write(0x1010, image[start])
    d.growth(0x1420)
    ram = run(d.finish())
    profile = ram[0x1180:0x1196] if mother else image[base:base + 22]
    if word(profile, 0) != actor:
        raise ValueError(f"Unexpected result for {actor}/{father}")
    row = dict(actor=actor, mother=mother, father=father, pc=start,
               personal=list(profile[7:15]), blood=int.from_bytes(profile[18:22], "little"),
               total=list(struct.unpack_from("<8H", ram, 0x1420)))
    if mother:
        row.update(preBlood=int.from_bytes(ram[0x11D2:0x11D6], "little"),
                   preTotal=list(struct.unpack_from("<8H", ram, 0x1400)))
    return row


def rolls(run, rate):
    d = Diagnostic()
    d.bridge(0xACE7)
    for roll in range(100):
        # $80A73A pre-increments the index and decrements the stored draw, wrapping 0.
        d.code += bytes.fromhex("9c a2 04")
        d.write(0x46C, (roll + 1) % 100)
        d.code += b"\xa9" + u16(rate)
        d.call(0x841800)
        d.code += b"\xad" + u16(0x574)
        d.save(0x1000 + 2 * roll)
    return list(struct.unpack_from("<100H", run(d.finish()), 0x1000))


def collect(image, run):
    bloods = []
    for i in range(13):
        pc = record(image, LINEAGES, i)
        bloods.append(dict(id=i, pc=pc, growth=list(struct.unpack_from("<8b", image, pc + 2))))
    mothers = {}
    for j in range(9):
        pos = record(image, FAMILIES, j)
        for child in (word(image, pos), word(image, pos + 2)):
            if child:
                mothers[child] = 16 + j
    cases = []
    for actor in range(1, 1 + word(image, ACTORS) // 2):
        kind = image[record(image, ACTORS, actor - 1)]
        if kind == 3:
            continue  # A class template has no personal rates.
        if kind != 1:
            cases.append(measure(image, run, actor))
            continue
        mother = mothers[actor]
        fathers = (1,) if mother == 16 else (6,) if mother == 17 else (2, 3, 4, 5, *range(7, 16))
        for father in fathers:
            cases.append(measure(image, run, actor, mother, father))
    rates = sorted({number for row in cases for number in row["total"]})
    return dict(sha=SHA256, bloods=bloods, cases=cases,
                rolls={str(g): rolls(run, g) for g in rates})


def execute(game: Path, rom: Path, core: Path):
    image = rom.read_bytes()
    if hashlib.sha256(image).hexdigest() != SHA256:
        raise ValueError("Use the project's 4 MiB reference ROM without a copier header.")
    # Reuse the checked-out game's diagnostic boot and muted libretro callbacks.
    sys.path.insert(0, str(game / "tools/map_tiles"))
    try:
        from probe import Probe, _test_cart
    finally:
        sys.path.pop(0)
    machine = Probe(core)
    try:
        def run(code):
            return machine._boot(bytes(_test_cart(image, code)), True)[0]
        return collect(image, run)
    finally:
        machine.close()
