"""Check terrain selection and the battlefield fade on the original cartridge.

Run the unmodified prologue first. The later controlled trials change the
battle summary in WRAM before dispatch. Save observations only, never frames,
states or cartridge bytes. Right and left mean physical screen positions.
"""
import argparse
import csv
import ctypes as C
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from build_figures import one
from replay import BUTTONS, Replay, build_observer

ATTACK = ("normal", "crit", "crit2", "msword")
SWORDS = (15, 16, 17, 18, 19)
PHYSICAL = {31: (5, 1, 0), 45: (69, 38, 0), 49: (7, 2, 0)}
TWO_TILES = (*SWORDS, *PHYSICAL, 62, 72)
BALLISTAS = (58, 59, 60, 61)
SPELLS = (66, 71, 76, 82)
BLACK = bytes(112 * 512)


def blizzard(frames, contact):
    """Measure the onset / end and the two strongest diagonal motions."""
    # Use the flank clear of both sprites. The field is stationary before
    # the snow starts and after it ends. Shake at contact is irrelevant.
    def moving(i):
        return any(frames[i][x:x+190] != frames[i-1][x:x+190] for x in range(0, len(BLACK), 512))

    start = next(i for i in range(contact-120, contact-85) if moving(i))
    end = next(i for i in range(contact+70, contact+40, -1) if moving(i))

    def flakes(i):
        screen = memoryview(frames[i]).cast("H")
        return {(x, y) for y in range(112) for x in range(256) if not 97 <= x < 165
                and (screen[y*256+x] & 31) > 19 and (screen[y*256+x] >> 11) > 19}

    a = flakes(contact-72)
    b = flakes(contact-69)
    scores = {}
    for step in range(-9, 10):
        if step:
            scores[step] = sum((x+3*step, y+3*abs(step)) in b for x, y in a)
    speeds = sorted(scores, key=scores.get, reverse=True)
    first = speeds[0]
    second = next(step for step in speeds if abs(step-first)>1)
    return [start-contact, end-contact, first, second]


