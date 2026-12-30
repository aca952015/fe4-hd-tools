"""Compile field changes, support timings and initiative differences.

Read only timing differences. Never copy the reference X coordinates or a
raster into the game. A new stage can change time *before* a blackout and
after the receiving unit appears. Both stage indices matter.
"""
import argparse
from collections import defaultdict
from dataclasses import replace
import json
from pathlib import Path

from build_motion import ROOT
from camera_survey import catalog, load, scenarios, HIDDEN
from capture import DISTANT, MAGIC
from verify_terrain import BALLISTAS


def picture_frames(directory, shot):
    import numpy as np
    import zstandard
    picture = (directory/(shot.stem+'.zst')).read_bytes()
    raw = zstandard.ZstdDecompressor().decompress(picture)
    return np.frombuffer(raw, '<u2').reshape(-1, 112*256)


def intervals(frames):
    import numpy as np
    dark = ~frames.any(axis=1)
    edges = np.flatnonzero(np.diff(np.r_[False, dark, False])).tolist()
    return [(a,b-1) for a,b in zip(edges[::2],edges[1::2])]


def timing(directory, shot):
    import numpy as np
    r = load(directory, shot)
    marks = {k:t for t,k in r['events']}
    launch = marks.get('spell', marks.get('shoot'))
    enter = next(t for t,row in enumerate(r['screen']) if row[shot.left]!=HIDDEN)
    leave = max(t for t,row in enumerate(r['screen']) if row[1-shot.left]!=HIDDEN)
    frames = picture_frames(directory, shot)
    (black, fade), = intervals(frames)
    if enter-leave!=2 or not launch < black <= enter <= fade < marks['impact']:
        raise ValueError(('Unexpected stage change', shot.key, launch, leave, enter, black, fade))
    # Some Blizzard casters take one last visible step during the cast.
    # On indoor stages the step can precede the outside one by 2–3 ticks.
    speaker = [row[1-shot.left] for row in r['screen'][:leave+1]]
    step = max((t-launch for t in range(launch+7, leave+1)
                if speaker[t]!=speaker[t-1]), default=0)
    # The actor stays visible over the black or blue effect. Measure
    # the sky, separate from the earlier full-field camera blackout.
    tail = 0
    if shot.weapon in (66,82):
        sky = frames[:, :8*256]
        opaque = np.all(sky==(0 if shot.weapon==66 else 10527),axis=1)
        last = int(np.flatnonzero(opaque)[-1])
        if last<=marks['impact'] or last+1>=len(frames):
            raise ValueError(('Missing background recovery',shot.key))
        tail = len(frames)-last-1
    return (enter-launch, marks['impact']-launch, len(r['screen'])-launch,
            black-enter, fade-enter, step, tail)


def profiles(source, directory):
    roles,_ = catalog(source)
    stages = json.loads((ROOT/'validation/battle/terrain.json').read_text())
    measured = defaultdict(dict)
    for t,groups in scenarios(roles).items():
        if not ('stages' in groups or 'casters' in groups):
            continue
        bank = stages['winter' if t.chapter==4 else 'normal']
        a, b = bank[t.origin], bank[t.ground]
        key = (t.source,t.weapon,t.left)
        measured[key][(a,b)] = timing(directory, t)
    return measured


def commands(row):
    begins = [t for t,name in row['events'] if name=='begin']+[len(row['screen'])]
    for a,b in zip(begins,begins[1:]):
        events = [(t-a,name) for t,name in row['events'] if a<=t<b]
        yield row['screen'][a:b], events


def reaction_id(shot, index):
    def gear(pack,item):
        return item if (pack in MAGIC or pack>=128) and item!=65535 else 0
    mark = shot.word[index].upper()
    variant = mark if mark in 'XWZH' else ''
    weapon = shot.weapon if shot.distance>2 else gear(shot.source,shot.weapon)
    return '%s_%d_%d_%s.%d.%d%s'%(shot.pair,weapon,
            gear(shot.target,shot.other),shot.order,shot.left,index+1,variant)


