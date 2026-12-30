"""Decode the displayed character layer independently of the frame archives.

The pinned core exposes its live object list, color memory and tile memory.
No video callback or framebuffer is needed. Only the digest is retained.
"""
import ctypes
from functools import lru_cache
import struct


@lru_cache(maxsize=32768)
def rgba(word):
    return bytes([(255*((word >> shift) & 31)+15)//31 for shift in (0, 5, 10)] + [255])


@lru_cache(maxsize=4096)
def pixels(tile, palette, flip_x, flip_y):
    # Interpret the four hardware bit planes directly. Transparent ink
    # leaves any object behind the current cell untouched.
    result = []
    for y in range(8):
        pair = y*2
        planes = (tile[pair], tile[pair+1], tile[16+pair], tile[17+pair])
        for x in range(8):
            ink = sum(((p >> (7-x)) & 1) << k for k, p in enumerate(planes))
            if ink:
                result.append((7-x if flip_x else x, 7-y if flip_y else y, rgba(palette[ink])))
    return result


def before_battle(core, bank, slots):
    """Read potential carry-over cells from the field before the combat setup."""
    if not core.lib.retro_unserialize(core.start, len(core.start)):
        raise RuntimeError("Cannot restore the pre-battle display")
    memory = core.lib.retro_get_memory_data(3)
    if not memory or core.lib.retro_get_memory_size(3) != 65536:
        raise ValueError("No sprite memory in reference core")
    return {at: ctypes.string_at(memory+0x8000+32*at, 32)
            for at in (256*bank+slot for slot in slots)}


def characters(core, solo=False, prior=None):
    """The 256 x 128 character area of a battle tick, in RGBA8 order."""
    ppu = ctypes.addressof(ctypes.c_uint8.in_dll(core.lib, "PPU"))
    objects = ctypes.string_at(ppu+0x85c, 544)
    colors = ctypes.string_at(ppu+0x146, 256)
    palettes = list(struct.iter_unpack("<16H", colors))
    memory = core.lib.retro_get_memory_data(3)
    if not memory or core.lib.retro_get_memory_size(3) != 65536:
        raise ValueError("No sprite memory in reference core")
    vram = ctypes.string_at(memory+0x8000, 0x4000)
    # A partial upload can reference field data that has never been
    # written by either character. Once a cell receives a combat tile,
    # retain it for every subsequent pose, as the hardware does.
    if prior:
        for index in tuple(prior):
            if vram[32*index:32*index+32] != prior[index]:
                del prior[index]
    output = bytearray(256*128*4)
    # The top bit of X and the size of each object are packed separately.
    # Lower numbered objects cover higher numbered objects.
    for i in reversed(range(128)):
        x, y, tile, attr = objects[4*i:4*i+4]
        flags = objects[512+i//4] >> (2*(i%4))
        size = 16 if flags & 2 else 8
        x -= 256 if flags & 1 else 0
        y -= 256 if y >= 240 else 0
        if not (-size < y < 128 and -size < x < 256):
            continue
        if (attr & 0x30) == 0x30:
            # Priority 3 is the separate effect plane, including Pavise.
            continue
        if solo and attr & 1:
            # The second bank holds the dummy partner of a dance or group cast.
            continue
        if tile >= 0xf0 and (attr & 6) == 6:
            # Layout zero alternates the two ground shadows on hardware.
            # Shadows and the HD stage are separate from the actor pixels.
            continue
        palette = palettes[(attr >> 1) & 7]
        flip_x, flip_y = bool(attr & 64), bool(attr & 128)
        for col in range(size//8):
            for row in range(size//8):
                index = tile+col+16*row+256*(attr & 1)
                if prior and index in prior:
                    continue
                offset = 32*index
                left = x+(size-8-col*8 if flip_x else col*8)
                top = y+(size-8-row*8 if flip_y else row*8)
                for dx, dy, ink in pixels(vram[offset:offset+32], palette, flip_x, flip_y):
                    if 0 <= left+dx < 256 and 0 <= top+dy < 128:
                        pos = 4*((top+dy)*256+left+dx)
                        output[pos:pos+4] = ink
    return output
