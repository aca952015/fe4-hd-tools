"""Independent cartridge / live-player comparison, keyed by camera movement.

The HD manifest contains actor and dispatch inputs only. The native trajectory
never enters the live player. The optional review output records physical
left/right coordinates, scene origin and one bit of full-screen darkness.
"""
import argparse
from collections import Counter
from dataclasses import astuple
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import zlib

import numpy as np
import zstandard

from build_motion import ROOT
from camera_survey import catalog, control_cases, scenarios, load, HIDDEN


FIELDS = json.loads((ROOT/'validation/battle/terrain.json').read_text())


def field(t, ground):
    return FIELDS['winter' if t.chapter==4 else 'normal'][ground]


def compact(data):
    return json.dumps(data, ensure_ascii=False, separators=(',',':'))


def cases_for(source, groups=(), controls=False):
    roles,_ = catalog(source)
    cases = control_cases(roles) if controls else scenarios(roles)
    if groups:
        cases = {t:v for t,v in cases.items() if set(groups).intersection(v)}
    return roles, cases


def inputs(filename, roles, cases):
    rows = [[t.key,astuple(t),t.actors(roles)] for t in cases]
    filename.write_text(compact(rows))


def godot(manifest, target, render=False, engine='godot', project=ROOT):
    flags = ['--resolution','512x288','--disable-vsync','--fixed-fps','60'] if render else ['--headless']
    cmd = [engine,'--path',str(project),'--audio-driver','Dummy',*flags,
           '--script','res://tools/battle/camera_review.gd','--',
           str(manifest.resolve()),str(target.resolve())]
    if render:
        cmd.append('--render')
    with tempfile.TemporaryFile(mode='w+') as stream:
        result = subprocess.run(cmd,stdout=stream,stderr=subprocess.STDOUT)
        stream.seek(0)
        output = stream.read()
    print(output.strip(),flush=True)
    if result.returncode or 'ERROR:' in output or ('CAMERA_IMAGES frames=' if render else
                                                   'CAMERA_REVIEW rows=') not in output:
        raise RuntimeError("Godot camera review failed")


def native(cache, t, obs):
    raw = zstandard.ZstdDecompressor().decompress((cache/(t.stem+'.zst')).read_bytes())
    if hashlib.sha256(raw).hexdigest()!=obs['pixels'] or len(raw)!=len(obs['screen'])*112*512:
        raise ValueError('Damaged original capture '+t.key)
    return np.frombuffer(raw,'<u2').reshape(-1,112,256)


def spans(values):
    edges = np.flatnonzero(np.diff(np.r_[False,values,False])).tolist()
    return [(a,b-1) for a,b in zip(edges[::2],edges[1::2])]


def changes(values):
    xs = np.asarray(values,dtype='int32')
    pos = np.r_[0,np.flatnonzero(np.diff(xs))+1]
    return np.stack([pos,xs[pos]],axis=1).ravel().tolist()


def sweeps(camera):
    """All changes, including sub-tile recoil. Timing uses zero-based ticks."""
    moves = []
    for at, step in enumerate(np.diff(camera).tolist(),1):
        if not step:
            continue
        # A one-tick repeat occurs for half-speed tracking. Keep the
        # dwell in the trace. It doesn't reverse the direction of a sweep.
        if moves and moves[-1][2]*step>0 and at-moves[-1][1]<=2:
            m = moves[-1]
            m[1] = at
            m[2] += step
            m[3] = max(m[3],abs(step))
        else:
            moves.append([at-1,at,step,abs(step)])
    return moves


def signature(t, screen, black, events):
    # Distinguish entry geometry, the order of handoffs, signed stride at
    # every moving tick and the duration of each black cut. An idle pause
    # is part of the precise timing variant, not a new camera move.
    x = screen[:,2]
    turns = tuple(tick for tick,mark in events if mark=='begin')+(len(x),)
    policy = []
    for j,c in enumerate(t.word):
        a,b = turns[j:j+2]
        steps = np.diff(x[max(a-1,0):b])
        policy.append((int(c.islower()),tuple(steps[steps!=0].tolist())))
    bg = field(t,t.origin if t.source_field else t.ground)
    planes = [enclosed(bg)]
    if t.distance>2:
        planes.insert(0,enclosed(field(t,t.origin)))
    layout = 'support' if t.support else min(t.distance,3)
    presence = tuple(tuple(spans(screen[:,i]!=HIDDEN)) for i in (0,1))
    key = (layout,t.left,tuple(screen[0].tolist()),tuple(policy),
           tuple(end-start+1 for start,end in black),tuple(planes),
           tuple((len(v),bool(v and v[-1][1]==len(x)-1)) for v in presence))
    # Precise schedule: preserve every stationary tick, release / dodge /
    # hit and first appearance or departure of either character.
    clock = (key,x.tobytes(),tuple(black),tuple(map(tuple,events)),presence)
    return key,clock


