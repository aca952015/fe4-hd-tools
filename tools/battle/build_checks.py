"""Independent acceptance data from the earlier workbooks and PNGs."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import struct
import zipfile

from openpyxl import load_workbook
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]

# Actor / job / item in decimal, followed by the branch word as read from
# the exchange log. Uppercase is the first side, lowercase the responding side.
CASES = [
    (1, 6, 1, "A"), (1, 6, 1, "D"), (1, 6, 1, "AmA"), (1, 6, 28, "AaA"),
    (6, 7, 29, "A"), (3, 0, 0, "AA"), (5, 1, 28, "AaA"), (1, 6, 31, "Aa"),
    (1, 6, 31, "Aa"), (1, 6, 21, "A"), (1, 6, 18, "AaA"), (1, 6, 18, "AA"),
    (1, 6, 15, "AA"), (1, 6, 17, "AA"), (1, 6, 19, "AA"), (1, 6, 16, "A"),
    (1, 6, 0, "A"), (1, 6, 2, "A"), (1, 6, 4, "A"), (1, 6, 1, "M"),
    (1, 6, 1, "B"), (444, 8, 53, "A"), (440, 8, 44, "A"), (440, 8, 44, "A"),
    (93, 26, 4, "A"), (93, 26, 50, "A"), (43, 58, 77, "A"), (58, 58, 77, "A"),
    (43, 60, 88, "S"), (19, 22, 1, "A"), (19, 23, 1, "A"), (19, 22, 1, "A"),
    (19, 22, 1, "A"), (19, 22, 1, "AAAAA"), (1, 6, 1, "A"), (22, 50, 13, "S"),
    (10, 52, 62, "A"), (10, 52, 63, "A"), (10, 52, 67, "A"), (10, 52, 68, "A"),
    (10, 52, 72, "A"), (10, 52, 73, "A"), (470, 17, 16, "A"), (470, 17, 16, "A"),
]


def subject(case):
    # The generic sage control uses actor 58, who has no personal sage
    # sprite. Her class sprite keeps the original three hair colors.
    actor, job, item, _ = CASES[case-1]
    return actor, job, int(actor in (19, 20, 22, 43, 58, 470)), item


def mounted(sources):
    """Read the TS30 dispatch coverage separately from actual permissions."""
    book = load_workbook(next(sources.glob("FE4-TS30-Pairing-Checks*.xlsx")),
                         read_only=True, data_only=True)
    roles = []
    for row in list(book["动作分派"].values)[4:]:
        actor, job = row[9].split("_")
        if row[3]+row[4] != 35 or (row[3] > 0) != (row[6] == "M13"):
            raise ValueError("Unexpected TS dispatch "+row[9])
        roles.append([int(actor[1:], 16), int(job[1:], 16), row[3], row[4]])
    steps = [[int(row[2][1:], 16), row[3], int(row[1][1:], 16)]
             for row in list(book["施法时序"].values)[4:]]
    book.close()
    assert len(roles) == 11 and len(steps) == 13
    return dict(roles=roles, steps=steps)


def sample_gear():
    """Choose a representative item for each archived weapon pose.

    Prefer the actor's own named equipment when it has that animation.
    This is for the gallery only and grants no campaign proficiency.
    """
    items = json.loads((ROOT/"content/fe4.prologue.json").read_text())["items"]
    groups = json.loads((ROOT/"hd_data/battle/figures.json").read_text())["groups"]
    by_name = {v["name"]: int(k) for k, v in items.items() if int(k)<85}
    defaults = {0:1, 1:28, 2:40, 3:49, 5:31, 6:45, 7:62, 8:88, 10:13}

    def choose(data, group):
        siege = data["mode"]["pack"] == "5C"
        item = 58 if siege else defaults[group]
        for name in data["figure"]["gear"]:
            candidate = by_name.get(name)
            if candidate is None or groups[candidate]!=group or (58<=candidate<=61)!=siege:
                continue
            item = candidate
            break
        return item, "舞蹈" if group==10 else items[str(item)]["name"]

    return choose


def pixels(sources):
    """Hash RGBA as seen in the images, without using the sprite compiler."""
    layouts, checks = [], []
    gear = sample_gear()
    names = [f"FE4-0{i}-*.zip" for i in range(1, 7)] + ["FE4-TS30-Mounted-Magic*.zip"]
    for pattern in names:
        extended = "TS30" in pattern
        digest = hashlib.sha256()
        entries = []
        with zipfile.ZipFile(next(sources.glob(pattern))) as z:
            for path in sorted(z.namelist()):
                if not path.endswith("/index.json"):
                    continue
                data = json.loads(z.read(path))
                folder = path.rsplit("/", 1)[0]
                if extended:
                    role = data["role"].lower().split("_")
                    if len(role) == 2:
                        key = f"person_{int(role[0][1:], 16):02x}_job_{role[1][1:]}"
                    else:
                        key = "class_" + "_".join([role[0][1:]] + role[1:])
                    group = 7
                    frames = data["entries"]
                    layer = "布局"
                else:
                    key = data["figure"]["key"]
                    group = int(data["mode"]["group"], 16)
                    frames = data["ids"]
                    layer = "frames"
                ids = sorted(frames, key=lambda f: int(f, 16))
                numbers = [int(f, 16) for f in ids]
                if numbers not in layouts:
                    layouts.append(numbers)
                entry = [key, group, layouts.index(numbers)]
                if extended:
                    entry.extend([data["name"], data["job"]])
                else:
                    entry.extend([data["figure"]["name"], data["figure"]["jobName"], *gear(data, group)])
                entries.append(entry)
                for frame in ids:
                    with Image.open(io.BytesIO(z.read(f"{folder}/{layer}/F{frame}.png"))) as im:
                        if im.size != (128, 128) or im.info.get("transparency") != 0:
                            raise ValueError(f"Unexpected source format in {folder}/F{frame}")
                        # A transparent pixel occupies four zero bytes in Godot.
                        im.putpalette([0, 0, 0] + im.getpalette()[3:])
                        digest.update(im.convert("RGBA").tobytes())
        checks.append(dict(ts=extended, entries=entries, sha256=digest.hexdigest()))
    return dict(layouts=layouts, archives=checks)


def submissions(sources, records):
    """Validate the workbook's original equipment positions, including
    projectile-only layouts absent from the character-only PNG archives."""
    rom = next(sources.glob("*.sfc")).read_bytes()
    expected = []
    digest = hashlib.sha256()
    for case, _, tick, slot, layout, address, n, order, tiles, positions in records:
        base = int(address[1:], 16) & 0x3fffff
        count = struct.unpack_from("<H", rom, base+1)[0]
        if n != count:
            raise ValueError(f"Unexpected part count at {address}")
        pieces = []
        for i in range(count):
            word, y, attr = struct.unpack_from("<HbH", rom, base+3+5*i)
            x = (word+256)%512-256
            if 64 <= (attr&511) < 96:
                pieces.append((i+1, attr&511, x, y, 16 if word&0x8000 else 8, attr>>14))
        if ((", ".join(str(p[0]) for p in pieces) or "—") != order or
                (" ".join(f"{p[1]:02X}" for p in pieces) or "—") != tiles or
                ("  ".join(f"({p[2]}, {p[3]})" for p in pieces) or "—") != positions):
            raise ValueError(f"Weapon order mismatch at {address}")
        # Hash just the visible weapon subtiles in back-to-front order.
        for _, tile, x, y, size, flip in reversed(pieces):
            for dy in range(0, size, 8):
                for dx in range(0, size, 8):
                    px = x + (size-8-dx if flip&1 else dx)
                    py = y + (size-8-dy if flip&2 else dy)
                    digest.update(bytes([64+px, 108+py, tile-64+dx//8+2*dy, flip]))
        expected.append([case, tick, slot, int(layout, 16)])
    assert len(expected)==305
    return dict(rows=expected, sha256=digest.hexdigest())


def records(sources):
    book = load_workbook(next(sources.glob("FE4-Battle-ROM-Evidence*.xlsx")),
                         read_only=True, data_only=True)
    loadouts = []
    for row in list(book["装配核验"].values)[4:]:
        key = row[17]
        weapon = int(row[19], 16)
        loadouts.append([key, -1 if weapon == 0xffff else weapon, row[5], int(row[8], 16)])
    scenarios = []
    events = list(book["时序事件"].values)[4:]
    for row in list(book["实测案例"].values)[4:]:
        number = row[0]
        person, job, sex, item = subject(number)
        path = CASES[number-1][3]
        observed = []
        hits = []
        for line in events:
            if line[0] != number:
                continue
            time, speaker, kind, value = line[3:7]
            side = int(speaker == "第二方")
            if kind == "请求动作":
                observed.append(["request", time, side, int(value, 16)])
            elif kind == "命中表现":
                observed.append(["hit", time, side])
                hits.append(int(value, 10))
            elif kind in ("调用法术", "放出投射物"):
                observed.append(["release", time, side])
            elif kind == "启动闪避":
                observed.append(["dodge", time, side])
        impacts = iter(hits)
        damage = [0 if c in "MmS" else next(impacts, None) for c in path]
        if next(impacts, None) is not None or (None in damage and number != 15):
            raise ValueError(f"Unexpected damage sequence in case {number}")
        scenarios.append(dict(case=number, actor=person, job=job, item=item,
                              sex="F" if sex else "M", damage=damage,
                              title=row[1], name=row[3], profession=row[4], weapon=row[5],
                              distance=row[6], motion=int(row[8], 16), path=path,
                              against=45 if number == 9 else 40, events=observed))
    pieces = submissions(sources, list(book["部件次序"].values)[4:])
    book.close()
    assert len(loadouts) == 409 and len(scenarios) == 44
    return dict(loadouts=loadouts, scenarios=scenarios, mounted=mounted(sources),
                pixels=pixels(sources), pieces=pieces)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "validation/battle/rom.json")
    opts = parser.parse_args()
    opts.out.parent.mkdir(parents=True, exist_ok=True)
    result = records(opts.sources)
    opts.out.write_text(json.dumps(result, separators=(",", ":")) + "\n")
    print("Wrote", len(result["loadouts"]), "loadouts and", len(result["scenarios"]), "scenarios")
