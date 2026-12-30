"""Isolate the animated spell planes for the HD battle renderer.

Use the same supplied cartridge, controller route, observer and action packs
as capture.py. On a disposable copy of each frame replace *only* the three
terrain palettes with solid black, then white. Restore before taking the
next real step. Compare the real replay byte for byte with a control without
any of those steps. No CPU/save state or audio is written.
"""
import argparse
import ctypes as C
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from capture import catalog, DISTANT, flags, MAGIC, RESULT, SPELLS
from replay import Replay, build_observer, environment
from verify_terrain import ATTACK, TerrainStudy

# Every native ranged-sword profile, plus the four caster profiles.
# Keep the recorded cases first so packing the compact viewer only
# requires the pages for those cases.
SWORDS = (15, 16, 17, 18, 19)
BLADES = (0x80, 0x8e, 0x98, 0x9c, 0xa0, 0xa1, 0xa4, 0xb9, 0xba, 0xd9)


def trials():
    samples = [(15, 0x80, 0x37, 2), (16, 0xd9, 0x36, 2), (17, 0x8e, 0x36, 2),
               (17, 0x80, 0x36, 2), (18, 0xd9, 0x36, 2), (18, 0xa0, 0x36, 2),
               (19, 0x80, 0x36, 2), (62, 0x3c, 0x36, 2), (76, 0x3c, 0x36, 4),
               (77, 0x13, 0x36, 2)]
    samples.extend((i, pack, 0x36, 2) for i in SWORDS for pack in BLADES)
    samples.extend((i, pack, 0x36, n) for i in range(62, 85) for pack in MAGIC
                   for n in ((4,) if i in DISTANT else (2, 1)))
    for item, pack, other, distance in dict.fromkeys(samples):
        for left in (0, 1):
            for result in ("A", "M"):
                yield item, pack, other, distance, left, result
            if (item, pack) in ((18, 0xa0), (18, 0xd9), (17, 0x8e), (77, 0x13)):
                yield item, pack, other, distance, left, "AA"

    # $95:B6D0 uses the physical defender's opening distance if both
    # sides actually attack at one tile. Six different spacings occur.
    for item in SPELLS:
        for pack in (MAGIC if item in (62, 72, 78) else (0x13, 0x3c)):
            for other in (0x36, 0x0e, 0x18, 0x21, 0x24, 0x00):
                for left in (0, 1):
                    for result in ("RA", "RM"):
                        yield item, pack, other, 1, left, result


def field_trials():
    # The single-plane controller changes the opening hold or the
    # submitted pictures of these spells even after aligning to impact.
    for item in (64,70,79,80,83,84):
        for pack in MAGIC:
            for left in (0,1):
                for word in ("A","M"):
                    yield item, pack, 0x36, 2, left, word


def key(item, pack, other, distance, left, sequence):
    return f"{item}-{pack:02x}{other:02x}{distance}-{left}{sequence}"


@C.CFUNCTYPE(C.c_bool, C.c_uint, C.c_void_p)
def planes(code, data):
    if code == 15:  # RETRO_ENVIRONMENT_GET_VARIABLE
        pair = C.cast(data, C.POINTER(C.c_char_p))
        option = pair[0]
        if option.startswith(b"snes9x_layer_"):
            pair[1] = b"disabled" if option == b"snes9x_layer_5" else b"enabled"
            return True
    return environment(code, data)


class MagicStudy(TerrainStudy):
    def __init__(self, core, source):
        super().__init__(core)
        self.roles, self.addresses = catalog(source)
        self.snapshot = C.create_string_buffer(core.lib.retro_serialize_size())
        self.colors = C.addressof(C.c_uint8.in_dll(core.lib, "PPU")) + 0x46 + 96

    def matte(self):
        core = self.game
        state = self.snapshot
        if not core.lib.retro_serialize(state, len(state)):
            raise ValueError("Could not checkpoint the current picture")
        layers = []
        for value in (0, 255):
            C.memset(core.ram + 0x160, value, 96)
            core.run()
            core.watch.consume()
            layers.append(self.field)
            if not core.lib.retro_unserialize(state, len(state)):
                raise ValueError("Could not restore the current picture")
        return layers

    def run(self, item, pack, other, distance, left, sequence, isolate, terrain=None):
        hero = (*self.roles[pack][1][:3], item)
        foe = self.roles[other][1]
        counter = sequence.startswith("R")
        if counter:
            commands = [0x60 + left + RESULT[sequence[-1]],
                        flags(other, distance) + (1-left) + RESULT["A"]]
        else:
            commands = [0x60 + left + RESULT[c] for c in sequence+"A"]
        core = self.game
        stage = {} if terrain is None else dict(terrain=terrain[::-1] if left else terrain,
                                               left_initiator=bool(left),chapter=0)
        core.prepare(*((foe, hero) if left else (hero, foe)), distance, commands, False, **stage)
        actor = core.word(0xb19+left*67, 3)
        if distance < 3 and actor != self.addresses[pack & 127]:
            raise ValueError("Unexpected casting pack")
        start = release = marker = -1
        skip = 0 if counter else len(sequence) - 1
        digest = hashlib.sha256()
        positions, palette, layers = [], [], []
        for n in range(3000):
            pair = self.matte() if isolate and release >= 0 else None
            row, signals = core.sample()
            if any(kind in ATTACK for kind, _, _ in signals):
                if skip:
                    skip -= 1
                    continue
                if start >= 0:
                    break
                start = n
            if start < 0:
                continue
            t = n - start
            if t and ("effect", 42, 0) in signals:
                break
            for kind, _, _ in signals:
                if kind == "spell":
                    release = t
                elif kind in ("impact", "dodge"):
                    marker = t
            digest.update(self.field)
            positions.append([row[i][1] if row[i] else -1000 for i in (left, 1-left)])
            palette.append(C.string_at(self.colors, 96))
            if pair:
                layers.append(pair)
        else:
            raise ValueError("Missing end of spell")
        if not 0 < release < marker < len(positions):
            raise ValueError("Missing launch or impact/evade marker")
        evidence = (digest.hexdigest(), release, marker, positions, b"".join(palette))
        return evidence, layers

    def capture(self, case, path, terrain=None):
        control, _ = self.run(*case, False, terrain)
        observed, layers = self.run(*case, True, terrain)
        if control != observed:
            raise ValueError(f"Frame or object timing changed during isolation: {case}")
        digest, release, marker, feet, palette = observed
        if len(layers) != len(feet) - release - 1:
            raise ValueError("Incomplete effect")
        frames = np.frombuffer(b"".join(a for pair in layers for a in pair), "<u2").reshape(-1, 2, 112, 256)
        np.savez_compressed(path, layers=frames, positions=np.array(feet), digest=digest,
                            markers=np.array([release, marker]), palette=np.frombuffer(palette, "<u2").reshape(-1, 48))
        print(path.stem, len(feet), release, marker, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("core", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temp:
        game = Replay(args.source, args.core.resolve(), build_observer(Path(temp)), options=planes)
        try:
            study = MagicStudy(game, args.source)
            for case in trials():
                path = args.out / (key(*case) + ".npz")
                if not args.resume or not path.exists():
                    study.capture(case, path)
            for case in field_trials():
                path = args.out / (key(*case) + "-25-4.npz")
                if not args.resume or not path.exists():
                    study.capture(case, path, terrain=(25,4))
        finally:
            game.close()


if __name__ == "__main__":
    main()