def phase(a, b, key):
    base, marks = a
    other, timing = b
    delta = len(other)-len(base)
    if not delta and a==b:
        return 0
    if [name for _,name in marks]!=[name for _,name in timing]:
        raise ValueError(('Unexpected initiative path',key))
    release = next((t for t,k in marks if k=='spell'),None)
    if release is None or any(y-x!=(delta if x>release else 0)
                              for (x,_),(y,_) in zip(marks,timing)):
        raise ValueError(('Nonuniform initiative clock',key))
    hold = release+6
    check = [base[max(hold,t-delta) if t>hold else t] for t in range(len(other))]
    if check!=other:
        raise ValueError(('Initiative changes movement',key))
    return delta


def initiative(source, directory):
    """Compare the initiative bit independently of the opening direction.

    Changes are local to a command and damage type. Every measured tick
    on both sides of the stationary hold must agree before accepting it.
    """
    roles,_ = catalog(source)
    shifts = {}
    for shot,groups in scenarios(roles).items():
        if 'initiative' not in groups:
            continue
        base = load(directory,replace(shot,vantage=shot.left))
        other = load(directory,replace(shot,vantage=1-shot.left))
        for j,(a,b) in enumerate(zip(commands(base),commands(other))):
            delta = phase(a,b,shot.key)
            key = reaction_id(shot,j)
            if shifts.setdefault(key,delta)!=delta:
                raise ValueError(('Inconsistent initiative phase',key))
    return {k:v for k,v in shifts.items() if v}


def support_clock(plain, current, label):
    """Express the change as holds between identical poses.

    Some staves have two separate pauses, so a single shift from release
    to recovery can start moving a recipient on the wrong frame.
    """
    a,b = plain['assistance'],current['assistance']
    if [p for _,p in a]!=[p for _,p in b]:
        raise ValueError(('Different staff poses',label))
    events,now = ({name:t for t,name in r['events']} for r in (plain,current))
    if events.keys()!=now.keys() or events.get('spell')!=now.get('spell'):
        raise ValueError(('Different staff launch',label))
    delta = now['end']-events['end']
    heal = now.get('heal',0)-events.get('heal',0)
    changes = []
    shift = 0
    for (tick,_),(at,_) in zip(a,b):
        if at-tick!=shift:
            shift = at-tick
            changes.extend([at,shift])
    # Check every frame, including the intervals when the target is hidden.
    raw = plain['screen']
    for t,observed in enumerate(current['screen']):
        offset = 0
        index = t
        for at,new in zip(changes[::2],changes[1::2]):
            if t<at:
                index = min(t-offset,at-new-1)
                break
            offset = new
        else:
            index = t-offset
        if index<0 or raw[min(index,len(raw)-1)]!=observed:
            raise ValueError(('Staff camera moved',label,t))
    return (delta,heal,*changes)


def support_scenery(directory, shots):
    """Verify the source/recipient choice from ROM pixels.

    Compare a clear strip at the left of the opening field against the
    same staff on two controls where both units stand on identical ground.
    """
    import zstandard
    width = 512
    sample = {}
    for shot in shots:
        with (directory/(shot.stem+'.zst')).open('rb') as data:
            with zstandard.ZstdDecompressor().stream_reader(data) as stream:
                frame = stream.read(width*112)
        if len(frame)!=width*112:
            raise ValueError(('Missing opening',shot.key))
        sample[shot] = b''.join(frame[x:x+54] for x in range(0,len(frame),width))
    if len(sample)!=64:
        raise ValueError('Incomplete support scenery controls')
    for shot,picture in sample.items():
        if shot.origin==shot.ground:
            continue
        caster = sample[replace(shot,ground=shot.origin)]
        recipient = sample[replace(shot,origin=shot.ground)]
        if caster==recipient or picture!=(caster if shot.source_field else recipient):
            raise ValueError(('Unexpected support field',shot.key))


