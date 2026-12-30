"""Compare the effect of changing defender reach separately from adding
a reply to the command list. Use only matched, audited N conditions.
"""
import argparse
from collections import defaultdict
import csv
from dataclasses import replace
import json
from pathlib import Path
from zipfile import ZipFile
import zlib

import camera_book as book
from camera_matrix import ROOT, compact, load_reference
from camera_survey import Shot
from verify_camera_book import literal, pictures, require


def controls(rows, references):
    items = json.loads((ROOT/'content/fe4.prologue.json').read_text())['items']

    def reaches(item, distance):
        weapon = items.get(str(item),{})
        return weapon.get('kind')==0 and weapon['min_range']<=distance<=weapon['max_range']

    outside, stops, fights = defaultdict(list), {}, []
    for n,(r,ref) in enumerate(zip(rows,references),1):
        require((r['id'],r['c'],r['v'],r['t'],r['n'])==(n,ref[6],ref[8],ref[1],ref[3]),
                'Mismatched camera catalogue N%d'%n)
        t = Shot(*r['t'])
        # In a Vantage encounter the opening actor is the defender.
        # Keep initiator, exact first command and both physical actors
        # fixed. Allow the defender's equipped weapon and pose to change.
        if t.support or t.distance>2 or t.vantage or 'H' in t.word:
            continue
        a,b = ref[2]
        if not reaches(a[3],t.distance) or items.get(str(b[3]),{}).get('kind')!=0:
            continue
        key = (replace(t,target=0,other=0,word=t.word[0]),tuple(b[:3]))
        if not reaches(b[3],t.distance):
            if len(t.word)==1:
                outside[key].append(r)
        elif len(t.word)==1:
            stops[t] = r
        elif not t.word.isupper():
            fights.append((key,t,r))
    for key,t,fight in fights:
        stop = stops.get(replace(t,word=t.word[0]))
        if stop:
            for other in outside.get(key,[]):
                yield other,stop,fight


def difference(a,b):
    first = book.different(a,b,0)
    require(first==book.different(a,b,1),'ROM / HD first divergence differs')
    return first


def point(group, gear, reply):
    end = min(min(r['n'],r['p']) for r in group)
    # Always compare three live pictures at precisely the same time.
    # If the paths coincide, show the initial hit or dodge instead.
    for tick in (gear,reply):
        if 0<=tick<end:
            return tick
    contact = next(tick for tick,kind in group[1]['e'] if kind in ('impact','dodge'))
    return min(contact+1,end-1)


def prepare(args):
    meta, refs = load_reference()
    info = json.loads((args.catalogue/'publication.json').read_text())
    rows = json.loads((args.catalogue/'catalogue.json').read_text())
    require(info['version']==meta['sha256'] and len(rows)==meta['cases'],'Wrong catalogue edition')
    groups, wanted = [], defaultdict(set)
    for a,b,c in controls(rows,refs):
        gear,reply = difference(a,b),difference(b,c)
        tick = point([a,b,c],gear,reply)
        for r in (a,b,c):
            wanted[r['id']].add(tick)
        groups.append([a['id'],b['id'],c['id'],gear,reply,tick])
    require(bool(groups),'No matched reach controls')
    subset = {}
    for i,ticks in wanted.items():
        r = rows[i-1]
        r['pics'] = sorted(ticks)
        subset[i] = r
    return meta['sha256'],subset,groups


def run(args):
    version,rows,groups = prepare(args)
    folder = args.output
    folder.mkdir(parents=True,exist_ok=True)
    book.render(args,folder,list(rows.values()))
    return version,rows,groups


def write_table(path, rows, groups):
    with path.open('w',encoding='utf-8-sig',newline='') as stream:
        table = csv.writer(stream)
        header = ['三方对照','距离','先手','首击','首击地形','目标地形','背景层数','A 与 B 原版首个差异帧',
                  'A 与 B HD 首个差异帧','B 与 C 原版首个差异帧','B 与 C HD 首个差异帧','同帧截图']
        for tag in ('A 射程外','B 射程内收尾','C 反击'):
            header.extend(tag+' · '+k for k in ('镜头','时序','案例','防守装备','开场间距','原版起点','HD 起点',
                                                '原版帧数','HD 播放帧数','原版镜头轨迹','HD 镜头轨迹'))
        table.writerow(header)
        for num,a,b,c,x,y,at in groups:
            r = rows[c]
            t = Shot(*r['t'])
            row = ['R%04d'%num,t.distance,'左' if t.left else '右',book.NAMES[t.weapon],
                   *[book.SCENES[s] for s in r['st']],r['layers']]
            for first,second in ((a,b),(b,c)):
                for source in (0,1):
                    change = book.different(rows[first],rows[second],source)
                    row.append(change if change>=0 else '共同帧一致')
            row.append(at)
            for i in (a,b,c):
                p = rows[i]
                native = p['x'][0]
                hd = p['x'][1] or native
                row.extend(['C%04d'%p['c'],'T%05d'%p['v'],'N%05d'%i,book.NAMES[p['t'][5]],
                            book.gap(p),native[1],hd[1],p['n'],p['p'],compact(native),compact(hd)])
            table.writerow(row)


def publish(folder, version, rows, groups, name):
    needed = defaultdict(set)
    for _,a,b,c,_,_,tick in groups:
        for i in (a,b,c):
            needed[i].add(tick)
    people = {i:dict(rows[i],pics=sorted(ticks)) for i,ticks in needed.items()}
    data = book.package(folder,list(people.values()))
    cases = {}
    for i,r in people.items():
        # No inferred frame timings. Preserve the measured path, hold
        # lengths, event times and actual visible length on each side.
        entry = {k:r[k] for k in ('c','v','t','k','st','n','p','e','layers')}
        entry['gap'] = book.gap(r)
        entry['x'] = r['x'][:2]
        cases[i] = entry
    body = dict(version=version,groups=groups,rows=cases,names=book.NAMES,
                scenes=book.SCENES,types=book.TYPES,marks=book.MARKS)
    source = Path(__file__).with_name('camera_range.html').read_text()
    html = source.replace('__RAW__',book.encode64(zlib.compress(compact(body).encode(),9))).replace('__BASE__',compact(data))
    table = folder/(name+'.csv')
    write_table(table,people,groups)
    target = folder/(name+'.zip')
    size = book.archive(target,html,{table:table.name})
    with ZipFile(target) as z:
        saved = z.read(name+'.html').decode()
        require(saved==html and z.read(table.name)==table.read_bytes(),'Incomplete control archive')
    count = pictures(folder,literal(saved,'BASE'),people,False)
    print(name,len(groups),'trios',len(people),'conditions',count,'paired frames',size,'bytes',flush=True)
    return size


def edition(args):
    version,rows,groups = run(args)
    numbered = [[i,*g] for i,g in enumerate(groups,1)]
    print('CAMERA_RANGE',len(groups),'trios',len({(a,b) for a,b,*_ in groups}),'gear controls',
          len({(b,c) for _,b,c,*_ in groups}),'reply controls',len(rows),'conditions')
    for side,label in ((0,'R'),(1,'L')):
        part = [g for g in numbered if rows[g[3]]['t'][6]==side]
        if part:
            publish(args.output,version,rows,part,'FE4-HD-Camera-Range-'+label)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sources',type=Path)
    parser.add_argument('cache',type=Path)
    parser.add_argument('catalogue',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--godot',default='godot')
    parser.add_argument('--reuse',dest='refresh',action='store_false')
    edition(parser.parse_args())
