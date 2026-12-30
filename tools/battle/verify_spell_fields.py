"""Capture the spell clock across real terrain cuts, separate from the camera.

Compare numbered, indexed foreground images, including all intervening holds
and blanks. Omit the landscape and the actor plane from both digests.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory

import numpy as np

from build_magic import HEIGHT, indexed
from camera_survey import Shot
from capture_magic import MagicStudy, SWORDS, SPELLS, field_trials, key, planes
from replay import Replay, build_observer


def proof(path, t):
    with np.load(path) as raw:
        release, event = map(int, raw['markers'])
        frames = raw['layers']
    digest = hashlib.sha256()
    visible = []
    dark = []
    stored = {}
    for tick, layer in enumerate(frames, release+1):
        black, white = layer[:, :HEIGHT]
        if not black.any() and np.all(white==white[0,0]) and (
                t.distance>2 or white[0,0] in (0,65535)):
            if t.weapon==66 and tick>event and not white.any():
                dark.append(tick)
            continue
        if t.left:
            black, white = black[:, ::-1], white[:, ::-1]
        visible.append(tick)
        digest.update(struct.pack('<I', tick))
        frame = layer.tobytes()
        if frame not in stored:
            stored[frame] = indexed(black, white)
        digest.update(stored[frame])
    if not visible:
        raise ValueError(str(path))
    return [event, [visible[0],visible[-1],len(visible)], digest.hexdigest(),
            [min(dark),max(dark)] if dark else []]


def conditions():
    for item, left, origin, field in ((66,1,4,3), (66,0,3,4), (71,0,3,0), (71,1,4,3),
                                      (76,0,3,4), (76,1,4,3), (82,1,4,9), (82,0,3,4)):
        for word in ('A','M'):
            yield Shot(0x3c,0x36,4,word,item,40,left,origin,field)
    for item,pack,other,distance,left,word in field_trials():
        if pack!=0x3c:
            yield Shot(pack,other,distance,word,item,40,left,25,4)
    for item in (*SPELLS,*SWORDS):
        for left in (0,1):
            for word in ('A','M'):
                yield Shot(0x80 if item in SWORDS else 0x3c,0x36,2,word,item,40,left,25,4)


def verify(game, source, directory):
    study = MagicStudy(game, source)
    result = []
    for t in conditions():
        args = (t.weapon,t.source,t.target,t.distance,t.left,t.word)
        path = directory/(key(*args)+'-%d-%d.npz'%(t.origin,t.ground))
        if not path.exists():
            study.capture(args,path,terrain=(t.origin,t.ground))
        result.append([list(t.actors(study.roles)),t.left,t.origin,t.ground,t.word,*proof(path,t),t.distance])
    return result


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('core',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--cache',type=Path,help='Reuse isolated measurements from the same ROM and core')
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        game = Replay(args.source,args.core.resolve(),build_observer(Path(tmp)),options=planes)
        try:
            folder = args.cache or Path(tmp)
            folder.mkdir(exist_ok=True,parents=True)
            rows = verify(game,args.source,folder)
        finally:
            game.close()
    args.output.write_text(json.dumps(rows,indent=1)+'\n')