def assistance(source, directory):
    roles,_ = catalog(source)
    fields = json.loads((ROOT/'validation/battle/terrain.json').read_text())
    classes = {(0,0):0}
    table = {}
    cases = scenarios(roles)
    support_scenery(directory,[t for t,g in cases.items() if 'support_side' in g])
    for shot,groups in cases.items():
        if 'assistance' not in groups:
            continue
        bank = fields['winter' if shot.chapter==4 else 'normal']
        stage = bank[shot.origin if shot.source_field else shot.ground]
        plain = load(directory,replace(shot,origin=25,ground=25,chapter=0))
        clock = support_clock(plain,load(directory,shot),shot.key)
        key = '%02x.%d'%(shot.source,shot.weapon)
        table.setdefault(key,[None]*22)[stage] = classes.setdefault(clock,len(classes))
    if len(table)!=76 or any(None in v for v in table.values()):
        raise ValueError('Incomplete support clocks')
    return dict(rows=list(classes),index=table)


def measure_shift(original, alternate, default, far, tag):
    """The approach, reaction and end can cross VBlank independently.

    Keep only those three clock differences. Both actors and the camera
    continue to use their original motion records.
    """
    (a,events),(b,changed) = original,alternate
    first = {k:t for t,k in events}
    second = {k:t for t,k in changed}
    launch = 'spell' if 'spell' in first else 'shoot'
    hit = 'dodge' if 'dodge' in first else 'impact'
    if first.keys()!=second.keys() or first[launch]!=second[launch]:
        raise ValueError(('Unexpected field command',tag))
    shift = [default[0],second[hit]-first[hit],len(b)-len(a)]
    if not far:
        def advance(row,markers):
            return next((t for t in range(markers[launch]+7,markers[hit])
                         if row[t][2]!=row[t-1][2]),None)
        start,end = advance(a,first),advance(b,second)
        if start is not None and end is not None:
            shift[0] = end-start
    return shift


def independent_steps(original, alternate, slot, shift, far, label):
    """Find changes to an actor's *world* motion, excluding the pan.

    Only the timestamps of changes to a hold survive. An actor that
    follows the hit clock needs no second timeline.
    """
    a,events = original
    b,_ = alternate
    markers = {k:t for t,k in events}
    release = markers.get('spell',markers.get('shoot'))
    hit = markers.get('dodge',markers.get('impact'))
    def steps(track):
        prev = None
        for tick,row in enumerate(track):
            world = row[slot]+row[2] if row[slot]!=HIDDEN else HIDDEN
            if world!=prev:
                yield tick,world
                prev = world
    x,y = list(steps(a)),list(steps(b))
    if [v for _,v in x]!=[v for _,v in y]:
        raise ValueError(('Field changed the actor path',label,slot))
    holds = []
    separate = False
    last = 0
    for (i,value),(j,_) in zip(x,y):
        delay = j-i
        if i>release+6 and value!=HIDDEN:
            if far:
                separate |= i>hit+70 and delay!=shift[2]
            elif i<hit-60:
                separate |= delay!=shift[0]
            elif i<hit+12:
                separate |= delay!=shift[1]
            else:
                separate |= delay!=shift[2] or shift[1]!=shift[2]
        if delay!=last:
            holds.extend([j,delay])
            last = delay
    return (holds or [0,0]) if separate else []


