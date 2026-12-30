"""Optional silent field review. Frame data stays in the local working folder."""
import subprocess

from .compare import expand

LABELS = {
    "gate": ("艾婷被掳   /   出城", "Edain  /  Castle gate"),
    "road": ("艾婷被掳   /   赶往桥头", "Edain  /  To the bridge"),
    "bridge": ("艾婷被掳   /   过桥", "Edain  /  Crossing"),
    "south": ("艾婷被掳   /   南行", "Edain  /  Heading south"),
    "turn2": ("第 2 回合   /   援军登场", "Turn 2  /  Reinforcements"),
    "turn3": ("第 3 回合   /   援军登场", "Turn 3  /  Reinforcements"),
    "replay": ("局部回看   /   艾婷第一次回望", "Close-up  /  First turn"),
}


def _plate(path, label, start, tick, leg):
    # Pillow is only needed for this generated title card. FFmpeg builds
    # lacking drawtext or libass can use the same layout.
    from PIL import Image, ImageDraw, ImageFont
    font = None
    for name in ("STHeiti Medium.ttc", "msyh.ttc", "NotoSansCJK-Regular.ttc",
                 "DejaVuSans.ttf", "Arial.ttf"):
        try:
            font = ImageFont.truetype(name, 32)
            break
        except OSError:
            continue
    if font is None:
        raise ValueError("Video labels need a system CJK font, DejaVu Sans or Arial.")
    en = int(name in ("DejaVuSans.ttf", "Arial.ttf"))
    image = Image.new("RGB", (1440, 720), "#101C27")
    pen = ImageDraw.Draw(image)
    small = font.font_variant(size=23)
    pen.text((40, 24), LABELS[label][en], "#FFF6E4", font=font)
    speed = "0.5x" if label == "replay" else "1x"
    pen.text((1400, 28), "FE4    /    60 fps    /    " + speed, "#B0C2CD", font=small, anchor="rt")
    pen.line((40, 77, 1400, 77), fill="#516170", width=1)
    first = ("起始帧", "first frame")[en]
    pen.text((40, 92), f"SFC    /    {first}  {start}", "#F3CB80", font=small)
    pen.text((600, 92), f"HD    /    {first}  {tick}", "#8BE0E1", font=small)
    if label == "replay":
        detail = ("留意艾婷在城门前停步时的朝向。", "Compare the idle pose in front of the gate.")[en]
        footer = ("左侧为原版，右侧为 HD。此处为放大慢放。", "SFC on the left, HD on the right. Slow motion.")[en]
    else:
        active = [s for s in leg["actors"].values() if s["sfc_motion"]]
        def timing(key):
            return "  /  ".join(str(s[key][0] - 1) for s in active)
        detail = ("起步间隔（帧）", "Start offsets (frames)")[en]
        detail += f'     SFC   {timing("sfc_motion")}        HD   {timing("hd_motion")}'
        order = {"turn2": ("阿塞尔、雷克斯", "Azelle, Lex"),
                 "turn3": ("乔安、菲恩、艾斯琳", "Quan, Finn, Ethlyn"),
                 "bridge": ("冈多尔夫、艾婷、桥头士兵", "Gandolf, Edain, guard"),
                 "south": ("冈多尔夫、艾婷、桥头士兵", "Gandolf, Edain, guard")}
        names = order.get(label, ("冈多尔夫、艾婷", "Gandolf, Edain"))[en]
        footer = names + ("    /    按领队起步对齐，省略对白等待。",
                          "    /    Aligned by the leader, excluding dialogue waits.")[en]
    pen.text((40, 605), detail, "#F3F4F0", font=font)
    pen.text((40, 661), footer, "#B0C2CD", font=small)
    image.save(path)


def _crop(x, y, w, h, width, height):
    left = max(0, min(width - w, round(x - w / 2)))
    top = max(0, min(height - h, round(y - h * 0.68)))
    return f"crop={w}:{h}:{left}:{top},"


