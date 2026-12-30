"""Build an importable, read-only Godot project for the character samples."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory
import zipfile

import magic_bank
from build_motion import CLIP, OFFSET, POSE, ROOT, SINGLE, STEPS, Writer, unpack_bank

STAGE = "tools/battle/viewer"
SCRIPTS = ("battle_clock", "battle_actors", "battle_aura", "battle_impact", "battle_sounds", "battle_effects", "battle_figures",
           "battle_motion", "battle_weapons", "battle_signals", "battle_magic", "battle_spell_blade", "battle_terrain", "battle_hud", "battle_scene", "battle_windup", "field_art", "control_profile", "battle_scatter", "battle_level",
           "ink_ui", "opening_art")
BANK = ROOT/"hd_data/battle"


def checked(name):
    meta = json.loads((BANK/(name+".json")).read_text())
    packed = (BANK/(name+".bin")).read_bytes()
    if hashlib.sha256(packed).hexdigest() != meta["sha256"]:
        raise ValueError("Invalid battle data: "+name)
    return packed


def subset(folder):
    """Relocate the viewer's object tracks, preserving all compressed bytes.

    The workbook uses the same opponent with an axe (M36) or throwing axe
    (M37). Include both opening directions used by the input routes.
    """
    data, source = unpack_bank(checked("motion"), json.loads((BANK/"motion.json").read_text()))
    if tuple(source["steps"]) != STEPS:
        raise ValueError("Unexpected motion format")
    out = Writer()
    out.tones = source["tones"]
    moved = {0: 0}

    def relocate(key, original):
        if original in moved:
            return moved[original]
        clip = list(CLIP.unpack_from(data, original))
        # Aim and camera are numeric tracks, not drawable OBJ slots.
        for slot in range(6):
            track = clip[9+slot]
            if not track:
                continue
            count, = struct.unpack_from("<H", data, track)
            end = track + 2 + count*POSE.size
            clip[9+slot] = out.emit(data[track:end])
            if slot >= 4:
                out.checks["aim_ticks" if slot == 4 else "camera_ticks"] += clip[0]
                continue
            out.checks["object_ticks"] += clip[0]
            pack = int(key[2*(slot%2):2*(slot%2)+2], 16) & 127
            for _, pose in POSE.iter_unpack(data[track+2:end]):
                if pose & 255 != 255:
                    out.layouts[pack].add(pose & 255)
        out.checks["clips"] += 1
        out.checks["ticks"] += clip[0]
        moved[original] = out.emit(CLIP.pack(*clip))
        return moved[original]

    def move_table(db, target, key):
        row = db["cases"][key]
        form, = struct.unpack_from("<H", data, row)
        for tag, pos in db["tags"][form].items():
            if tag.startswith(("<", ">")):
                # The controlled cases supply their own camera history.
                continue
            original, = OFFSET.unpack_from(data, row+pos)
            target.tables[key][tag] = relocate(key, original)

    def move_single(db, target, key):
        start = db["singles"][key]
        entries = bytearray()
        for i, mark in enumerate("AMBD"):
            row = list(SINGLE.unpack_from(data, start+i*SINGLE.size))
            for j in (0, 1, 6, 7):
                row[j] = relocate(key, row[j])
            entries.extend(SINGLE.pack(*row))
            if key+mark in db["phases"]:
                a, b, flash, collapse = db["phases"][key+mark]
                target.phases[key+mark] = [relocate(key, a), relocate(key, b), flash, collapse]
        target.singles[key] = out.emit(bytes(entries))

    def move_exchange(db, target, key):
        sequence = db["exchanges"][key]
        target.exchanges[key] = [relocate(key, offset) for offset in sequence]
        normal, fallen, flash, collapse = db["endings"][str(sequence[-1])]
        target.endings[moved[sequence[-1]]] = [relocate(key, normal), relocate(key, fallen), flash, collapse]
        for offset in [*sequence[:-1], normal, fallen]:
            if str(offset) in db["recovery"]:
                threshold, cursor, *variants = db["recovery"][str(offset)]
                target.recovery[moved[offset]] = [threshold, cursor, *(relocate(key, v) for v in variants)]
        for turn, (threshold, cursor, *variants) in db.get("reactions_by_turn", {}).items():
            if turn.startswith(key+"."):
                base, offset = turn.rsplit(".",1)
                slot = f"{base}.{moved[int(offset)]}"
                target.reactions_by_turn[slot] = [threshold, cursor, *(relocate(key, v) for v in variants)]

    # The gallery, armory and class samples use the iron axe. The
    # throwing axe only occurs in a handful of two-tile exchanges.
    # Both native directions are needed by the controller examples.
    examples = json.loads((ROOT/"validation/battle/rom.json").read_text())["scenarios"]
    counters = {f"{r['motion']:02x}372" for r in examples if r["against"] == 45}
    counters.update(("37372", "04372", "80372"))
    out.left = Writer(out)
    for db, target in ((source, out), (source["left"], out.left)):
        for key in sorted(db["cases"]):
            if key[2:5] in ("361", "362", "363") or key[:5] in counters:
                move_table(db, target, key)
        for key in db["singles"]:
            if key[2:4] == "36":
                move_single(db, target, key)
        target.pan_right = [pair for pair in db.get("pan_right", {}) if pair in target.tables]
    # Keep complete exchanges in recording order. A single-shot
    # fallback can change the release and recovery times of later hits.
    for key in ("0e361_0_0_AaA", "00361_0_0_Am", "01361_0_0_AaA", "0e361_0_0_A",
                "13362_77_0_AA", "d9362_18_0_AAD", "a0362_18_0_AAA", "03372_0_0_Am",
                "04372_0_0_AmAA", "80372_15_0_Am", "8e362_17_0_AA", "02362_0_0_AA",
                "3c362_62_0_A", "04362_0_0_MA", "04372_0_0_MmAMaM"):
        move_exchange(source, out, key)
    for key in ("360e1_0_0_Maa", "360e1_0_0_Aaa", "36001_0_0_Maa", "36001_0_0_Ma"):
        move_exchange(source["left"], out.left, key)
    move_table(source["left"], out.left, "37042")
    move_single(source["left"], out.left, "37042")
    out.write(folder)


def prologue_art(archive, compact=None):
    """Retain only the recorded units, equipment, hall and selected effect strips."""
    regions = {}
    backing = {}
    for path, section, sheets, ids in (
        ("portraits/portraits.json", "characters", "avatarSheets", {"person_01", "person_02", "person_03",
         "person_05", "person_07", "person_08", "person_0e", "person_19", "person_32", "person_39", "person_3e", "person_4d", "generic_card_221"}),
        ("vfx/icons.json", "icons", "sheets",
         {f"item_icon_{i:03d}" for i in (0, 1, 15, 16, 17, 18, 19, 26, 29, 36, 41, 43, 50, 60, 64, 65)}
         | {f"blood_{i:02x}_crest" for i in range(13)}
         | {"sk_pavise_badge", "sk_pursuit_badge", "sk_adept_badge", "sk_accost_badge", "sk_critical_badge"}),
    ):
        source = Path("hd_data") / path
        data = json.loads((ROOT/source).read_text())
        rows = [record for record in data[section] if record["id"] in ids]
        if len(rows) != len(ids):
            raise ValueError(f"Missing HD preview region in {path}")
        if section == "characters":
            rows = [dict(id=row["id"], avatar=row["avatar"]) for row in rows]
            profiles = Path("content/fe4.portraits.json")
            for sheet, spec in json.loads((ROOT/profiles).read_text()).get("whiteBacking", {}).items():
                cells = {key: boxes for key, boxes in spec["cells"].items()
                         if key.endswith("/avatar") and key.split("/")[0] in ids}
                if cells:
                    backing[sheet] = dict(sha256=spec["sha256"], cells=cells)
            if backing:
                archive.writestr(str(profiles), json.dumps({"whiteBacking": backing}))
        files = []
        for row in rows:
            region = row.get("avatar", row)
            sheet = data[sheets][region["sheet"]]
            file = source.parent / sheet["file"]
            # Highlight masks bind to a particular SHA-256. Preserve
            # those source sheets byte for byte, including unused cells.
            if compact and sheet["file"] not in backing:
                regions.setdefault(file.as_posix(), []).append(region["rect"])
            elif sheet not in files:
                archive.write(ROOT/file, file)
            if sheet not in files:
                files.append(sheet)
            region["sheet"] = files.index(sheet)
        archive.writestr(str(source), json.dumps({sheets: files, section: rows}, ensure_ascii=False))

    if regions:
        manifest = compact/"regions.json"
        manifest.write_text(json.dumps(regions))
        subprocess.run(["godot", "--headless", "--path", ROOT, "--script",
                        "res://tools/battle/pack_sheets.gd", "--", manifest], check=True)
        for path in regions:
            archive.write(compact/Path(path).name, path)

    source = Path("hd_data/vfx/effects.json")
    data = json.loads((ROOT/source).read_text())
    strips = ("sk_critical_vfx", "sk_pursuit_vfx", "sk_adept_vfx", "sk_accost_vfx")
    data["effects"] = {key: data["effects"][key] for key in strips}
    for strip in data["effects"].values():
        path = source.parent / data["clipDirectory"] / strip["atlas"]
        archive.write(ROOT/path, path)
    archive.writestr(str(source), json.dumps(data, ensure_ascii=False))


def spell_planes(archive):
    # Mirror mode reflects the same recordings, including all per-pixel
    # light changes. Copy compressed pages rather than rebuilding pictures.
    source = checked("magic")
    meta = json.loads((BANK/"magic.json").read_text())
    profiles = magic_bank.unpack(meta, source)
    selected, relocate = {}, {}
    for item, packs in {15: [0x80], 16: [0xd9], 17: [0x8e, 0x80], 18: [0xd9, 0xa0],
                        19: [0x80], 62: [0x3c], 76: [0x3c], 77: [0x13]}.items():
        for entry in profiles[str(item)]:
            if (entry["left"] or entry["pack"] not in packs or
                    entry["miss"] != int(item == 17 and entry["pack"] == 0x80) or
                    entry["reach"] == 1 or (item == 15 and entry["target_pack"] != 0x37)):
                continue
            frames = entry["data"]
            for n in range(0, len(frames), 3):
                if frames[n] >= 0:
                    frames[n] = relocate.setdefault(frames[n], len(relocate))
            selected.setdefault(str(item), []).append(entry)
    if len(selected) != 8:
        raise ValueError("Incomplete magic selection")
    pages = []
    for old in relocate:
        start, length, raw = meta["pages"][old]
        pages.append((raw, source[start:start+length]))
    meta, data = magic_bank.pack(meta["source"], selected, pages)
    archive.writestr("hd_data/battle/magic.json", json.dumps(meta))
    archive.writestr("hd_data/battle/magic.bin", data)


def verify_replays(archive, folder):
    """Verify against the extracted archive, with no project data fallback."""
    copy = folder/"imported"
    with zipfile.ZipFile(archive) as packed:
        packed.extractall(copy)

    def measure(project):
        script = Path(__file__).resolve().with_name("verify_viewer.gd")
        result = subprocess.run(["godot","--headless","--path",project,"--quit-after","120","--script",script],
                                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        rows = [line for line in result.stdout.splitlines() if line.startswith("VIEWER_REPLAYS ")]
        if result.returncode or "ERROR:" in result.stdout or len(rows)!=1:
            raise RuntimeError(result.stdout)
        return rows[0]

    expected = measure(ROOT)
    if measure(copy)!=expected:
        raise ValueError("The compact viewer changed a recording or a spell frame")
    print(expected)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("output", type=Path, help="a new ZIP file")
    ap.add_argument("--compact", action="store_true", help="use Godot to omit unused avatar and icon cells")
    args = ap.parse_args()
    if args.output.suffix != ".zip" or args.output.exists():
        ap.error("Choose a new .zip file")
    # Keep display settings and fonts consistent with the main project,
    # with a separate project identity and a window that fits laptops.
    config = (ROOT/"project.godot").read_text()
    config = ('config_version=5\n\n[application]\nconfig/name="FE4-HD Battle Viewer"\n'
              'run/main_scene="res://tools/battle/preview.tscn"\n\n[display]\n'
              'window/size/window_width_override=1280\nwindow/size/window_height_override=720\n'
              + config.split("[display]\n", 1)[1])
    files = ["tools/battle/preview_sound.gd", "tools/battle/preview.tscn", STAGE+".gd", STAGE+".tscn", "tools/battle/gallery.gd", "tools/battle/armory.gd", "tools/battle/weapon_catalog.gd", "tools/battle/prologue.gd",
             "src/core/json_util.gd", "src/hd_maps/frame_strip.gd", "src/hd_maps/unit_library.gd",
             "hd_data/battle/clocks.json", "hd_data/battle/cuts.json", "src/campaign/castle_stage.gd",
             "src/campaign/field_stage.gd", "hd_data/masonry.webp", "validation/battle/routes.json",
             "validation/battle/rom.json", "validation/battle/duel.json", "hd_data/battle/figures.json", "hd_data/battle/signals.json", "hd_data/battle/weapons.json",
             "hd_data/opening/grove.webp", "hd_data/opening/uplands.webp"]
    mix_file = "content/campaign/sfx_mix.json"
    levels = json.loads((ROOT/mix_file).read_text())
    samples = [f"sfx/battle/sfx_bat_b{id >> 8:02X}_p2_{id & 255:02X}.ogg"
               for id in (0x3e90, 0x3e50, 0x3e24, 0x3e28, 0x3c26)]
    files += ["hd_data/audio/"+name for name in samples]
    files += ["src/campaign/"+key+".gd" for key in SCRIPTS]
    # control_profile.gd preloads this only on builds with gamepad artwork.
    gamepad = "src/campaign/xbox_icons.gd"
    if (ROOT/gamepad).is_file():
        files.append(gamepad)
    files += [str(file.relative_to(ROOT)) for file in sorted(BANK.glob("*.webp"))]
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        subset(folder)
        figures = checked("figures")
        with zipfile.ZipFile(args.output, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            archive.writestr("project.godot", config)
            archive.writestr(mix_file, json.dumps({k: levels[k] for k in samples}))
            prologue_art(archive, folder if args.compact else None)
            spell_planes(archive)
            archive.writestr("hd_data/battle/figures.bin", figures)
            for name in ("motion.bin", "motion.json"):
                archive.write(folder/name, "hd_data/battle/"+name)
            for path in files:
                archive.write(ROOT/path, path)
        if args.compact:
            verify_replays(args.output,folder)
    print("Viewer ZIP bytes", args.output.stat().st_size)


if __name__ == "__main__":
    main()
