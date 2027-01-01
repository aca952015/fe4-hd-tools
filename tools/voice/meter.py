"""Compare native Vorbis samples with Godot AudioStreamPlayback.mix_audio."""
from concurrent.futures import ThreadPoolExecutor
import math
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pyebur128 as ebu
from scipy.signal import resample_poly
import soundfile as sf

import qa_runtime as qa


def db(amplitude):
    return 20 * math.log10(max(1e-12, float(amplitude)))


def levels(samples, rate):
    if not len(samples) or not np.isfinite(samples).all() or not np.any(samples):
        raise ValueError("Empty, silent or non-finite samples")
    state = ebu.R128State(1, rate, int(ebu.MeasurementMode.MODE_TRUE_PEAK | ebu.MeasurementMode.MODE_I))
    state.add_frames(samples, len(samples))
    loudness = ebu.get_loudness_global(state)
    # Drain the true-peak filter without lengthening the loudness measurement.
    state.add_frames(np.zeros(128, dtype="float32"), 128)
    high = resample_poly(samples, 4, 1, window=("kaiser", 8.6))
    return (db(ebu.get_true_peak(state, 0)), db(np.max(np.abs(high))),
            loudness if math.isfinite(loudness) else None)


def read_batch(folder, expected):
    rows, offset = [], 0
    path = folder / "samples.pcm"
    for row in (folder / "index.tsv").read_text(encoding="utf-8").splitlines():
        key, n, rate = row.split("\t")
        n, rate = int(n), int(rate)
        if n < 1 or rate <= 0:
            raise ValueError("Invalid Godot sample count or mix rate")
        rows.append((key, path, offset, n, rate))
        offset += n * 8
    if [row[0] for row in rows] != expected or path.stat().st_size != offset:
        raise ValueError("Unexpected PCM order or byte count")
    return rows


def analyse(root, row):
    key, path, offset, count, rate = row
    with sf.SoundFile(root / key) as voice:
        if (voice.format, voice.subtype, voice.channels, voice.samplerate) != ("OGG", "VORBIS", 1, 22050):
            raise ValueError(f"Expected mono 22050 Hz Vorbis: {key}")
        native = voice.read(dtype="float32")
        if len(native) != voice.frames or abs(len(native) / 22050 - count / rate) > 0.02:
            raise ValueError(f"Unexpected decoded duration: {key}")
    stereo = np.fromfile(path, dtype="<f4", count=count * 2, offset=offset)
    if len(stereo) != count * 2 or not np.array_equal(stereo[::2], stereo[1::2]):
        raise ValueError(f"Truncated PCM or different left/right channels: {key}")
    mixed = np.ascontiguousarray(stereo[::2])
    a, b, lufs = levels(native, 22050)
    c, d, _ = levels(mixed, rate)
    return key, {"seconds": len(native) / 22050, "mix_rate": rate, "lufs": lufs,
                 "peaks": {"native_ebu": a, "native_4x": b, "godot_ebu": c, "godot_4x": d}}


def measure(game, keys, godot):
    result = {}
    script = Path(__file__).with_name("pcm.gd")
    with ThreadPoolExecutor(max_workers=3) as pool:
        for start in range(0, len(keys), 96):
            batch = keys[start:start+96]
            with TemporaryDirectory(prefix="fe4-pcm-") as tmp:
                folder = Path(tmp)
                (folder / "keys.txt").write_text("\n".join(batch) + "\n", encoding="utf-8")
                qa.check(godot, game, script, rf"VOICE_PCM count={len(batch)} rate=[1-9]\d*", [folder])
                rows = read_batch(folder, batch)
                result.update(pool.map(lambda row: analyse(game / "hd_data/audio", row), rows))
    return result