def write_movie(root, report, ffmpeg, reference, live):
    clips = root / "clips"
    clips.mkdir()
    playlist = []

    def segment(label, leg, start, tick, count, left="", right=""):
        rate = 30 if label == "replay" else 60
        for i in range(count):
            for image in (root / "sfc" / f"{start+i:05d}.rgb",
                          root / "hd" / leg["event"] / f"{tick+i:04d}.jpg"):
                if not image.is_file():
                    raise ValueError(f"Missing video sample {image.name}")
        _plate(clips / "plate.png", label, start, tick, leg)
        graph = ("[0:v]format=yuv420p[mat];"
                 f"[1:v]{left}scale=512:448:flags=neighbor,setsar=1,format=yuv420p[l];"
                 f"[2:v]scale=1280:720,{right}scale=800:450:flags=lanczos,setsar=1,format=yuv420p[r];"
                 "[mat][l]overlay=40:136[base];[base][r]overlay=600:136[out]")
        subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-loop", "1", "-framerate", "60",
                        "-i", "plate.png", "-f", "image2", "-framerate", str(rate),
                        "-pixel_format", "rgb565le", "-video_size", "256x224", "-vcodec", "rawvideo",
                        "-start_number", str(start), "-i", "../sfc/%05d.rgb", "-framerate", str(rate),
                        "-start_number", str(tick), "-i", "../hd/" + leg["event"] + "/%04d.jpg",
                        "-filter_complex", graph, "-map", "[out]", "-an", "-r", "60",
                        "-frames:v", str(count * 60 // rate), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-threads", "6", "-crf", "18", "-maxrate", "2600k", "-bufsize", "3200k",
                        label + ".mp4"], cwd=clips, check=True)
        playlist.append(f"file '{label}.mp4'\n")

    for leg in report["legs"]:
        a, b = leg["sfc"]
        h = leg["hd"][0]
        lead = 12 if leg["name"] in ("gate", "turn2", "turn3") else 0
        segment(leg["name"], leg, a - lead, h - lead, b - a + 1 + lead)

    # Center a slow replay on Edain's first turn using each game's projected
    # position, never a fixed screen crop from a specific checkout.
    gate = report["legs"][0]
    scene = reference["scenes"][gate["event"]]
    glance = scene["turns"][0][0]
    when = gate["hd"][0] + glance - gate["sfc"][0]
    x, y = expand(scene["tracks"]["T3181B8"])[glance]
    cx, cy = expand(scene["camera"])[glance]
    frame = live["scenes"][gate["event"]]["frames"][str(when)]
    u, v = frame["actors"]["T3181B8"]["foot"]
    w, h = live["size"]
    segment("replay", gate, glance - 28, when - 28, 72,
            _crop(x + 8 - cx, y + 8 - cy, 64, 56, 256, 224),
            _crop(u * 1280 / w, v * 720 / h, 320, 180, 1280, 720))
    (clips / "list.txt").write_text("".join(playlist), encoding="ascii")
    subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-f", "concat", "-safe", "1",
                    "-i", "list.txt", "-c", "copy", "-movflags", "+faststart", "../field.mp4"],
                   cwd=clips, check=True)


def write_preview(root, report, ffmpeg):
    """Join the HD formation, both reinforcement waves and both healings."""
    clips = [sorted((root / "hd/opening").glob("*.jpg"))]
    for leg in report["legs"]:
        if leg["name"] in ("turn2", "turn3"):
            begin, end = leg["hd"]
            clips.append([root / "hd" / leg["event"] / f"{i:04d}.jpg" for i in range(begin - 12, end + 1)])
    for side in ("enemy", "player"):
        clips.append(sorted((root / "hd" / side).glob("*.jpg")))
    if len(clips) != 5 or not all(clips):
        raise ValueError("Incomplete HD preview")
    command = [ffmpeg, "-nostdin", "-v", "error", "-f", "image2pipe", "-framerate", "60",
               "-vcodec", "mjpeg", "-i", "-", "-an", "-vf", "scale=1280:720:flags=lanczos",
               "-c:v", "libx264", "-threads", "6", "-pix_fmt", "yuv420p", "-crf", "18",
               "-maxrate", "6000k", "-bufsize", "7500k", "-movflags", "+faststart", "preview.mp4"]
    with subprocess.Popen(command, cwd=root, stdin=subprocess.PIPE) as process:
        for clip in clips:
            for path in clip:
                process.stdin.write(path.read_bytes())
    if process.returncode:
        raise RuntimeError(f"FFmpeg preview failed ({process.returncode})")
