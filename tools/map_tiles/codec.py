"""Decoder for the map-related streams read by the $80:AA02 routine.

The map data in the supported image use the low halves of HiROM banks.
A compressed-source reference replays *commands*, unlike an LZ reference
which copies already expanded bytes (including overlapping copies).
"""


def expand(rom: bytes, start: int, expected: int) -> tuple[bytes, int]:
    """Return (expanded bytes, compressed length including the terminator)."""
    if start < 0 or start >= len(rom) or expected <= 0:
        raise ValueError("invalid stream address or expected length")
    # After each 32 KiB window, the SNES reader advances to the same
    # half of the next bank. For example, C8:7fff is followed by C9:0000.
    base = start & ~0x7FFF
    cursor = start & 0x7FFF
    origin = cursor
    output = bytearray()
    resume = remaining = 0

    def take() -> int:
        nonlocal cursor, remaining
        at = base + (cursor >> 15) * 0x10000 + (cursor & 0x7FFF)
        if at >= len(rom):
            raise ValueError(f"truncated stream at {start:#x}")
        cursor += 1
        if remaining:
            remaining -= 1
            if not remaining:
                cursor = resume
        return rom[at]

    while True:
        cmd = take()
        n = cmd & 15
        if cmd < 0x40:
            output.extend(take() for _ in range(cmd + 1))
        elif cmd < 0x50:
            # Pack two variable nibbles per byte, and repeat a common
            # nibble. The compact form embeds an extra leading pixel.
            mode = take()
            high = mode >= 0x10
            fixed = mode & 15
            if mode & 0x80:
                high = bool(mode & 0x10)
                fixed = 15 if mode & 0x40 else 0
                first = mode & 15
                output.append(first << 4 | fixed if high else fixed << 4 | first)
            for i in range(n + 2):
                if i % 2 == 0:
                    pair = take()
                v = pair & 15 if i % 2 else pair >> 4
                output.append(v << 4 | fixed if high else fixed << 4 | v)
        elif cmd < 0x60:
            for _ in range(n + 1):
                output.extend([take()] * 2)
        elif cmd < 0x80:
            fixed = take()
            for _ in range(n + 2):
                v = take()
                output.extend((fixed, v) if cmd < 0x70 else (v, fixed))
        elif cmd < 0xE0:
            if cmd < 0xC0:
                length = ((cmd >> 2) & 15) + 2
                distance = ((cmd & 3) << 8) | take()
            else:
                b = take()
                length = ((cmd & 31) << 1) + (b >> 7) + 2
                distance = ((b & 127) << 8) | take()
            if not 1 <= distance <= len(output):
                raise ValueError(f"bad output reference at {start:#x}")
            for _ in range(length):
                output.append(output[-distance])
        elif cmd < 0xF8:
            length = ((n << 8) | take()) + 3 if cmd < 0xF0 else (cmd & 7) + 3
            output.extend([take()] * length)
        elif cmd < 0xFE:
            if remaining:
                raise ValueError(f"nested source reference at {start:#x}")
            if cmd < 0xFC:
                ref = ((cmd & 3) << 16) | (take() << 8) | take()
                count, distance = (ref >> 13) + 3, (ref & 0x1FFF) + 3
            else:
                ref = ((cmd & 1) << 8) | take()
                count, distance = (ref >> 6) + 3, (ref & 63) + 2
            if cursor - distance < origin:
                raise ValueError(f"bad source reference at {start:#x}")
            resume, remaining = cursor, count
            cursor -= distance
        else:
            if remaining or len(output) != expected:
                raise ValueError(f"stream {start:#x}: got {len(output)}, expected {expected}")
            return bytes(output), cursor - origin
        if len(output) > expected:
            raise ValueError(f"stream {start:#x} exceeds {expected} bytes")
