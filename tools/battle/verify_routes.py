"""Verify actual encounters by following two routes with controller input only.

Observe the submitted objects, their later display, the two HP counters and
the two OBJ palettes. No change to actors, inventory or combat orders is
made. The castle dialogue takes a different number of ticks on each route.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory

from build_figures import ROOT, one
from replay import BUTTONS, Replay, build_observer
from verify_sprites import characters

ATTACK = ("normal", "crit", "crit2", "msword")


class Observer:
    def __init__(self, core, on_frame=None):
        self.core = core
        self.on_frame = on_frame
        self.submitted = None
        self.scenes = []
        self.current = None
        self.entry = 0
        self.previous = None

    def start(self):
        core = self.core
        roles = [[core.word(base+offset) for offset in (0, 2, 8, 32)] for base in (0x4ebd, 0x4f1d)]
        self.orders = [core.word(0x4f85+i*2) for i in range(core.word(0x4f81, 1)-1)]
        # Status shown at dispatch: maximum HP, level, effective hit rate,
        # attack, defence and terrain. Keep the HP before the first hit.
        stats = [[core.word(base+off) for off in (10, 12, 42, 50, 52, 6)] for base in (0x4ebd, 0x4f1d)]
        self.current = dict(roles=roles, stats=stats, distance=core.word(0x4eab), entry=self.entry,
                            attacks=[], ticks=0, pause=-1, fall=-1)
        self.hashes = {name: hashlib.sha256() for name in ("poses", "hp", "sprites", "palettes")}
        self.last = False

    def end(self):
        if self.orders != [a[1] for a in self.current["attacks"]]:
            raise ValueError("Incomplete attack log")
        self.current.update({k: d.hexdigest() for k, d in self.hashes.items()})
        self.scenes.append(self.current)
        self.current = None
        self.entry = 0

    def advance(self, count=1, key=None):
        core = self.core
        for _ in range(count):
            row, markers = core.sample(True, key)
            shown, self.submitted = self.submitted, row
            if self.current:
                # The preceding list has now been sent to the display.
                self.hashes["sprites"].update(characters(core))
                if self.last:
                    self.end()
            if not self.current:
                if not any(name in ATTACK for name, *_ in markers):
                    self.entry = self.entry+1 if all(row[:2]) else 0
                    continue
                self.start()
            scene = self.current
            tick = scene["ticks"]
            for name, slot, n in markers:
                if name in ATTACK:
                    scene["attacks"].append([tick, n, -1, -1])
                elif name in ("shoot", "spell"):
                    scene["attacks"][-1][2] = tick
                elif name in ("dodge", "impact"):
                    scene["attacks"][-1][3] = tick
                elif name == "effect" and slot == 45:
                    scene["fall"] = tick
                elif name == "effect" and slot == 42:
                    self.last = True
            if not any(row):
                if self.orders != [0x2035] or not self.previous:
                    raise ValueError("Unexpected blank actor list")
                if scene["pause"] < 0:
                    scene["pause"] = tick
                row = self.previous  # Dialogue keeps the last OAM list.
                self.submitted = row
            self.previous = row
            for obj in row:
                self.hashes["poses"].update(struct.pack("<BhhB", *(obj or (255, 0, 0, 0))))
            hp = (core.word(0xd55, 1), core.word(0xd63, 1))
            self.hashes["hp"].update(bytes(hp))
            if self.on_frame:
                self.on_frame(len(self.scenes), tick, shown, row, markers, hp)
            for side in (0, 1):
                self.hashes["palettes"].update(struct.pack("<15H", *core.body_palette(side)))
            scene["ticks"] += 1
            if scene["fall"] >= 0 and tick == scene["fall"]+116:
                self.last = True


def observe(core, source, cold, on_frame=None):
    trace = Observer(core, on_frame)
    core.watch.consume()
    if cold:
        core.third_turn(trace.advance)
        trace.advance(1600)
    else:
        # Replay.__init__ has already consumed the first 2858 inputs.
        cursor = 2859
        with one(source, "06*.csv").open(encoding="utf-8-sig") as f:
            buttons = list(csv.reader(f))[1:]
        for leg, start, key, n, end in buttons:
            if leg == "B" and int(start) >= cursor:
                trace.advance(int(start)-cursor)
                trace.advance(int(n), BUTTONS.get(key, key))
                cursor = int(end)+1
    expected = 6 if cold else 4
    if len(trace.scenes) != expected or trace.current:
        raise ValueError("Incomplete input route")
    return trace.scenes


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sources", type=Path)
    ap.add_argument("core", type=Path)
    ap.add_argument("out", type=Path)
    args = ap.parse_args()
    scenes = []
    with TemporaryDirectory() as temp:
        adapter = build_observer(Path(temp))
        for cold in (False, True):
            core = Replay(args.sources, args.core.resolve(), adapter, cold=cold)
            try:
                scenes.extend(observe(core, args.sources, cold))
            finally:
                core.close()
    lines = json.loads((ROOT/"content/campaign/zh_cn.json").read_text())["entries"]
    for scene in scenes:
        if scene["pause"] >= 0:
            scene["quote"] = lines["318ECD"][0]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(scenes, indent=2, ensure_ascii=False)+"\n")
    print("Controller-only encounters", len(scenes), "ticks", sum(s["ticks"] for s in scenes))


if __name__ == "__main__":
    main()
