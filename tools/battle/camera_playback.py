"""Export complete ROM and HD replays for selected camera (C), timing (T)
or condition (N) numbers from the offline catalogue. Only the requested
conditions need to be captured. Neither game consumes the other's path.
"""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import camera_book as book
import camera_matrix as matrix
import camera_survey as survey
from replay import Replay, build_observer
from verify_camera_book import literal, pictures, traces


def catalogue():
    meta, references = matrix.load_reference()
    rows = [dict(id=i, c=v[6], v=v[8], t=v[1], ref=v) for i,v in enumerate(references,1)]
    book.shortcuts(rows)
    return meta['sha256'], rows


def select(rows, ids, counter):
    index = {'N':{r['id']:r for r in rows}}
    for key, field in [('C','c'),('T','v')]:
        index[key] = {r[field]:r for r in book.representatives(rows,field)}
    controls = {}
    if counter:
        # The same terminal condition can have several observed reply
        # sequences. Prefer the shortest and keep catalogue order for ties.
        for r in rows:
            t = survey.Shot(*r['t'])
            if t.word.isupper():
                continue
            stop = replace(t,word=t.word[0])
            if stop not in controls or len(t.word)<len(controls[stop].word):
                controls[stop] = t
        by_trial = {survey.Shot(*r['t']):r for r in rows}
    result = {}
    for code in ids:
        code = code.upper()
        if not re.fullmatch('[CTN][0-9]+',code) or int(code[1:]) not in index[code[0]]:
            raise ValueError('Unknown camera, timing or condition: '+code)
        r = index[code[0]][int(code[1:])]
        trial = survey.Shot(*r['t'])
        result[trial] = r
        if counter:
            peer = controls.get(trial) if trial.word.isupper() else replace(trial,word=trial.word[0])
            if peer in by_trial:
                result[peer] = by_trial[peer]
            else:
                print(code,'has no matching first-strike / reply control')
    return result


def capture(args, folder, roles, cases):
    args.cache.mkdir(parents=True,exist_ok=True)
    missing = [t for t in cases if not all((args.cache/(t.stem+ext)).is_file() for ext in ('.obs','.zst'))]
    if not missing:
        return
    game = Replay(args.sources,args.core.resolve(),build_observer(folder))
    try:
        video = survey.Video(game)
        for t in missing:
            print('ROM',t.key,flush=True)
            obs,frames = survey.sample(game,video,roles,t)
            survey.save(args.cache,t,obs,frames)
    finally:
        game.close()


def replay(args, folder, roles, cases):
    manifest, prefix = folder/'inputs.json', folder/'hd'
    matrix.inputs(manifest,roles,cases)
    matrix.godot(manifest,prefix,engine=args.godot)
    rows = []
    for t,entry,obs,orders,screen,hd in matrix.tracks(prefix,cases,args.cache):
        black = matrix.spans(~matrix.native(args.cache,t,obs).any(axis=(1,2))) if t.distance>2 else []
        reference = matrix.reference(t,roles,screen,black,obs['events'],entry['c'],entry['ref'][7],entry['v'])
        if json.loads(matrix.compact(reference))!=entry['ref']:
            raise ValueError('Recording differs from the ROM catalogue: '+t.key)
        faults = matrix.audit(t,obs,orders,hd,screen,black)
        if faults:
            raise ValueError((t.key,faults))
        key,_ = matrix.signature(t,screen,black,obs['events'])
        r = book.encode_row(entry['id'],t,[],obs,orders,screen,hd,black,entry['c'],entry['v'],[])
        r['layers'] = ''.join('1' if enclosed else '2' for enclosed in key[5])
        r['vol'] = '全帧'
        r['moments'] = sorted(set(r['pics']+[r['n']-1,r['p']-1]))
        r['pics'] = list(range(max(r['n'],r['p'])))
        mode = '辅助' if t.support else ('首击收尾' if len(t.word)==1 else
                                       '同侧续攻' if t.word.isupper() else '有反击')
        item = book.NAMES[-1 if t.source==survey.DANCE else t.weapon]
        r['spot'] = [len(rows),'N%05d · %d 格 · %s · %s'%(r['id'],t.distance,item,mode)]
        print('C%04d T%05d N%05d'%(r['c'],r['v'],r['id']),t.key,r['n'],r['p'],flush=True)
        rows.append(r)
    book.comparisons(folder,rows,strict=False)
    return rows


def run(args):
    version, index = catalogue()
    cases = select(index,args.ids,args.counter)
    roles,_ = survey.catalog(args.sources)
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        if args.cache is None:
            args.cache = folder/'rom'
        capture(args,folder,roles,cases)
        rows = replay(args,folder,roles,cases)
        book.render(args,folder,rows)
        data = book.package(folder,rows)
        about = '逐帧回放 · 战斗区每秒 60.0988 帧 · 画面按指令起点同步 · 原版与 HD 独立渲染'
        html = book.document('逐帧回放',rows,data,about,-1,version)
        args.output.parent.mkdir(parents=True,exist_ok=True)
        size = book.archive(args.output,html)
        with ZipFile(args.output) as archive:
            saved = archive.read(args.output.stem+'.html').decode()
        expected = {r['id']:r for r in json.loads(matrix.compact(rows))}
        traces(saved,expected,-1,None)
        count = pictures(folder,literal(saved,'BASE'),expected,False)
        print('Verified',len(rows),'conditions',count,'ticks',size,'bytes')


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('sources',type=Path)
    p.add_argument('core',type=Path)
    p.add_argument('output',type=Path,help='offline replay ZIP')
    p.add_argument('ids',nargs='+',help='camera, timing or condition IDs, e.g. C0049 T00125 N00147')
    p.add_argument('--counter',action='store_true',help='also include the closest matching first-strike / reply control')
    p.add_argument('--cache',type=Path,help='reuse and update a camera_survey cache')
    p.add_argument('--godot',default='godot')
    args = p.parse_args()
    if args.output.suffix.lower()!='.zip':
        p.error('Expected an output ZIP')
    try:
        run(args)
    except ValueError as ex:
        p.error(str(ex))
