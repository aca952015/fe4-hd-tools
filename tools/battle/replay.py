"""Optional local measurement adapter. No audio/video buffers are read."""
import csv
import ctypes as C
from ctypes import (c_bool, c_char_p, c_int16, c_size_t, c_uint, c_uint8,
                    c_uint16, c_uint32, c_void_p, CFUNCTYPE)
import hashlib
import json
from pathlib import Path
import struct
import subprocess

from build_figures import ORIGINAL, ROOT, one

# The register layout is core-build-specific. Reject any other ABI.
CORE_SHA256 = "f8176c8eb3df1a3bf7a537413e16f13d812227af4bfc8107f7868e427330293a"
LABELS = {
    0x95e3fe: "go", 0x95ba05: "seq", 0x95be39: "shoot", 0x95be26: "spell",
    0x95bea4: "aim", 0x95be17: "hit", 0x95af55: "impact", 0x95ab53: "dodge",
    0x95ac41: "crit", 0x95acae: "crit2", 0x95abbb: "normal", 0x95acf6: "msword",
    0x95c51f: "obj", 0x96a4b2: "effect", 0x96f697: "skill",
}
BUTTONS = {"Start": "S", "方向左": "l", "方向上": "u", "方向右": "r", "方向下": "d"}


def build_observer(temp):
    """Generate small typed wrappers in a temporary build directory."""
    out = temp/"observe.dylib"
    with (temp/"observed_ops.inc").open("w") as stream:
        opnames = []
        for table in range(6):
            row = []
            for code in range(256):
                name = f"op_{table}_{code}"
                row.append(name)
                print(f"static void {name}(void) {{ record(); original[{table}][{code}](); }}",
                      file=stream)
            opnames.append("{" + ",".join(row) + "}")
        print("static Operation wrappers[6][256] = {" + ",".join(opnames) + "};", file=stream)
    subprocess.run(["cc", "-O1", "-dynamiclib", "-I", str(temp),
                    str(Path(__file__).with_name("observe.c")), "-o", str(out)], check=True)
    return out


class Event(C.Structure):
    _fields_ = [("address", c_uint32), ("a", c_uint16), ("x", c_uint16),
                ("y", c_uint16), ("bank", c_uint16),
                ("screen_x", c_int16), ("screen_y", c_int16),
                ("attributes", c_uint16), ("layout", c_uint8), ("damage", c_uint8),
                ("script", c_uint16), ("command", c_uint16)]


class Game(C.Structure):
    _fields_ = [("path", c_char_p), ("data", c_void_p),
                ("size", c_size_t), ("meta", c_char_p)]


@CFUNCTYPE(c_bool, c_uint, c_void_p)
def environment(code, data):
    if code == 15:
        pair = C.cast(data, C.POINTER(c_char_p))
        if pair[0] == b"snes9x_randomize_memory":
            pair[1] = b"disabled"
            return True
    if code == 17:
        C.cast(data, C.POINTER(c_bool))[0] = False
        return True
    return code in (10, 11, 13, 16, 18, 35, 36, 37)