def enclosed(stage):
    return stage==7 or 10<=stage<=17 or stage==21


def audit(t, obs, orders, hd, screen, black):
    errors = {}
    if not orders or len(orders)!=len(t.word) or any(o[0]!=t.pair for o in orders):
        return {'order':orders}
    end = min(len(hd),len(screen))
    # The notice reserves its final still so the label is legible. Actual
    # playback also shortens the native defeat after the collapse starts.
    if len(hd)!=len(screen) and not (t.word=='Z' and len(hd)>len(screen)
                                    and np.all(hd[len(screen):,:3]==hd[len(screen)-1,:3])):
        errors['ticks'] = [len(screen),len(hd)]
    for i,name in enumerate(('left','right','pan')):
        diff = np.flatnonzero(hd[:end,i]!=screen[:end,i])
        if not diff.size:
            continue
        # Fortify is an area action. The instrumented summary also submits
        # the scratch recipient at X=127 under the caster at X=128.
        if (i==0 and t.support and t.weapon==92 and np.all(screen[:,0]==127) and
                np.all(hd[:,0]==HIDDEN) and screen[0,1]==128):
            continue
        j = int(diff[0])
        errors[name] = [len(diff),j,int(screen[j,i]),int(hd[j,i])]
    cuts = spans((hd[:,3]>>8)==5)
    if cuts!=black:
        errors['black'] = [black,cuts]
    target = field(t,t.origin if t.source_field else t.ground)
    desired = np.full(end,target)
    if t.distance>=3:
        appear = np.flatnonzero(screen[:,t.left]!=HIDDEN)
        if not appear.size:
            errors['target'] = -1
        else:
            desired[:appear[0]] = field(t,t.origin)
    diff = np.flatnonzero((hd[:end,3]&255)!=desired)
    if diff.size:
        errors['stage'] = [len(diff),int(diff[0])]
    events = obs['events']
    for j,order in enumerate(orders):
        at = order[1]
        begin = [k for k,e in events if e=='begin'][j]
        finish = ([k for k,e in events if e=='begin']+[len(screen)])[j+1]
        if begin!=at:
            errors['begin'+str(j)] = [begin,at]
        for name,col,marks in [('release',3,['spell','shoot']),('dodge',5,['dodge']),('hit',4,['impact','heal'])]:
            ref = [k for k,e in events if begin<=k<finish and e in marks]
            visible = order[col]>=0
            if col==4:
                visible &= order[5]<0 and (not t.support or t.weapon in (88,89,90,91,98))
            actual = [at+order[col]] if visible else []
            if ref!=actual:
                errors[name+str(j)] = [ref,actual]
    return errors


def tracks(prefix, cases, cache):
    index = json.loads(prefix.with_suffix('.json').read_text())
    raw = np.memmap(prefix.with_suffix('.bin'),mode='r',dtype='uint8')
    for t,groups in cases.items():
        offset,orders = index[t.key]
        total = sum(o[2] for o in orders)
        hd = np.frombuffer(raw,'<i2',count=4*total,offset=offset).reshape(-1,4)
        r = load(cache,t)
        screen = np.array(r['screen'],dtype='<i2')
        yield t,groups,r,orders,screen,hd


def reference(t, roles, screen, black, events, shot_id, sample, variant):
    """Only cartridge-side observations enter this regression fixture.

    Store a digest, not a second set of paths for the live player. A row
    includes both actor slots, camera X, terrain and full-black status.
    """
    data = np.zeros((len(screen),4),dtype='<i2')
    data[:,:3] = screen
    if t.support and t.weapon==92:
        data[:,0] = HIDDEN  # Omit the dummy recipient of Fortify.
    data[:,3] = field(t,t.origin if t.source_field else t.ground)
    if t.distance>=3:
        first = np.flatnonzero(screen[:,t.left]!=HIDDEN)[0]
        data[:first,3] = field(t,t.origin)
    for a,b in black:
        data[a:b+1,3] |= 256
    marks = []
    for tick,event in events:
        if event=='begin':
            marks.append([tick,-1,-1,-1])
        elif event in ('spell','shoot','impact','heal','dodge'):
            slot = {'spell':1,'shoot':1,'impact':2,'heal':2,'dodge':3}[event]
            marks[-1][slot] = tick
    digest = hashlib.sha256(data.tobytes()).hexdigest()
    return [t.key,astuple(t),t.actors(roles),len(screen),marks,digest,shot_id,sample,variant]


