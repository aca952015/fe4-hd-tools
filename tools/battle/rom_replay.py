"""Capture controller-only FE4 battles from the Snes9x video callback."""
from contextlib import ExitStack
import ctypes as C
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import qa_runtime

WIDTH, HEIGHT = 256, 224
FRAME_SIZE = WIDTH * HEIGHT * 2
FPS = 60.0988  # Match the battle viewer's time base. Each core frame appears once.
REFRESH = C.CFUNCTYPE(None, C.c_void_p, C.c_uint, C.c_uint, C.c_size_t)


def add_parser(commands):
    parser = commands.add_parser("replay", help="record verified prologue battles directly from Snes9x")
    parser.add_argument("--source", type=Path, required=True, help="directory with one *.sfc and 06*.csv")
    parser.add_argument("--core", type=Path, required=True, help="reference Snes9x libretro dylib")
    parser.add_argument("--scene", type=int, nargs="+", choices=range(1, 11), required=True,
                        help="one or more controller encounters, numbered as in the viewer")
    parser.add_argument("--out", type=Path, required=True, help="new directory outside the game checkout")
    pictures = parser.add_mutually_exclusive_group()
    pictures.add_argument("--frame", nargs="+", type=int, help="also save these zero-based ticks as native PNGs")
    pictures.add_argument("--frames", action="store_true", help="also save every native screen as PNG")
    parser.add_argument("--no-video", action="store_true", help="skip MP4 encoding, no FFmpeg needed")
    parser.add_argument("--ffmpeg", default="ffmpeg", help="FFmpeg with libx264")
    parser.add_argument("--compare-hd", action="store_true", help="compare displayed poses and HP with the game")
    parser.add_argument("--godot", default="godot", help="Godot 4.8 for --compare-hd only")


class Screen:
    """Copy the core-owned buffer before it expires, never raise through ctypes."""
    def __init__(self, core):
        self.core = core
        self.step = None
        self.data = None
        self.error = None
        self.callback = REFRESH(self.refresh)

    def refresh(self, pixels, width, height, pitch):
        self.data = None
        self.error = None
        try:
            if self.step == self.core.input_tick:
                raise ValueError(f"Multiple video callbacks at step {self.step}")
            self.step = self.core.input_tick
            row = WIDTH * 2
            if (not pixels or pixels == C.c_void_p(-1).value or (width, height) != (WIDTH, HEIGHT)
                    or not row <= pitch <= 8192):
                raise ValueError(f"Unexpected Snes9x frame {width}x{height}, pitch {pitch}")
            raw = C.string_at(pixels, (height - 1) * pitch + row)
            self.data = raw if pitch == row else b"".join(
                raw[y:y+row] for y in range(0, len(raw), pitch))
        except Exception as exc:
            self.error = exc

    def read(self):
        if self.error:
            raise self.error
        if self.step != self.core.input_tick or self.data is None or len(self.data) != FRAME_SIZE:
            raise ValueError(f"Missing video callback at step {self.core.input_tick}")
        return self.data


def verify(scene, measured, reference):
    # Localised dialogue is added by the fixture writer, not read from the cart.
    expected = {k: v for k, v in reference.items() if k != "quote"}
    if measured != expected:
        keys = sorted(k for k in expected.keys() | measured.keys() if measured.get(k) != expected.get(k))
        raise ValueError(f"Scene {scene:02d} differs from routes.json: {', '.join(keys)}")


def compare(report, timeline):
    """Compare the displayed actors, excluding the separately timed defeat tail."""
    frames = report["frames"]
    fall = report["encounter"]["fall"]
    if not timeline or len(timeline) > len(frames) or (
            len(timeline) < len(frames) and not 0 <= fall < len(timeline)):
        raise ValueError(f"Unexpected HD duration for scene {report['scene']:02d}: {len(timeline)}")
    differences = []
    for index, (tick, actors, hp) in enumerate(timeline):
        frame = frames[index]
        if tick != index or frame["tick"] != index:
            raise ValueError(f"Nonconsecutive frames at tick {index}")
        if actors != frame["displayed"][:2] or hp != list(frame["hp"]):
            differences.append(dict(tick=tick, hd_actors=actors, hd_hp=hp))
    return dict(compared=len(timeline), rom_only=len(frames)-len(timeline), differences=differences)


def compare_game(args, scratch, results):
    script = Path(__file__).resolve().with_name("rom_timeline.gd")
    output = scratch/"timeline.json"
    qa_runtime.check(args.godot, args.game, script, f"ROM_TIMELINE {len(results)}",
                     [output, *sorted(results)])
    timelines = json.loads(output.read_text(encoding="utf-8"))
    for number, report in results.items():
        summary = compare(report, timelines[str(number)])
        report["hd_comparison"] = summary
        print(f"HD scene {number:02d}: {summary['compared']} shared frames, "
              f"{summary['rom_only']} ROM-only, {len(summary['differences'])} different")