def field_clocks(source, directory, cuts):
    """Calibrate the residual timing changes of a full command list.

    An isolated spell controls the normal clock. Record departures from
    that clock only when a different handoff, facing or reaction was
    observed. A command on a different field keeps its own timing.
    """
    roles,_ = catalog(source)
    cases = scenarios(roles)
    stages = json.loads((ROOT/'validation/battle/terrain.json').read_text())
    clocks = json.loads((ROOT/'hd_data/battle/clocks.json').read_text())
    corrections = {}
    for shot,groups in cases.items():
        if not set(groups).intersection(('one_plane','cut_forms','siege_recovery')):
            continue
        far = shot.distance>2
        if not far and not any(p>=128 or p in MAGIC for p in (shot.source,shot.target)):
            continue
        road = replace(shot,origin=25,ground=25,chapter=0,vantage=0 if far else shot.left)
        bank = stages['winter' if shot.chapter==4 else 'normal']
        origin = bank[shot.origin]
        field = bank[shot.origin if shot.source_field else shot.ground]
        before = commands(load(directory,road))
        after = commands(load(directory,shot))
        elapsed = 0
        dark = None
        for j,(a,b) in enumerate(zip(before,after)):
            start = elapsed
            elapsed += len(b[0])
            p,item = ((shot.source,shot.weapon) if shot.word[j].isupper() else (shot.target,shot.other))
            if not far and p<128 and p not in MAGIC:
                continue
            profile = '%02x.%d'%(p,item)
            key = reaction_id(shot,j)
            if far:
                if item in BALLISTAS:
                    profile = '5c.58'
                if shot.left and profile+'.L' in cuts['clocks']:
                    profile += '.L'
                address = origin*22+field
                pos = cuts['pairs'].index(field*23 if j else address)
                row = cuts['rows'][cuts['clocks'][profile][pos]]
                default = list(row[:3])
            else:
                left = int(shot.left!=shot.vantage)
                address = field+22*left
                delay = cuts['initiative'].get(key,0) if left else 0
                default = [v+delay for v in clocks[profile][1][field]]
            shift = measure_shift(a,b,default,far,shot.key)
            # Compare in opening order so that viewer mirroring is free.
            steps = [independent_steps(a,b,i,shift,far,shot.key) for i in (1-shot.left,shot.left)]
            fade = []
            if far and j>0:
                if dark is None:
                    dark = intervals(picture_frames(directory,shot))
                launch = next(t for t,k in b[1] if k in ('spell','shoot'))
                span = [v-start-launch-row[3] for v in dark[j]]
                if span!=list(row[4:6]):
                    fade = span
            if shift!=default or any(steps) or fade:
                index = '%s.%d'%(key,address)
                result = shift+steps+[fade] if any(steps) or fade else shift
                if corrections.setdefault(index,result)!=result:
                    raise ValueError(('Ambiguous field clock',index,shot.key))
    return corrections


def compile_clocks(measured):
    # One row per physical entry side unless both directions agree.
    banks = {}
    keys = sorted({(a,b) for table in measured.values() for a,b in table})
    if len(measured)!=34 or len(keys)!=322:
        raise ValueError("Incomplete set of stage timings")
    palette = {}
    recovery = {}
    for (source,item,left), table in sorted(measured.items()):
        if item not in (*BALLISTAS,*DISTANT) or len(table)!=len(keys):
            raise ValueError((source,item,left,len(table)))
        start, hit, end, _, _, base_step, base_tail = table[2,2]
        track = []
        for ab in keys:
            at,land,stop,first,last,step,tail = table[ab]
            if item==66:
                if at+last-land not in (-348,-347):
                    raise ValueError(('Unexpected meteor flight',ab))
                if recovery.setdefault(ab[1],base_tail-tail)!=base_tail-tail:
                    raise ValueError(('Ambiguous meteor palette recovery',ab))
            elif item==82 and tail!=45:
                raise ValueError(('Unexpected Fenrir palette recovery',ab,tail))
            if bool(step)!=bool(base_step):
                raise ValueError(('Different cast movement', source, item, left, ab))
            row = (at-start, land-hit, stop-end, at, first, last, step, step-base_step)
            track.append(palette.setdefault(row,len(palette)))
        key = f'{source:02x}.{item}'
        if left:
            if banks[key]!=track:
                banks[key+'.L'] = track
        else:
            banks[key] = track
    return dict(pairs=[a*22+b for a,b in keys], rows=list(palette), clocks=banks,
                meteor_recovery=[recovery[n] for n in range(22)])


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('cache',type=Path)
    parser.add_argument('--out',type=Path,default=ROOT/'hd_data/battle/cuts.json')
    options = parser.parse_args()
    result = compile_clocks(profiles(options.source,options.cache))
    result['initiative'] = initiative(options.source,options.cache)
    result['assistance'] = assistance(options.source,options.cache)
    result['field_clocks'] = field_clocks(options.source,options.cache,result)
    print('Stage pairs',len(result['pairs']),'profiles',len(result['clocks']),'changes',len(result['rows']))
    options.out.write_text(json.dumps(result,separators=(',',':'))+'\n')
