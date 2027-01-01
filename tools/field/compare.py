"""Compare simultaneous movers on one clock per dialogue-delimited leg."""
import csv
import math
from pathlib import Path

# The last dialogue before each pause bounds its live field clock, not wall time.
# Keep the leader first. Followers and the guard never get their own alignment.
EVENTS = {
    "318168": (("T3181A4", "T3181B8", "T318199"),
               (("gate", "319067"), ("road", "31901C"), ("bridge", "319616"), ("south", "3190A5"))),
    "318344": (("D010", "D014"), (("turn2", "31978A"),)),
    "3182E2": (("D006", "D005", "D017"), (("turn3", "3190DC"),)),
}
DIRECTION = ("-", "W", "E", "N", "S")
COLUMNS = ("event", "leg", "actor", "tick", "sfc_frame", "hd_tick", "sfc_x", "sfc_y",
           "hd_x", "hd_y", "distance", "state", "flip_h", "animation_frame",
           "sfc_cam_x", "sfc_cam_y", "hd_cam_x", "hd_cam_y", "pivot_x", "pivot_z", "pitch")


def expand(keys):
    """Inverse of probe_field.compress. These are ROM integers, never HD floats."""
    result = {}
    t, x, y = keys[0]
    result[t] = (x, y)
    for end, u, v in keys[1:]:
        count = end - t
        if count <= 0 or (u - x) % count or (v - y) % count:
            raise ValueError(f"Invalid lossless segment {t}..{end}")
        for i in range(1, count + 1):
            result[t + i] = (x + i * (u - x) // count, y + i * (v - y) // count)
        t, x, y = end, u, v
    return result


def _changes(series, initial):
    previous = initial
    changes = []
    for t, xy in series.items():
        if tuple(xy) != tuple(previous):
            changes.append(t)
        previous = xy
    return changes


def _live(scene, actors):
    frames = {int(t): row for t, row in sorted(scene["frames"].items(), key=lambda r: int(r[0]))}
    if not frames or list(frames) != list(range(len(frames))):
        raise ValueError("HD capture must have one contiguous timeline beginning at zero")
    paths, changes = {}, {}
    for uid in actors:
        paths[uid] = {t: f["actors"][uid]["xy"] for t, f in frames.items() if uid in f["actors"]}
        ticks = list(paths[uid])
        if not ticks or ticks[-1] - ticks[0] + 1 != len(ticks):
            raise ValueError(f"Absent or interrupted HD track: {uid}")
        first = scene["tracks"][uid]["points"][0]
        changes[uid] = _changes(paths[uid], first[1:3])
    return frames, paths, changes


def _turns(reference, live):
    uid = "T3181B8"
    original = [[t, DIRECTION[face]] for t, face in reference["turns"]]
    planned = []
    # A stop has two keys with the same position. Read the actual idle pose
    # half way through the hold. A horizontal flip alone cannot prove north.
    keys = live["tracks"][uid]["points"]
    for a, b in zip(keys, keys[1:]):
        if a[3] and a[1:3] == b[1:3] and a[0] < b[0]:
            t = int((a[0] + b[0]) / 2)
            actor = live["frames"][str(t)]["actors"][uid]
            planned.append({"tick": int(a[0]), "direction": DIRECTION[int(a[3])],
                            "sample": t, "state": actor["state"], "flip_h": actor["flip"]})
    return {"sfc_executed": original, "hd_holds": planned}


def _bounds(changes, first, last, origin):
    steps = [t - origin for t in changes if first <= t <= last]
    return [steps[0], steps[-1]] if steps else None


def compare(reference, live, csv_path=None):
    if reference["format"] != 1 or live["format"] != 1:
        raise ValueError("Unsupported field trace format")
    rows, legs = [], []
    for pc, (actors, labels) in EVENTS.items():
        rom, hd = reference["scenes"][pc], live["scenes"][pc]
        if len(rom["windows"]) != len(labels):
            raise ValueError(f"Wrong number of releases for {pc}")
        frames, paths, changes = _live(hd, actors)
        source = {uid: expand(rom["tracks"][uid]) for uid in actors}
        moves = {uid: _changes(path, next(iter(path.values()))) for uid, path in source.items()}
        camera = expand(rom["camera"])
        previous = -1
        for (name, line), (start, end) in zip(labels, rom["windows"]):
            limit = hd["lines"][line]
            lead = [t for t in changes[actors[0]] if previous < t < limit]
            if not lead or limit > len(frames):
                raise ValueError(f"{name}: no lead-in or truncated dialogue boundary")
            # Only the first movement of the leader anchors a leg. Do not
            # stretch the video to hide a late arrival or a missing pause.
            anchor = lead[0] - 1
            if anchor < 0 or anchor + end - start >= limit:
                raise ValueError(f"{name}: HD window too short for {end - start + 1} SFC frames")
            leg = {"event": pc, "name": name, "sfc": [start, end], "hd": [anchor, anchor + end - start],
                   "actors": {}, "camera_max": 0.0}
            for uid in actors:
                original = _bounds(moves[uid], start, end, start)
                actual = _bounds(changes[uid], previous + 1, limit - 1, anchor)
                if (original is None) != (actual is None):
                    raise ValueError(f"{name}: changed participation of {uid}")
                stats = {"sfc_motion": original, "hd_motion": actual, "paired": 0,
                         "different": 0, "first_diff": None, "max_distance": 0.0, "peak": None}
                for i in range(end - start + 1):
                    r, h = start + i, anchor + i
                    snap = frames[h]
                    leg["camera_max"] = max(leg["camera_max"], math.dist(camera[r], snap["camera"]))
                    a, b = source[uid].get(r), paths[uid].get(h)
                    actor = snap["actors"].get(uid, {})
                    error = None
                    if a is not None and b is not None:
                        stats["paired"] += 1
                        error = math.dist(a, b)
                        if not math.isfinite(error):
                            raise ValueError(f"{name}: invalid coordinate for {uid}")
                        if error > 1e-5:
                            stats["different"] += 1
                            if stats["first_diff"] is None:
                                stats["first_diff"] = i
                            if error > stats["max_distance"]:
                                stats.update(max_distance=error, peak=i)
                    elif original and original[0] <= i <= original[1]:
                        raise ValueError(f"{name}: missing sample of {uid} during movement at {i}")
                    rows.append([pc, name, uid, i, r, h, *(a or (None, None)), *(b or (None, None)),
                                 error, actor.get("state"), actor.get("flip"), actor.get("frame"),
                                 *camera[r], *snap["camera"], *snap["pivot"], snap["pitch"]])
                if not stats["paired"]:
                    raise ValueError(f"{name}: no paired samples for {uid}")
                leg["actors"][uid] = stats
            previous = limit
            legs.append(leg)
    turns = _turns(reference["scenes"]["318168"], live["scenes"]["318168"])
    if csv_path:
        with Path(csv_path).open("w", encoding="utf-8", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(COLUMNS)
            writer.writerows(rows)
    return {"legs": legs, "turns": turns}


def summarize(report):
    print("leg       actor     SFC motion   HD motion   diff/paired   max (1/16 tile)")
    for leg in report["legs"]:
        for uid, stats in leg["actors"].items():
            def span(key):
                times = stats[key]
                return f"{times[0]}..{times[1]}" if times else "hold"
            count = f'{stats["different"]}/{stats["paired"]}'
            print(f'{leg["name"]:9} {uid:9} {span("sfc_motion"):12} {span("hd_motion"):11} '
                  f'{count:13} {stats["max_distance"]:.4f}')
    turns = report["turns"]
    print("SFC turns:", " ".join(f"{d}@{t}" for t, d in turns["sfc_executed"]))
    print("HD holds:", " ".join(f'{p["direction"]}@{p["tick"]}(flip={int(p["flip_h"])})'
                               for p in turns["hd_holds"]))
    print("Camera, pose and orientation require separate visual review.")


# Measured on 0e9d875. A closer result may pass, but departing later, losing
# a participant, a new error on the bridge, etc. must not be hidden by a mean.
# Maximum (position error in sixteenths, early arrival in ticks, changed samples).
LIMITS = {
    ("gate", "T3181A4"): (1, 1, 110),
    ("gate", "T3181B8"): (3, 4, 86),
    ("turn2", "D010"): (0.819, 0, 32),
    ("turn3", "D006"): (0.589, 0, 64),
    ("turn3", "D005"): (0.706, 0, 16),
}


def failures(report, strict=False):
    problems = []
    for leg in report["legs"]:
        for uid, stats in leg["actors"].items():
            bounds = (0, 0, 0)
            if not strict:
                bounds = LIMITS.get((leg["name"], uid), bounds)
            distance, early, different = bounds
            rom, hd = stats["sfc_motion"], stats["hd_motion"]
            if rom and (hd[0] != rom[0] or not 0 <= rom[1] - hd[1] <= early):
                problems.append(f'{leg["name"]} {uid} timing')
            if stats["max_distance"] > distance + 1e-5 or stats["different"] > different:
                problems.append(f'{leg["name"]} {uid} position')
    turns = report["turns"]
    if [d for _, d in turns["sfc_executed"]] != [p["direction"] for p in turns["hd_holds"]]:
        problems.append("gate T3181B8 direction commands")
    return problems
