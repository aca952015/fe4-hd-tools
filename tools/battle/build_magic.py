"""Pack indexed spell planes, per-picture lighting and measured release times.

The optional capture step requires the reference core. The shipped bank
contains only non-terrain pixels, a frame clock and the two reference feet.
Identical frames share bytes even between different swords and tomes.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct

import numpy as np
import zstandard as zstd

from build_figures import ROOT, ORIGINAL
import magic_bank
from capture_magic import field_trials, key, trials

WIDTH, HEIGHT = 256, 111  # Last line of TerrainStudy.field is the lower matte.
PAGE = 9 * 1024 * 1024


def encode(value):
    return json.dumps(value, separators=(",", ":")).encode()


def colors(pairs):
    # Saturated SNES addition, subtraction and opaque pixels have distinct
    # responses on black and white. Recover straight RGBA with no landscape
    # baked into an edge. The core repeats bit 5 of its green channel.
    black = ((pairs[:, None] >> [11, 6, 0]) & 31).astype(np.int32)
    white = ((pairs[:, None] >> [27, 22, 16]) & 31).astype(np.int32)
    alpha = np.clip(31 - (white-black).min(axis=1), 0, 31)[:, None]
    rgb = np.minimum(255, (black*255 + alpha//2)//np.maximum(alpha, 1))
    return np.hstack((rgb, (alpha*255+15)//31)).astype("u1")


def indexed(black, white):
    pair = (white.astype("<u4") << 16) | black
    unique, first, indices = np.unique(pair, return_index=True, return_inverse=True)
    if len(unique) > 256:
        raise ValueError("Unexpected full-color image in the indexed planes")
    order = np.argsort(first)
    lookup = np.empty(len(order), dtype="u1")
    lookup[order] = np.arange(len(order))
    palette = colors(unique[order])
    return struct.pack("<H", len(order)) + palette.tobytes() + lookup[indices].tobytes()


def lighting(palette):
    # Exclude the palette's transparent slot. Apply the measured fade to
    # the HD painting independently of the unit and the spell texture.
    rgb = (palette[:, np.arange(48) % 16 != 0, None] >> [0, 5, 10]) & 31
    mean = rgb.mean(axis=(1, 2))
    delta = mean - mean[0]
    return np.rint(delta * 255 / np.where(delta > 0, 31 - mean[0], mean[0])).astype(int)


def trajectory(positions, layers, release, hit, left):
    # Read the advancing edge in world coordinates. Both the camera and
    # the projectile can move in the same tick. Wind also holds for two
    # ticks in mid-flight. Reuse the un-dodged path for missed attacks.
    images = layers[hit-release-31:hit-release, 0, :HEIGHT]
    if left:
        images = images[:, :, ::-1]
    target = positions[hit-30:hit+1, 1].astype(int)
    edge = images.any(axis=1).argmax(axis=1) - target
    travel = edge[0]-edge
    if travel[-1] <= 0 or np.any(np.diff(travel) < 0):
        raise ValueError("Invalid projectile motion")
    return np.column_stack((target-target[0], travel)).tolist()


class Bank:
    def __init__(self):
        self.pages = []
        self.raw = bytearray()
        self.seen = {}
        self.tracks = {}
        self.report = {}
        self.compressor = zstd.ZstdCompressor(level=17)

    def flush(self):
        if self.raw:
            packed = self.compressor.compress(self.raw)
            if zstd.ZstdDecompressor().decompress(packed) != self.raw:
                raise ValueError("Page did not round trip")
            self.pages.append((len(self.raw), packed))
            self.raw.clear()

    def frame(self, pair, left):
        black, white = pair[:, :HEIGHT]
        if not black.any() and (np.all(white == 65535) or not white.any()):
            return -1, 0
        if left:
            black, white = black[:, ::-1], white[:, ::-1]
        digest = hashlib.sha256(black.tobytes()+white.tobytes()).digest()
        if digest not in self.seen:
            data = indexed(black, white)
            if len(self.raw)+len(data) > PAGE:
                self.flush()
            self.seen[digest] = (len(self.pages), len(self.raw))
            self.raw.extend(data)
        return self.seen[digest]

    def add(self, case, directory, single_plane=False):
        item, pack, other, distance, left, path = case
        suffix = "-25-4" if single_plane else ""
        name = key(*case)+suffix
        with np.load(directory / (name+".npz")) as f:
            positions = f["positions"]
            release, marker = map(int, f["markers"])
            layers = f["layers"]
            shade = lighting(f["palette"])
            digest = str(f["digest"])
        reference = layers
        counter = path.startswith("R")
        missed = path[-1] == "M"
        hit = marker
        if missed:
            # Evade is an earlier command. Aim at the ground vacated by
            # the defender, not its position when the spell crosses it.
            base = key(*case[:-1], path[:-1]+"A")+suffix
            with np.load(directory / (base+".npz")) as f:
                positions = f["positions"]
                hit = int(f["markers"][1])
                if not counter and item in (15, 18, 62, 72):
                    reference = f["layers"]
        if left:
            positions = np.where(positions == -1000, -1000, 256 - positions)
        source = int(positions[release, 0])
        target = int(positions[hit, 1])
        placement = {"counter": 1} if counter else {}
        if single_plane:
            placement["single_plane"] = True
        if not counter and item in (15, 18, 62, 72):
            placement["travel"] = trajectory(positions, reference, release, hit, left)
        if item in (16, 78):
            target = int(positions[:hit+1, 1].max())
            source = int(positions[hit, 0])
            # On long layouts, the drain effect returns from the defender
            # to the caster before impact. Keep the original transfer ticks.
            pan = np.flatnonzero(np.diff(positions[:hit+1, 1]) < -1)
            if len(pan):
                placement["returning"] = [int(pan[0]-hit), int(pan[-1]+1-hit)]
        indices, visible = [], []
        first = release + 1
        for t, layer in enumerate(layers, first):
            # A siege camera fades the entire field through black. Its
            # uniform intermediate values are already in BattleTerrain.
            if distance > 2 and not layer[0].any() and np.all(layer[1, :HEIGHT] == layer[1, 0, 0]):
                page, offset = -1, 0
            else:
                page, offset = self.frame(layer, left)
            if page >= 0:
                visible.append(t)
            indices.append((page, offset, int(shade[t])))
        while indices[-1] == (-1, 0, 0):
            indices.pop()
        while indices[0] == (-1, 0, 0):
            indices.pop(0)
            first += 1
        if not visible or first < release or hit <= release:
            raise ValueError("No visible spell for "+name)
        track = dict(key=name, pack=pack, target_pack=other, reach=min(3,distance),
                     left=left, miss=int(missed), follow=0 if counter else len(path)-1,
                     flight=marker-release, hit=hit-marker, begin=first-marker,
                     source=source, target=target, data=[v for row in indices for v in row], **placement)
        self.tracks.setdefault(str(item), []).append(track)
        self.report[name] = dict(ticks=len(layers)+release+1, release=release, marker=marker,
                                 visible=[visible[0], visible[-1], len(visible)],
                                 pictures=len({row[:2] for row in indices if row[0] >= 0}), sha256=digest)
        # Keep each new casting profile independently relocatable in the viewer.
        self.flush()
        print(name, self.report[name]["visible"], len(self.seen), flush=True)

    def write(self, out, report):
        self.flush()
        manifest, data = magic_bank.pack(ORIGINAL, self.tracks, self.pages)
        out.mkdir(parents=True, exist_ok=True)
        (out/"magic.json").write_bytes(encode(manifest)+b"\n")
        (out/"magic.bin").write_bytes(data)
        report.write_text(json.dumps(dict(source=ORIGINAL, trials=self.report), indent=1)+"\n")
        print("Spell tracks", len(self.report), "pictures", len(self.seen), "packed bytes", len(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT/"hd_data/battle")
    parser.add_argument("--report", type=Path, default=ROOT/"validation/battle/magic.json")
    args = parser.parse_args()
    bank = Bank()
    for case in trials():
        bank.add(case, args.directory)
    for case in field_trials():
        bank.add(case, args.directory, single_plane=True)
    bank.write(args.out, args.report)


if __name__ == "__main__":
    main()
