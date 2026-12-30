"""Measure sacred weapon intros, resurrection and the Pavise OBJ plane.

Uses the supplied cartridge, packs and two controller routes. No sound,
machine state, scenery, characters or HUD imagery is retained.
"""
import argparse
import ctypes as C
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from build_figures import ROOT, ORIGINAL
from capture import flags, DISTANT, MAGIC, SPELLS
from capture_magic import MagicStudy, SWORDS, planes
from replay import Replay, build_observer
from verify_terrain import ATTACK

RELICS = (20, 21, 22, 35, 36, 44, 54, 65, 70, 75, 80, 84, 98)
SEAL = ("effect", 75, 0x43)
SHIELD = ("effect", 10, 0x3f)


class Signals(MagicStudy):
    def introduction(self, item, left=0, measure=False):
        family = self.game.items[str(item)]["weapon_type"]
        staff = family == 4
        p = (0x0e, 0x0f, 0x36, 4, 5)[family] if family < 5 else 0x3c
        n = 2 if family == 3 else 1
        a = (*self.roles[p][1][:3], item)
        b = self.roles[0x36][1]
        flag = flags(p, n) + left
        commands = [0x102] if staff else [flag+8, flag+0x300]
        game = self.game
        game.prepare(*((b, a) if left else (a, b)), n, commands, False, 0 if item == 98 else 8)
        seals, starts, rows = [], [], []
        for tick in range(2000):
            if measure and seals and 0 < tick-seals[0] < 41:
                black, _ = self.matte()
                panel = np.frombuffer(black, "<u2").reshape(112, 256)[:111]
                if np.any(panel != panel[:, :1]):
                    raise ValueError("Unexpected picture in the whiteout")
                rows.extend((panel[:, 0] >> 11).tolist())
            _, events = game.sample(True)
            if SEAL in events:
                seals.append(tick)
                if measure:
                    rows.extend([0]*111)
            if (staff and ("go", 0, 5) in events) or any(k in ATTACK for k, _, _ in events):
                starts.append(tick)
                if len(starts) == (1 if staff else 2):
                    break
        if not starts or seals != ([starts[0]-41] if item in RELICS else []):
            raise ValueError(f"Unexpected seal for {item}: {starts} {seals}")
        return [item, left, starts, seals], rows

    def combined(self):
        g = self.game
        g.prepare((1, 6, 0, 21), (49, 39, 0, 44), 1,
                  [0x13fe, 0x02fe, 0, 0x301, 0x02fe, 0, 0x301], False)
        seals, skills, blows = [], [], []
        for t in range(1500):
            _, events = g.sample(True)
            if SEAL in events:
                seals.append(t)
            skills.extend([t, v] for k, _, v in events if k == "skill")
            if any(k in ATTACK for k, _, _ in events):
                blows.append(t)
                if len(blows) == 4:
                    break
        if len(blows) != 4 or seals != [blows[0]-41, blows[1]-41] or skills != [
                [blows[0]-97, 0x13fe], [blows[0]-46, 0x02fe], [blows[2]-5, 0x02fe]]:
            raise ValueError(f"Unexpected joint order {blows} {skills} {seals}")
        return dict(dispatch=blows, skills=skills, seals=seals)

    def panel(self, left):
        # Priority-three OBJ tiles 7B..7D draw the two ends and five
        # middle segments. Color math can hide these on bright spell frames.
        oam = C.string_at(self.oam, 544)
        for i in range(8):
            x, y, tile, attr = oam[4*i:4*i+4]
            if (attr & 48) != 48 or tile != 0x7b or y >= 128:
                continue
            if (oam[512+i//4] >> (2*(i%4))) & 1:
                x -= 256
            return (248-x if left else x, y-16+4)
        return None

    def block(self, item, p, n, left, other=0x36):
        g = self.game
        a = (*self.roles[p][1][:3], item)
        b = self.roles[other][1]
        cmd = flags(p, n)+left
        g.prepare(*((b, a) if left else (a, b)), n, [0x02fe, cmd, cmd+0x300], False)
        start = hit = guard = seal = -1
        panels = []
        for t in range(1600):
            row, events = g.sample(True)
            if SHIELD in events:
                guard = t
            if SEAL in events:
                seal = t
            if any(k in ATTACK for k, _, _ in events):
                if start >= 0:
                    break
                start = t
            if start < 0:
                continue
            if any(k == "impact" for k, _, _ in events):
                hit = t
            pos = self.panel(left)
            if pos:
                who = row[1-left]
                base = (256-who[1] if left else who[1]) if who else 0
                panels.append([t, pos[0]-base, pos[1]-84])
        if guard < 0 or start-guard != (46 if seal >= 0 else 5) or hit < start:
            raise ValueError(f"Unexpected Pavise dispatch {item} {p} {n} {left} {guard} {start} {hit}")
        if panels:
            first = panels[0][0]
            for entry in panels:
                entry[0] -= first
            return [hit-start, first-hit, panels]
        return [hit-start, None, []]

    def capture_signals(self):
        self.oam = C.addressof(C.c_uint8.in_dll(self.game.lib, "PPU"))+0x85c
        white, intros, guards, shapes, evidence = [], [], {}, [], {}
        for item in (*RELICS, 1, 28, 40, 49, 62, 88, 122, 123, 124, 125, 132, 136):
            for left in range(1 if self.game.items[str(item)]["weapon_type"] == 4 else 2):
                entry, pulse = self.introduction(item, left, item in RELICS)
                intros.append(entry)
                if pulse:
                    if len(pulse) != 41*111 or (white and white != pulse):
                        raise ValueError(f"Whiteout changed for {item} {left}")
                    white = pulse
        combined = self.combined()
        print("Intro checks", len(intros), combined, flush=True)
        cases = [(role[-1], p, 2 if group in (3, 5, 6) else 1)
                 for p, (group, role) in self.roles.items()
                 if p < 128 and p != 92 and group in (0, 1, 2, 3, 5, 6)]
        cases += [(i, 92, 4) for i in range(58, 62)]
        cases += [(i, p, 2) for i in SWORDS for p in self.roles if p >= 128]
        cases += [(i, p, 4 if i in DISTANT else 2) for i in range(62, 85) for p in MAGIC]
        for item, p, n in cases:
            for left in range(2):
                contact, offset, panels = self.block(item, p, n, left)
                if panels not in shapes:
                    shapes.append(panels)
                number = shapes.index(panels)
                key = f"{p:02x}.{item if p >= 128 or item >= 58 else 0}.{left}"
                guards[key] = [offset, number]
                evidence[key] = [item, n, contact, offset, number, len(panels)]
            print(item, hex(p), n, contact, offset, number, len(panels), flush=True)
        # The split screen fixes the feet. Keep only the shield expansion
        # up to the impact, measured before any recoil in the M0E trial.
        offset, row = guards["0e.0.0"]
        fixed = [x for age, x, y in shapes[row] if age <= -offset]
        for track in shapes:
            if track and [entry[0] for entry in track] != [entry[0] for entry in shapes[row]]:
                raise ValueError("Unexpected Pavise flash cadence")
        # The starting offset belongs to the defender's pose pack. A
        # pegasus rider holds the shield further forward than a mage.
        # Compare both directions and two attacks with different scroll.
        anchors = {}
        checks = 0
        for other in self.roles:
            if other >= 128:
                continue
            for item, p in ((49, 4), (70, 0x3c)):
                for left in (0, 1):
                    _, age, points = self.block(item, p, 2, left, other)
                    reference, index = guards[f"{p:02x}.{0 if p == 4 else item}.{left}"]
                    base = shapes[index]
                    dx = points[0][1] - base[0][1]
                    dy = points[0][2] - base[0][2]
                    if (anchors.setdefault(str(other), [dx, dy]) != [dx, dy] or age != reference or
                            len(points) != len(base) or any(a[2]-b[2] != dy for a,b in zip(points,base))):
                        raise ValueError(f"Inconsistent shield anchor on {other} versus {p}")
                    checks += 1
        # At one space the camera can stay put. Keep a separate X path
        # when a tome has a distinct close-range reaction.
        close = {}
        for item in SPELLS:
            for p in MAGIC:
                for left in (0, 1):
                    hit, age, points = self.block(item, p, 1, left)
                    key = f"{p:02x}.{item}.{left}"
                    if points not in shapes:
                        shapes.append(points)
                    index = shapes.index(points)
                    close[key] = [hit, age, index]
                    if guards[key] != [age, index]:
                        guards[key+".near"] = [age, index]
        data = dict(white=white, guards=guards, panels=shapes, fixed=fixed, anchors=anchors)
        report = dict(source=ORIGINAL, introductions=intros, combined=combined, guards=evidence,
                      anchors=anchors, anchorChecks=checks, near=close, whiteout=hashlib.sha256(bytes(white)).hexdigest())
        return data, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("core", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        game = Replay(args.source, args.core.resolve(), build_observer(Path(temp)), options=planes)
        try:
            data, report = Signals(game, args.source).capture_signals()
        finally:
            game.close()
    for path, values in (("hd_data", data), ("validation", report)):
        (ROOT/path/"battle/signals.json").write_text(json.dumps(values, separators=(",", ":"))+"\n")
    print("Pavise", len(report["guards"])+len(report["near"]), "profiles", len(data["panels"]),
          "distinct motion tracks", report["anchorChecks"], "anchor checks")


if __name__ == "__main__":
    main()
