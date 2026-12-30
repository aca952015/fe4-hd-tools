"""Record the three prologue events using the game's existing controller replay."""
import ctypes as c
import hashlib
import sys


def _record_scene(api, data, pc, frames):
    commands = {key: data["commands"][key] for key in data["scenes"][f"{pc:06X}"]}
    moves = api.movers(frames, pc, commands)
    paths = {}
    for key, points in moves.items():
        cmd = commands[key]
        uid = "T" + key if cmd["op"] == "M27" else f'D{cmd["args"][0]:03d}'
        paths[uid] = api.compress(points)
    # A gate releases all routes at once. Do not shift actors individually.
    changes = sorted(t for points in moves.values()
                     for (_, x, y), (t, u, v) in zip(points, points[1:]) if (x, y) != (u, v))
    gates = [changes[0] - 1]
    for key, cmd in commands.items():
        if cmd["op"] == "M2B":
            offset = int(key, 16) + api.size(cmd) - pc
            times = [f.n for f in frames if f.offset == offset]
            if not times:
                raise ValueError(f"Missing release {key}")
            gates.append(times[0])
    windows = []
    for start, stop in zip(gates, gates[1:] + [frames[-1].n + 1]):
        end = max(t for t in changes if start < t < stop)
        windows.append([start, end])
    camera = api.compress([(f.n, f.x, f.y) for f in frames if gates[0] <= f.n <= windows[-1][1]])
    return {"windows": windows, "tracks": paths, "camera": camera}


def record(game, rom, core, video=None, spans=()):
    # Import only for a fresh recording. Headless checks work without libretro.
    sys.path.insert(0, str(game / "tools/campaign"))
    import probe_field as api

    data = api.chapter(0)
    image = api.source(rom)  # validates the source, including copier-header handling
    route = int(data["commands"]["3181B8"]["route"], 16)
    first_leg = image.index(b"\x81", route) - route
    machine = api.Machine(core)
    wanted = {n for start, end in spans for n in range(start, end + 1)}
    turns = []
    failures = []
    previous = 0

    @c.CFUNCTYPE(None, c.c_void_p, c.c_uint, c.c_uint, c.c_size_t)
    def refresh(pixels, width, height, stride):
        nonlocal number, previous
        number += 1
        if failures:
            return
        try:
            # Four slots, structure of arrays. 0x17e4 holds the low route
            # address and 0x17f4 the cursor *after* the current instruction.
            if machine.address(0x1738) == 0x318168:
                for slot in range(0, 8, 2):
                    if machine.word(0x17e4 + slot) != (route & 0xffff):
                        continue
                    pos = machine.word(0x17f4 + slot)
                    if previous < pos <= first_leg:
                        op = image[route + pos - 1]
                        if 0x85 <= op <= 0x88:
                            turns.append([number, op - 0x84])
                        previous = pos
            if video and number in wanted:
                if (not pixels or pixels == c.c_void_p(-1).value or (width, height) != (256, 224)
                        or stride < width * 2):
                    raise ValueError(f"Unexpected Snes9x frame {number}: {width}x{height}")
                raw = c.string_at(pixels, height * stride)
                block = b"".join(raw[row:row + width * 2] for row in range(0, len(raw), stride))
                (video / f"{number:05d}.rgb").write_bytes(block)
                wanted.remove(number)
        except Exception as exc:
            # ctypes otherwise prints and discards exceptions raised in callbacks.
            failures.append(exc)

    try:
        machine.load(image, 0x318000)
        number = machine.n
        machine.core.retro_set_video_refresh(refresh)
        events = machine.prologue_turns()
    finally:
        if hasattr(machine, "ram"):
            machine.core.retro_unload_game()
        machine.close()
    if failures:
        raise failures[0]
    if wanted:
        raise ValueError(f"Missing SFC frames starting at {min(wanted)}")
    scenes = {f"{pc:06X}": _record_scene(api, data, pc, frames) for pc, frames in events.items()}
    scenes["318168"]["turns"] = turns
    return {"format": 1, "rom": hashlib.sha256(image).hexdigest(),
            "core": machine.sha256, "scenes": scenes}
