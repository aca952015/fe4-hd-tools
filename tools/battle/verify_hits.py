"""Measure normal, critical, lethal and zero-damage hits on both sides.

The attack words in the prologue are controlled inputs. In particular, Z
bypasses damage calculation. It tests the renderer, not the damage minimum.
Save dispatch clocks and a digest of the four object slots, never frames.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory

from build_figures import ORIGINAL, ROOT
from build_motion import signals
from capture import capture, catalog, possible, flags
from replay import LeftOpening, Replay, build_observer
from verify_terrain import ATTACK


class Trial:
    def __init__(self, game, left):
        self.game = game
        self.core = LeftOpening(game) if left else game
        # The prologue assigns the defender the second OBJ palette
        # block even for mirrored openings.
        self.victim = 1
        self.word = self.core.word
        self.camera = self.core.camera
        self.prepare = self.core.prepare
        self.palette = []
        self.commands = []

    def sample(self):
        row, events = self.core.sample()
        if self.palette or any(k in ATTACK for k, _, _ in events):
            self.palette.append(self.game.body_palette(self.victim))
            self.commands.append(self.game.word(0x4e2, 1))
        return row, events

    def run(self, roles, addresses, pack, distance, item, mode):
        self.palette.clear()
        self.commands.clear()
        mark = 'A' if mode == 'Z' else mode
        amount = 0 if mode == 'Z' else 3
        kind = 'fallen' if mode == 'D' else 'settled'
        clip, = capture(self, roles, addresses, pack, 0x36, distance, mark, kind, (item, 0), amount)
        events = signals(clip)
        hit = events['impact']
        if sum(e[1] == 'impact' for e in clip['events']) != 1:
            raise ValueError('Expected a single contact')
        blink = [t-hit for t in range(hit+1, min(len(self.palette), hit+26))
                 if self.palette[t] != self.palette[hit]]
        if blink != (list(range(1, 25)) if amount else []):
            raise ValueError(f'Unexpected hit palette {pack:02x} {distance} {mode}: {blink}')
        end = events.get('fall', events['settle']+1)
        digest = hashlib.sha256()
        for row in clip['frames'][:end]:
            for obj in row[:4]:
                digest.update(struct.pack('<4h', *(obj or [-1, 0, 0, 0])))
        # This queue can retain one word for two VBlanks. A held word
        # must not fire a second sound. The upper byte carries panning.
        commands = self.commands[hit:hit+6]
        if (0x50 in commands) != (mark in 'BD') or (0x95 in commands) != (amount == 0):
            raise ValueError(f'Unexpected sound queue {pack:02x} {distance} {mode}: {commands}')
        return [events['request'], events.get('spell', events.get('shoot', -1)), hit,
                len(blink), end, digest.hexdigest(), commands]


def cases(roles):
    for pack, (_, role) in roles.items():
        for distance in (1, 2, 3):
            if possible(roles, pack, distance):
                yield pack, distance, role[3]
    # Cover the other four sword effects on different bodies as well.
    for pack, item in ((0xd9, 16), (0x8e, 17), (0xa0, 18), (0x80, 19)):
        yield pack, 2, item


def flashes(game, roles):
    # There is no weapon strike in the resurrection. Observe the same
    # effect-43 program before the staff request as for a sacred weapon.
    for item in (20, 21, 22, 35, 36, 44, 54, 65, 70, 75, 80, 84, 98):
        group = game.items[str(item)]['weapon_type']
        pack = (0x0e, 0x0f, 0x36, 4, 5)[group] if group < 5 else 0x3c
        n = 2 if group == 3 else 1
        a = (*roles[pack][1][:3], item)
        b = roles[0x36][1]
        for left in range(1 if item == 98 else 2):
            log = [0x102] if item == 98 else [flags(pack, n) + left + 0x300]
            game.prepare(*((b, a) if left else (a, b)), n, log, False, 0 if item == 98 else 8)
            flashes, sounds = [], []
            for t in range(200):
                _, events = game.sample()
                if ('effect', 75, 0x43) in events:
                    flashes.append(t)
                if game.word(0x4e2, 1) == 0x90:
                    sounds.append(t)
                if (item == 98 and ('go', 0, 5) in events) or any(k in ATTACK for k, _, _ in events):
                    break
            if flashes != [t-41] or not sounds or sounds[0] != flashes[0]:
                raise ValueError(f'Unexpected sacred weapon sound {item} {left} {t} {flashes} {sounds}')
            yield [item, left, flashes[0], sounds[0], t]


def measure(game, source):
    roles, addresses = catalog(source)
    report = dict(source=ORIGINAL, modes='ABDZ', target=roles[0x36][1], trials=[])
    report['flashes'] = list(flashes(game, roles))
    for left in (0, 1):
        trial = Trial(game, left)
        for pack, distance, item in cases(roles):
            data = [trial.run(roles, addresses, pack, distance, item, mode) for mode in report['modes']]
            if data[0][:3] != data[3][:3]:
                raise ValueError('A zero hit changed the approach')
            actor = (*roles[pack][1][:3], item)
            report['trials'].append([pack, distance, left, actor, data])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('core', type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        game = Replay(args.source, args.core.resolve(), build_observer(Path(temp)))
        try:
            report = measure(game, args.source)
        finally:
            game.close()
    (ROOT/'validation/battle/hits.json').write_text(json.dumps(report, separators=(',', ':'))+'\n')
    print(len(report['trials'])*len(report['modes']), 'trials', sum(
        data[4] for trial in report['trials'] for data in trial[-1]), 'object updates')


if __name__ == '__main__':
    main()