class Replay:
    def __init__(self, source, core, observer, cold=False, *, options=environment, game=ROOT):
        self.rom = one(source, "*.sfc").read_bytes()
        if hashlib.sha256(self.rom).hexdigest() != ORIGINAL:
            raise ValueError("Unexpected cartridge")
        if hashlib.sha256(core.read_bytes()).hexdigest() != CORE_SHA256:
            raise ValueError("The battle observer requires the reference core build")
        self.items = json.loads((game/"content/fe4.prologue.json").read_text(encoding="utf-8"))["items"]
        # The original combat log uses $FFFF for an empty weapon slot.
        self.items["65535"] = {"weapon_type": 65535, "min_range": 0, "max_range": 0}
        self.lib = lib = C.CDLL(str(core))
        self.keys = 0
        self.callbacks = {
            "environment": options,
            "video_refresh": CFUNCTYPE(None, c_void_p, c_uint, c_uint, c_size_t)(lambda *_: None),
            "audio_sample": CFUNCTYPE(None, c_int16, c_int16)(lambda *_: None),
            "audio_sample_batch": CFUNCTYPE(c_size_t, c_void_p, c_size_t)(lambda _, n: n),
            "input_poll": CFUNCTYPE(None)(lambda: None),
            "input_state": CFUNCTYPE(c_int16, c_uint, c_uint, c_uint, c_uint)(self.key),
        }
        for key, callback in self.callbacks.items():
            getattr(lib, "retro_set_"+key)(callback)
        lib.retro_init()
        lib.retro_get_memory_data.restype = c_void_p
        lib.retro_get_memory_size.restype = c_size_t
        lib.retro_load_game.restype = c_bool
        lib.retro_serialize_size.restype = c_size_t
        lib.retro_serialize.argtypes = lib.retro_unserialize.argtypes = [c_void_p, c_size_t]
        lib.retro_serialize.restype = lib.retro_unserialize.restype = c_bool
        self.buffer = C.create_string_buffer(self.rom)
        self.load()
        if not cold:
            # Recreate the prologue from inputs. No save files are read or written.
            with one(source, "06*.csv").open(encoding="utf-8-sig") as f:
                buttons = list(csv.reader(f))[1:]
            self.play(buttons, "A", 6400)
            sram = C.string_at(lib.retro_get_memory_data(0), lib.retro_get_memory_size(0))
            lib.retro_unload_game()
            self.load()
            C.memmove(lib.retro_get_memory_data(0), sram, len(sram))
            self.play(buttons, "B", 2839)
            self.run(3, "A")
            self.run(16)
            self.start = C.create_string_buffer(lib.retro_serialize_size())
            if not lib.retro_serialize(self.start, len(self.start)):
                raise RuntimeError("Cannot freeze the pre-battle state")
        self.ram = lib.retro_get_memory_data(2)
        self.watch = watch = C.CDLL(str(observer))
        registers = (c_uint8 * 19).in_dll(lib, "Registers")
        self.ops = (c_void_p*6)(*[C.addressof((c_void_p*256).in_dll(lib, "S9xOpcodes"+mode))
                                  for mode in ["M0X0", "M0X1", "M1X0", "M1X1", "E1", "Slow"]])
        watch.attach.restype = C.POINTER(Event)
        self.events = watch.attach(registers, c_void_p(self.ram), self.ops)
        for address in LABELS:
            watch.monitor(address, self.rom[address & 0x3fffff])

    def close(self):
        self.watch.detach()
        self.lib.retro_unload_game()
        self.lib.retro_deinit()

    def load(self):
        # Number of controller steps since the cartridge was (re)loaded.
        # A core can issue two video callbacks during one boot step.
        self.input_tick = 0
        game = Game(b"fe4.sfc", C.cast(self.buffer, c_void_p), len(self.rom), None)
        if not self.lib.retro_load_game(C.byref(game)):
            raise RuntimeError("Cannot load the reference cartridge")
        self.lib.retro_set_controller_port_device(0, 1)

    def key(self, port, device, index, key):
        if port or device != 1:
            return 0
        return self.keys if key == 256 else (self.keys >> key) & 1

    def run(self, count=1, key=None):
        self.keys = 1 << "BYTSudlrAXLR".index(key) if key else 0
        for _ in range(count):
            self.input_tick += 1
            self.lib.retro_run()

    def play(self, buttons, leg, limit):
        t = 1
        for state, start, name, length, *_ in buttons:
            if state != leg or int(start) > limit:
                continue
            self.run(int(start)-t)
            self.run(int(length), BUTTONS.get(name, name))
            t = int(start)+int(length)
        self.run(limit+1-t)

    def third_turn(self, advance=None):
        """Replay the field input route used in the original spell study.

        The preceding battles affect the frame cost of some visual effects.
        Start cold, pass two turns, then play Noish and Finn before Sigurd.
        Only the final input sequence is retained, never a distributed save.
        """
        advance = advance or self.run
        frame = 1
        for start in (360, 510, 680, 1060, 1260, 2750, 2950, 3150, 3350, 3550):
            advance(start-frame)
            advance(4, "A" if start==680 else "S")
            frame = start+4
        for _ in range(246):
            if self.word(0xd8f)==1 and self.word(0xd6a)==0:
                break
            advance()
        else:
            raise RuntimeError("Expected the prologue before the next Start press")
        advance(1440)

        def taps(buttons):
            for key, pause in buttons:
                advance(3, key)
                advance(pause)

        def skip(count, interval):
            for i in range(0, count, interval):
                duration = min(count-i, interval)
                advance(min(3,duration), "S")
                advance(max(0,duration-3))

        taps([("d",17), ("A",17), ("u",17), ("A",17)])
        advance(380)
        skip(23*84,84)
        skip(4400,68)
        taps([("B",80), ("B",80), ("r",17), ("A",17), ("u",17), ("A",120)])
        skip(4800,77)
        advance(70)
        taps([("B",70), ("d",17), ("A",40), ("B",50), ("d",17), ("A",40), ("B",42)])
        taps([("u",16)]*3 + [("l",16), ("A",27), ("A",40), ("A",34), ("A",32), ("A",26)])
        advance(1120)
        taps([("A",36), ("A",35), ("d",17), ("d",17), ("r",17), ("A",22)] +
             [("l",17)]*4 + [("u",17), ("A",94), ("A",36), ("A",34), ("A",1490)])
        taps([("A",35), ("A",35)] + [("r",17)]*4 +
             [("A",28), ("A",37), ("A",37), ("A",31), ("A",16)])
        if [self.word(k) for k in (0xd8f,0x4ebd,0x4f1d,0x4f85)] != [3,1,69,0x1010]:
            raise RuntimeError("Third-turn battle input diverged")
        self.watch.consume()
        self.start = C.create_string_buffer(self.lib.retro_serialize_size())
        if not self.lib.retro_serialize(self.start, len(self.start)):
            raise RuntimeError("Cannot freeze the third-turn battle")

    def word(self, pos, size=2):
        return int.from_bytes(C.string_at(self.ram+pos, size), "little")

    def camera(self):
        # Horizontal origin of the visible 256-pixel field, before the
        # hit reaction adds a local displacement to the defender.
        return self.word(0x1e198)

    def body_palette(self, side, page=0):
        # This offset is specific to the pinned core. Measure one OBJ
        # palette of the actor, excluding transparent index 0.
        ppu = C.addressof(c_uint8.in_dll(self.lib, "PPU"))
        return struct.unpack("<15H", C.string_at(ppu+0x148+side*0x80+page*32, 30))

    def put(self, pos, value, size=2):
        C.memmove(self.ram+pos, value.to_bytes(size, "little"), size)

    def prepare(self, first, second, distance, attacks, dance, target_hp=None, first_hp=None, *,
                terrain=None, left_initiator=False, chapter=None):
        if not self.lib.retro_unserialize(self.start, len(self.start)):
            raise RuntimeError("Cannot restore the prologue")
        self.put(0x4eab, distance)
        if terrain is not None:
            # The encounter summary is right then left. The initiative flag
            # is independent of the actual order of attack (e.g. Vantage).
            self.put(0x4eaa, int(left_initiator), 1)
            self.put(0x4ec3, terrain[0])
            self.put(0x4f23, terrain[1])
        if chapter is not None:
            self.put(0xd6a, chapter)
        for bias, role in ((0, first), (0x60, second)):
            for offset, number in zip((0x4ebd, 0x4ebf, 0x4ec1, 0x4edd), role):
                self.put(offset+bias, number)
            item = self.items[str(role[3])]
            for i, attr in enumerate(("weapon_type", "min_range", "max_range")):
                self.put(0x4edf+bias+i*2, item.get(attr, 0))
        self.put(0x4f81, len(attacks)+1, 1)
        for i, word in enumerate(attacks+[0xffff]):
            self.put(0x4f85+i*2, word)
        if dance:
            self.put(0x4ed7, 8)
        if target_hp is not None:
            self.put(0x4f25, target_hp)
            # A prior drain cannot clamp a high-HP trial to the
            # prologue unit's regular maximum. Keep staff trials wounded.
            if target_hp>=99:
                self.put(0x4f27, target_hp)
        if first_hp is not None:
            self.put(0x4ec5, first_hp)
            if first_hp>=99:
                self.put(0x4ec7, first_hp)
        self.run(119)
        self.watch.consume()

    def frame(self, base, layout):
        off = base & 0x3fffff
        table = off + int.from_bytes(self.rom[off+2:off+4], "little") + 2*layout
        return base + int.from_bytes(self.rom[table:table+2], "little")

    def sample(self, details=False, key=None):
        self.run(1, key)
        count = self.watch.consume()
        if count < 0:
            raise OverflowError("Unexpectedly many object events")
        row = [None]*4
        markers = []
        for i in range(count):
            event = self.events[i]
            kind = LABELS[event.address]
            x, value = event.x, event.a
            if kind != "obj":
                if kind == "seq":
                    slot, value = value & 255, value >> 8 & 63
                elif kind == "effect":
                    slot = x
                else:
                    slot = x//67 - (2 if kind == "impact" else 0)
                attack = kind in ("normal", "crit", "crit2", "msword")
                number = value if attack else value & 255
                if details and kind == "impact":
                    number = event.damage
                elif details and kind == "skill":
                    number = event.command
                elif details and kind in ("shoot", "spell"):
                    offset = (self.word(0xb19+x,3) & 0x3f0000) | event.script
                    number = int.from_bytes(self.rom[offset:offset+2], "little")
                markers.append((kind, slot, number))
                continue
            if x not in (0, 67, 134, 201):
                continue
            layout = event.layout
            pointer = (event.bank << 16) | event.y
            if pointer-1 != self.frame(self.word(0xb19+x, 3), layout):
                continue
            if -256 <= event.screen_x <= 512 and -256 <= event.screen_y <= 512:
                row[x//67] = [layout, event.screen_x, event.screen_y, event.attributes >> 15]
        return row, markers


class LeftOpening:
    """Drive the opposite hardware side while keeping actor-relative slot IDs.

    An opening from the left has its own clock. Both the fixed-point movement and
    the frame on which an actor stops can change with the direction. Invert
    the logged coordinates once so the playback interface stays identical.
    """
    def __init__(self, replay):
        self.replay = replay

    def prepare(self, first, second, distance, attacks, dance, target_hp=None, first_hp=None):
        if dance:
            raise ValueError("Non-combat actions use their own dispatcher")
        left = [command ^ 1 if command & 255 != 0xfe else command for command in attacks]
        self.replay.prepare(second, first, distance, left, False, first_hp, target_hp)

    def camera(self):
        return 256 - self.replay.camera()

    def word(self, pos, size=2):
        if pos == 0xaf9:
            return 256 - self.replay.word(pos+67, size)
        return self.replay.word({0xb19:0xb5c, 0xb5c:0xb19}[pos], size)

    def sample(self):
        row, events = self.replay.sample()
        result = [None]*4
        for slot, pose in enumerate(row):
            if pose:
                layout, x, y, facing = pose
                result[slot^1] = [layout, 256-x, y, facing^1]
        return result, [(kind, slot if kind=="effect" else slot^1, number) for kind, slot, number in events]

    def close(self):
        self.replay.close()