class TerrainStudy:
    def __init__(self, game):
        self.game = game
        self.field = self.hud = None
        self.callback = C.CFUNCTYPE(None, C.c_void_p, C.c_uint, C.c_uint, C.c_size_t)(self.frame)
        game.lib.retro_set_video_refresh(self.callback)

    def frame(self, pixels, width, height, pitch):
        if not pixels:
            return
        if (width, height) != (256, 224):
            self.field = None
            return
        # The core provides RGB565 with padding between rows. Exclude
        # the upper letterbox, HUD and its frame from the fade test.
        self.field = b"".join(C.string_at(pixels + y*pitch, 512) for y in range(16, 128))
        self.hud = C.string_at(pixels + 144*pitch, 512)

    def controller(self, sources):
        # Replay already followed A and the first 2858 frames of B.
        buttons = {}
        with one(sources, "06*.csv").open(encoding="utf-8-sig") as f:
            for leg, start, key, count, _ in list(csv.reader(f))[1:]:
                if leg == "B":
                    for t in range(int(start), int(start)+int(count)):
                        buttons[t] = BUTTONS.get(key, key)
        game = self.game
        entry = None
        for t in range(2859, max(buttons)+1):
            game.sample(key=buttons.get(t))
            if entry is None and game.word(0x4eab)==2 and game.word(0x4f85)==0x2035:
                entry = t
            if entry is not None and t-entry==310:
                if self.field == BLACK or not self.hud.strip(b"\0"):
                    raise ValueError("Missing original encounter")
                return dict(route="B", frame=t, distance=game.word(0x4eab),
                            actors=[game.word(0x4ebd), game.word(0x4f1d)],
                            terrain=[game.word(0x4ec3), game.word(0x4f23)],
                            screen=hashlib.sha256(self.field).hexdigest())
        raise ValueError("No castle defence on this route")

    def trial(self, item, left=False, terrain=(3, 4), distance=4, chapter=0, outcome="A", weather=False):
        actor = (69, 67, 0, item) if item in BALLISTAS else (56, 52, 0, item)
        if item in SWORDS:
            actor = (57, 63, 1, item)
        if item in PHYSICAL:
            actor = (*PHYSICAL[item], item)
        target = (69, 38, 0, 45)
        roles = (target, actor) if left else (actor, target)
        code = (32 if item in BALLISTAS or item in PHYSICAL else 96) + int(left)
        flag = {"A": 768, "B": 772, "M": 8}[outcome]
        # A second command delimits the first, independently of recovery.
        game = self.game
        game.prepare(*roles, distance, [flag+code, 768+code], False, terrain=terrain,
                     left_initiator=left, chapter=chapter)
        ticks = -1
        blackout = []
        first_target = release = impact = None
        origin = None
        dodge = []
        samples = []
        frames = []
        for _ in range(760):
            row, markers = game.sample()
            events = [name for name, slot, value in markers]
            if any(name in ATTACK for name in events):
                if ticks >= 0:
                    break
                ticks = 0
            if ticks < 0:
                continue
            if self.field is None or not self.hud.strip(b"\0"):
                raise ValueError(("Missing screen / HUD", item, ticks))
            if first_target is None and row[1-int(left)]:
                first_target = ticks
            if "shoot" in events or "spell" in events:
                release = ticks
            if "impact" in events or "dodge" in events:
                impact = ticks
            if distance == 2:
                if not all(row[:2]):
                    raise ValueError(("Missing fighter", item, ticks))
                # Read the two world positions directly. The displayed
                # object coordinates include the current scroll instead.
                if outcome == "M":
                    x = game.word(0xaf9 + (1-int(left))*67)
                    if impact is None:
                        origin = x
                    elif not dodge or x-origin != dodge[-1][1]:
                        dodge.append([ticks-impact, x-origin])
            if weather:
                frames.append(self.field)
            if self.field == BLACK:
                blackout.append(ticks)
            if ticks == 0 or (distance == 2 and ticks == impact) or (blackout and ticks == blackout[-1]+8):
                # Compare the top strip of the scenery without either sprite.
                samples.append(hashlib.sha256(self.field[:16*512]).hexdigest())
            ticks += 1
        else:
            raise ValueError(("No next command", item, left, terrain, outcome))
        order = list(reversed(terrain)) if left else list(terrain)
        if [game.word(0xd44), game.word(0xd46)] != order:
            raise ValueError("Initiator/defender terrain was swapped")
        if None in (release, impact, first_target) or len(samples) != 2:
            raise ValueError(("Incomplete attack", item, ticks))
        if distance == 2:
            if blackout or first_target:
                raise ValueError("Unexpected ranged pan")
        elif not blackout or blackout != list(range(blackout[0], blackout[-1]+1)):
            raise ValueError("Broken transition")
        result = dict(item=item, left=left, terrain=list(terrain), chapter=chapter, distance=distance,
                      outcome=outcome, ticks=ticks, release=release, contact=impact, target=first_target,
                      black=[blackout[0], blackout[-1]] if blackout else [], sky=samples)
        if weather:
            result["blizzard"] = blizzard(frames, impact)
        if dodge:
            result["dodge"] = dodge
        return result


    def followup(self, actor, target_item, path, left):
        """Read the victim's absolute dispatch positions, independent of scroll."""
        target = (69, 38, 0, target_item)
        roles = (target, actor) if left else (actor, target)
        commands = []
        for mark in path:
            item = actor[3] if mark.isupper() else target_item
            code = 0x20 if item in PHYSICAL else 0x60
            commands.append(code + (8 if mark.upper()=="M" else 0x300) + (left ^ mark.islower()))
        game = self.game
        game.prepare(*roles, 2, commands, False, terrain=(25, 1), left_initiator=left, chapter=0)
        starts = []
        victim = 1-int(left)
        for _ in range(2200):
            _, events = game.sample()
            if any(name in ATTACK for name, _, _ in events):
                starts.append(game.word(0xaf9+67*victim))
                if len(starts)==len(commands):
                    return [*actor[:2], actor[3], target_item, path, int(left),
                            [x-starts[0] for x in starts]]
        raise ValueError(("Incomplete exchange", actor, target, path, left))

    def two_rounds(self, left):
        """Measure the full battle through the real end command, with no dummy hit."""
        archer, raider = (7, 2, 0, 49), (69, 38, 0, 45)
        roles = (raider, archer) if left else (archer, raider)
        commands = [0x28, 0x29, 0x0e20, 0x28, 0x0821, 0x28]
        game = self.game
        game.prepare(*roles, 2, [word ^ int(left) for word in commands], False,
                     first_hp=36 if left else 32, target_hp=32 if left else 36,
                     terrain=(1, 25) if left else (25, 1), left_initiator=left, chapter=0)
        rows = []
        for frame in range(1600):
            _, events = game.sample()
            position = game.word(0xaf9+67*(1-int(left)))
            for name, slot, _ in events:
                if name in ATTACK:
                    if not rows:
                        start, origin = frame, position
                    rows.append([frame-start, -1, -1, position-origin])
                elif rows and name == "shoot":
                    rows[-1][1] = frame-start
                elif rows and name in ("dodge", "impact"):
                    rows[-1][2] = frame-start
            if rows and ("effect", 42, 0) in events:
                if len(rows)!=len(commands) or any(min(row[:3])<0 for row in rows):
                    raise ValueError(("Missing dispatch, release or contact", left, rows))
                return dict(left=left, attacks=rows, ticks=frame-start+1, rest=position-origin)
        raise ValueError(("Missing end command", left))


