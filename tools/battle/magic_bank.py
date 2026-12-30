"""Page directory shared by the game and the standalone battle viewer."""
import hashlib
import json
import zlib


def pack(source, tracks, pictures):
    # A cast needs one item. Keep those small indexes independently
    # seekable so the first Fire doesn't parse every frame of every spell.
    blob = bytearray()
    index = {}
    pages = []
    for item, series in tracks.items():
        plain = json.dumps(series, separators=(",", ":")).encode()
        compressed = zlib.compress(plain, 9)
        index[item] = [len(blob), len(compressed), len(plain)]
        blob.extend(compressed)
    for size, block in pictures:
        pages.append([len(blob), len(block), size])
        blob.extend(block)
    return dict(version=2, source=source, index=index, pages=pages,
                sha256=hashlib.sha256(blob).hexdigest()), blob


def unpack(meta, blob):
    if meta["version"] != 2 or hashlib.sha256(blob).hexdigest() != meta["sha256"]:
        raise ValueError("Unexpected spell data")
    tracks = {}
    for item, (start, length, size) in meta["index"].items():
        plain = zlib.decompress(blob[start:start+length])
        if len(plain) != size:
            raise ValueError("Invalid spell index for "+item)
        tracks[item] = json.loads(plain)
    return tracks