def capture(args, scratch, reference, wanted):
    # The original scripts are also used directly in a prepared project.
    # Import them only for this command, never for check/prepare or --help.
    paths = sys.path.copy()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        from replay import Replay, build_observer, CORE_SHA256, ORIGINAL
        from verify_routes import observe
    finally:
        sys.path[:] = paths

    adapter = build_observer(scratch)
    result = {}
    for cold, offset, size in [(False, 1, 4), (True, 5, 6)]:
        selected = wanted.intersection(range(offset, offset + size))
        if not selected:
            continue
        core = Replay(args.source, args.core.resolve(), adapter, cold=cold, game=args.game)
        with ExitStack() as stack:
            stack.callback(core.close)
            screen = Screen(core)
            core.lib.retro_set_video_refresh(screen.callback)
            streams = {n: stack.enter_context((scratch/f"{n}.rgb").open("wb")) for n in selected}
            traces = {n: [] for n in selected}

            def save(index, tick, shown, submitted, events, hp):
                number = offset + index
                if number not in selected:
                    return
                pixels = screen.read()
                streams[number].write(pixels)
                traces[number].append(dict(tick=tick, route_frame=core.input_tick,
                                           displayed=shown, submitted=submitted, hp=hp, events=events))

            scenes = observe(core, args.source, cold, on_frame=save)
            for number in sorted(selected):
                measured = scenes[number - offset]
                verify(number, measured, reference[number - 1])
                ticks = measured["ticks"]
                if len(traces[number]) != ticks or streams[number].tell() != FRAME_SIZE * ticks:
                    raise ValueError(f"Missing screens in scene {number:02d}")
                result[number] = dict(format=1, scene=number, route="cold" if cold else "B",
                                      rom_sha256=ORIGINAL, core_sha256=CORE_SHA256,
                                      width=WIDTH, height=HEIGHT, fps=FPS, encounter=measured,
                                      frames=traces[number])
                print(f"Verified ROM scene {number:02d}: {ticks} frames", flush=True)
    return result


def export(raw, dest, report, encoder, frames):
    dest.mkdir()
    if encoder:
        subprocess.run([encoder, "-nostdin", "-v", "error", "-xerror", "-f", "rawvideo",
                        "-pixel_format", "rgb565le", "-video_size", f"{WIDTH}x{HEIGHT}",
                        "-framerate", str(FPS), "-i", str(raw), "-an", "-vf",
                        "scale=iw*4:ih*4:flags=neighbor,setsar=1", "-c:v", "libx264",
                        "-crf", "15", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                        str(dest/"rom.mp4")], check=True)
    if frames:
        from PIL import Image
        with raw.open("rb") as stream:
            for tick in frames:
                stream.seek(tick * FRAME_SIZE)
                image = Image.frombytes("RGB", (WIDTH, HEIGHT), stream.read(FRAME_SIZE), "raw", "BGR;16")
                image.save(dest/f"{tick:04d}.png")
    digest = hashlib.sha256()
    with raw.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    report["rgb565le_sha256"] = digest.hexdigest()
    (dest/"replay.json").write_text(json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n",
                                    encoding="utf-8")


def run(args):
    game = args.game.resolve()
    out = args.out.resolve()
    if args.out.is_symlink() or out.exists() or out == game or game in out.parents:
        raise ValueError("Choose a new output directory outside the game checkout.")
    reference = json.loads((game/"validation/battle/routes.json").read_text(encoding="utf-8"))
    if len(reference) != 10:
        raise ValueError("Expected ten controller encounters in validation/battle/routes.json")
    wanted = set(args.scene)
    for number in wanted:
        ticks = reference[number - 1]["ticks"]
        if any(t < 0 or t >= ticks for t in args.frame or []):
            raise ValueError(f"Scene {number:02d} accepts frame 0 to {ticks-1}")
    encoder = None
    if not args.no_video:
        encoder = shutil.which(args.ffmpeg)
        if not encoder:
            raise ValueError("FFmpeg not found. Set --ffmpeg or use --no-video.")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        scratch = Path(temp)
        results = capture(args, scratch, reference, wanted)
        if args.compare_hd:
            compare_game(args, scratch, results)
        stage = scratch/"export"
        stage.mkdir()
        for number in sorted(wanted):
            report = results[number]
            frames = range(len(report["frames"])) if args.frames else sorted(set(args.frame or []))
            export(scratch/f"{number}.rgb", stage/f"scene-{number:02d}", report, encoder, frames)
        stage.rename(out)
    print("Results:", out)
    if args.compare_hd and any(r["hd_comparison"]["differences"] for r in results.values()):
        raise RuntimeError("HD differences found. See hd_comparison in the saved replay.json files.")