def save_reference(folder, report, rows, name='camera_matrix'):
    folder.mkdir(parents=True,exist_ok=True)
    raw = compact(rows).encode()
    meta = dict(report,bytes=len(raw),references=hashlib.sha256(raw).hexdigest(),
                samples=sum(1 for row in rows if row[7]))
    (folder/(name+'.bin')).write_bytes(zlib.compress(raw,9))
    (folder/(name+'.json')).write_text(json.dumps(meta,indent=2)+'\n')


def load_reference(path=ROOT/'validation/battle/camera_matrix.json'):
    meta = json.loads(path.read_text())
    raw = zlib.decompress(path.with_suffix('.bin').read_bytes())
    if len(raw)!=meta['bytes'] or hashlib.sha256(raw).hexdigest()!=meta['references']:
        raise ValueError('Invalid camera reference digest')
    rows = json.loads(raw)
    if (len(rows)!=meta['cases'] or meta['failed'] or any(len(r)!=9 for r in rows)
            or {r[6] for r in rows}!=set(range(1,meta['shots']+1))
            or {r[8] for r in rows}!=set(range(1,meta['variants']+1))
            or len({(r[6],r[8]) for r in rows})!=meta['variants']):
        raise ValueError('Incomplete camera references')
    return meta,rows


def run(args):
    controls = getattr(args,'controls',False)
    roles,cases = cases_for(args.sources,args.group,controls)
    prefix = args.target
    prefix.parent.mkdir(parents=True,exist_ok=True)
    manifest = prefix.with_suffix('.input.json')
    inputs(manifest,roles,cases)
    if not args.reuse:
        godot(manifest,prefix,engine=args.godot)
    if args.hd_only:
        return
    errors = {}
    total = Counter()
    kinds,timings = {},{}
    references, samples = [],set()
    digest = hashlib.sha256()
    for i,(t,g,r,orders,screen,hd) in enumerate(tracks(prefix,cases,args.cache),1):
        if t.distance>2 or args.check_all_pixels:
            pixels = native(args.cache,t,r)
            black = spans(~pixels.any(axis=(1,2))) if t.distance>2 else []
        else:
            black = []
        diff = audit(t,r,orders,hd,screen,black)
        if diff:
            errors[t.key] = diff
        key,clock = signature(t,screen,black,r['events'])
        shot = kinds.setdefault(key,len(kinds)+1)
        variant = timings.setdefault(clock,len(timings)+1)
        if getattr(args,'reference',None):
            # Always cover the distinct openings, both directions, drains
            # and transitions. --all-shots runs every condition.
            small = (min(3,t.distance),t.left,tuple(screen[0]),t.word[:2],bool(t.vantage),
                     tuple(key[4:6]),t.weapon if t.distance>2 or t.support else None)
            if controls:
                small = t  # Keep the entire small control set in the fast test.
            references.append(reference(t,roles,screen,black,r['events'],shot,small not in samples,variant))
            samples.add(small)
        digest.update(compact([t.key,orders,black,r['events']]).encode())
        digest.update(screen.tobytes())
        digest.update(hd.tobytes())
        total.update(cases=1,commands=len(orders),native=len(screen),hd=len(hd),
                     play=sum(o[7] for o in orders),compared=min(len(hd),len(screen)),
                     cuts=len(black),holds=int(t.word=='Z' and len(hd)>len(screen)),
                     defeat=int(bool(orders) and orders[-1][7]<orders[-1][2]),
                     area=int(t.support and t.weapon==92))
        if i%1000==0:
            print(i,'/',len(cases),'mismatch',len(errors),flush=True)
    total.update(shots=len(kinds),variants=len(timings),failed=len(errors))
    result = dict(total,sha256=digest.hexdigest())
    prefix.with_suffix('.errors.json').write_text(json.dumps(errors,indent=1)+'\n')
    prefix.with_suffix('.report.json').write_text(json.dumps(result,indent=2)+'\n')
    print(result)
    if errors:
        print(next(iter(errors.items())))
        raise SystemExit(1)
    if references:
        save_reference(args.reference,result,references,'camera_controls' if controls else 'camera_matrix')


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('sources',type=Path)
    p.add_argument('cache',type=Path)
    p.add_argument('target',type=Path)
    p.add_argument('--godot',default='godot')
    p.add_argument('--group',action='append')
    p.add_argument('--controls',action='store_true',help='Audit only the 48 handoff and counter controls')
    p.add_argument('--reuse',action='store_true')
    p.add_argument('--hd-only',action='store_true')
    p.add_argument('--check-all-pixels',action='store_true')
    p.add_argument('--reference',type=Path,help='Write verified offline tests into this directory')
    options = p.parse_args()
    if options.reference and (options.group or not options.check_all_pixels or options.hd_only):
        p.error('Generating references requires the full selected set and --check-all-pixels')
    run(options)