def observe(study, sources):
    rom = study.game.rom
    table = 0x98a9f0 & 0x3fffff
    normal = list(rom[table:table+26])
    winter = list(rom[table+26:table+52])
    route = study.controller(sources)
    if route["actors"] != [7, 77] or route["terrain"] != [9, 12]:
        raise ValueError("Controller route changed")
    ranges = []
    sidesteps = []
    for item in (*TWO_TILES, *BALLISTAS, *SPELLS):
        for left in (False, True):
            ranges.append(study.trial(item, left, distance=2 if item in TWO_TILES else 4,
                                      weather=item==76))
            if item in TWO_TILES:
                # Use the same roads as the action bank to isolate the
                # character movement from landscape-dependent spell timing.
                miss = study.trial(item, left, terrain=(25, 25), distance=2, outcome="M")
                sidesteps.append([item, int(left), miss["release"], miss["contact"], miss["dodge"]])
    for terrain in ((3, 3), (4, 3), (4, 4), (1, 25), (25, 1)):
        for item, distance in ((18, 2), (76, 3)):
            ranges.append(study.trial(item, terrain=terrain, distance=distance))
    for outcome in ("M", "B"):
        ranges.append(study.trial(76, outcome=outcome, distance=10))
    ranges.append(study.trial(76, chapter=4))
    # Hold one end of the shot constant. Exercise each distinct background,
    # including the snow bank, once as origin and once as target. Check the
    # 1-tick differences for Blizzard on a second type of origin as well.
    # Read before the next dispatch. Each prefix contains only dodges by
    # the initial recipient, so weapon recoil and hit pushback are excluded.
    followups = [study.followup(actor, item, path, left)
                 for actor, item, path in (
                     ((7, 2, 0, 49), 40, "MA"), ((7, 2, 0, 49), 45, "MMMA"),
                     ((14, 3, 0, 45), 45, "MMMA"), ((14, 3, 0, 45), 45, "Ma"),
                     ((5, 1, 0, 31), 45, "Ma"), ((2, 0, 0, 17), 45, "Ma"),
                     ((56, 52, 0, 62), 45, "MMMA"))
                 for left in (False, True)]
    windows = []
    for chapter, bank in ((0, normal), (4, winter)):
        for art in sorted(set(bank)):
            if chapter and art in normal:
                continue
            terrain = bank.index(art)
            if art == bank[3]:
                terrain = 3
            for item, a, b in [(i, terrain, 3) for i in SPELLS] + [
                (58, 3, terrain), (71, 3, terrain), (76, 3, terrain), (76, 4, terrain)
            ]:
                measurement = study.trial(item, terrain=(a, b), chapter=chapter)
                arrival = measurement["target"]
                start, end = measurement["black"]
                windows.append([item, bank[a], bank[b], arrival, start-arrival, end-arrival])
    # Four orientations of the plain/forest test, varying only the two
    # terrain bytes. At two tiles only one sky is loaded. At siege range
    # we observe distinct views before / after the blackout.
    for item in (18, 76):
        skies = {tuple(row["terrain"]): row["sky"] for row in ranges
                 if row["item"]==item and row["outcome"]=="A" and not row["left"] and not row["chapter"]}
        for a, b in ((3, 4), (4, 3)):
            if skies[(a, a)][0] == skies[(b, b)][0]:
                raise ValueError("Terrain control did not change the background")
            if skies[(a, b)][0] != skies[(a if item == 76 else b,)*2][0]:
                raise ValueError("Wrong opening terrain")
            if skies[(a, b)][1] != skies[(b, b)][1]:
                raise ValueError("Wrong final terrain")
    return dict(normal=normal, winter=winter, controller=route, trials=ranges,
                rounds=[study.two_rounds(left) for left in (False, True)],
                sidesteps=sidesteps, followups=followups, windows=windows)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sources", type=Path)
    ap.add_argument("core", type=Path)
    ap.add_argument("out", type=Path)
    args = ap.parse_args()
    with TemporaryDirectory() as temp:
        game = Replay(args.sources, args.core.resolve(), build_observer(Path(temp)))
        try:
            result = observe(TerrainStudy(game), args.sources)
        finally:
            game.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    windows = result.pop("windows")
    sidesteps = result.pop("sidesteps")
    followups = result.pop("followups")
    rounds = result.pop("rounds")
    packed = json.dumps(result, indent=2)[:-2]
    for key, rows in (("sidesteps", sidesteps), ("followups", followups), ("rounds", rounds), ("windows", windows)):
        packed += f',\n  "{key}": [\n    ' + ",\n    ".join(map(json.dumps, rows)) + "\n  ]"
    packed += "\n}\n"
    args.out.write_text(packed)
    print("One input route,", len(result["trials"]), "controlled comparisons,",
          len(sidesteps), "dodges,", len(followups), "follow-ups,", len(rounds), "two-round battles,",
          len(windows), "timing trials")


if __name__ == "__main__":
    main()
