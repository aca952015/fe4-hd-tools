"""Create the offline camera catalogue from an audited camera_matrix run.

The first index is movement, the second is timing and the last is a test
condition. Item numbers are annotations, never grouping keys. The browser
gets the full tick sequence and separately labelled real paired stills.
"""
import argparse
import base64
import csv
from collections import defaultdict
from dataclasses import astuple,replace
import hashlib
import io
import json
from pathlib import Path
import zipfile
import zlib

import numpy as np
from PIL import Image
from camera_matrix import (ROOT, HIDDEN, audit, cases_for, compact, changes,
                           field, godot, native, signature, spans, sweeps, tracks)
from camera_survey import Shot, UNARMED, load, catalog

SCENES = '平原 雪原 道路 雪路 沙地 雪沙地 沙漠 密林 山地 雪山 海 雪海 森林 雪林 河流 冰河 城堡 雪城 村落 雪村 桥 神殿'.split()
TYPES = '同框定镜 同框微移 同框推进 画外入镜 反向回镜 多次往返 黑场换景 目标侧续攻 单人居中 双人辅助 目标离场 目标入场'.split()
MARKS = {'A':'命中','M':'回避','B':'必杀','D':'必杀击败','X':'普通击败','Z':'零伤害','W':'大盾','S':'辅助','H':'极值命中'}
NAMES = {int(k):v['name'] for k,v in json.loads((ROOT/'hd_data/battle/weapons.json').read_text()).items()}
NAMES[65535] = '无装备'
NAMES[-1] = '舞蹈'


def group(t, screen, moves):
    if t.support:
        if t.weapon==92 or t.source==0x5e:
            return 8
        if screen[0,0]==HIDDEN:
            return 11
        return 10 if screen[-1,0]==HIDDEN else 9
    if t.distance>2:
        return 7 if len(t.word)>1 else 6
    if not moves:
        return 0
    big = [d for _,_,d,_ in moves if abs(d)>=20]
    if not big:
        return 1
    reversals = sum(1 for a,b in zip(big,big[1:]) if a*b<0)
    if reversals:
        return 4 if reversals==1 else 5
    return 2 if all(0<=x<256 for x in screen[0,:2]) else 3


def anchors(t, obs, orders, moves, black, end):
    times = {0}
    for a,b,d,_ in moves:
        # A short recoil still needs a visible endpoint.
        times.add(b+1)
        if abs(d)>=20:
            times.add((a+b)//2)
    for a,b in black:
        times.update((a-6,(a+b)//2,b+6))
    for tick,event in obs['events']:
        if event=='begin':
            times.add(tick)
        elif event in ('spell','shoot','impact','dodge','heal'):
            times.add(tick+1)  # submitted OBJ list becomes visible
            if event=='dodge':
                times.add(tick+20)
    if t.support:
        times.add(end//2)
        for i in range(1,end):
            if (obs['screen'][i][0]==HIDDEN)!=(obs['screen'][i-1][0]==HIDDEN):
                times.update((i-4,i+2))
    if orders[-1][6]>=0:
        times.add(orders[-1][1]+orders[-1][6]+25)
    times.add(end-1)
    return sorted(t for t in times if 0<=t<end)


def encode_row(i, t, group_names, obs, orders, screen, hd, black, cam, clock, errors):
    n = len(screen)
    moves = sweeps(screen[:,2])
    play = sum(o[7] for o in orders)
    cut = orders[-1][1]+orders[-1][6] if orders[-1][6]>=0 else -1
    pics = anchors(t,obs,orders,moves,black,min(n,play))
    # -1 stays on the performer, 0 opens on the recipient, and a
    # positive tick marks the switch beneath the black field.
    arrival = -1 if t.source_field else 0
    if t.distance>2:
        arrival = int(np.flatnonzero(screen[:,t.left]!=HIDDEN)[0])
    # Share streams only after exact equality is established.
    trajectories = []
    for j in (2,0,1):
        v = changes(screen[:,j])
        w = changes(hd[:,j])
        trajectories.extend((v, w if v!=w else []))
    if t.support and t.weapon==92:
        errors.append('全愈之杖在受控原版中另提交一个重叠的占位对象，HD 只绘制施法者。')
    if any(k=='offscreen_dodge' for _,k in obs['events']):
        errors.append('原版在切景前还发出一次画外回避指令。表中只计入目标入画后的实际回避。')
    if 'H' in t.word:
        errors.append('受控极值试验，固定 99 点计数以测量等候时间，未按正常战斗结算。')
    if t.word=='Z' and n<len(hd):
        errors.append('HD 末尾保留零伤害提示，额外静止 %d 帧。'%(len(hd)-n))
    if cut>=0 and play<len(hd):
        errors.append('击败后 HD 使用定向粒子，在第 %d 帧结束。'% (play-1))
    return dict(id=i,c=cam,v=clock,k=group(t,screen,moves),t=astuple(t),
                g=group_names,st=[field(t,t.origin),field(t,t.ground)],arrival=arrival,n=n,h=len(hd),p=play,
                e=obs['events'],o=[o[1:7] for o in orders],s=moves,b=black,
                u=spans((hd[:,3]>>8)==5),x=trajectories,pics=pics,notes=errors)


def build(args, folder):
    _,cases = cases_for(args.sources)
    kinds,timing = {},{}
    catalog = []
    for t,g,r,orders,screen,hd in tracks(args.prefix,cases,args.cache):
        black = spans(~native(args.cache,t,r).any(axis=(1,2))) if t.distance>=3 else []
        faults = audit(t,r,orders,hd,screen,black)
        if faults:
            raise ValueError(('Unverified entry',t.key,faults))
        key, variation = signature(t,screen,black,r['events'])
        cam = kinds.setdefault(key,len(kinds)+1)
        clock = timing.setdefault(variation,len(timing)+1)
        row = encode_row(len(catalog)+1,t,g,r,orders,screen,hd,black,cam,clock,[])
        row['layers'] = ''.join('1' if closed else '2' for closed in key[5])
        catalog.append(row)
        if len(catalog)%2500==0:
            print('verified',len(catalog),'shots',len(kinds),flush=True)
    print('catalogue',len(catalog),'shots',len(kinds),'timings',len(timing))
    (folder/'catalogue.json').write_text(compact(catalog))
    for n in (1,2,3):
        series = [r for r in catalog if min(r['t'][2],3)==n]
        print(n,len(series),len({r['c'] for r in series}),len({r['v'] for r in series}),
              sum(len(r['pics']) for r in series))
    return catalog


def shortcuts(rows):
    """A few easy-to-find, matched examples. These never affect grouping."""
    choices = [
        ('骑乘施法 · 无反击', 0x13,0x36,1,'A',62,0),
        ('骑乘施法 · 接反击', 0x13,0x36,1,'Aa',62,0),
        ('步行施法 · 无反击', 0x3c,0x36,1,'A',62,0),
        ('步行施法 · 接反击', 0x3c,0x36,1,'Aa',62,0),
        ('大地之剑 · 回镜', 0x80,0x37,2,'Aa',16,0),
        ('雷电之剑 · 回避', 0x80,0x37,2,'Ma',17,0),
        ('投枪 · 回避后反击', 0x02,0x37,2,'Ma',31,0),
        ('投斧 · 返回手中', 0x37,0x36,2,'A',45,1),
        ('弓与投斧 · 六次出手', 0x04,0x37,2,'MmAMaM',49,0),
        ('弓手 · 追击后突击', 0x04,0x37,2,'AmAX',49,0),
        ('风之剑 · 三击收尾', 0xd9,0x36,2,'AAD',18,0),
        ('零伤害 · 紧接反击', 0x0e,0x36,1,'Za',1,0),
        ('大盾 · 施法后换手', 0x3c,0x37,2,'Wa',70,1),
        ('长弩 · 目标侧续攻', 0x5c,0x36,4,'AA',58,0),
        ('暴风雪 · 黑场换景', 0x3c,0x36,4,'A',76,1),
        ('回复之杖 · 辅助', 0x05,0x36,1,'S',88,0),
    ]
    selected = set()
    for n,(label,p,q,d,word,item,left) in enumerate(choices):
        r = next((v for v in rows if tuple(v['t'][:5])==(p,q,d,word,item) and v['t'][6]==left and
                  not v['t'][10] and v['c'] not in selected),None)
        if r:
            selected.add(r['c'])
            r['spot'] = [n,label]


def representatives(rows, key='c'):
    result = {}
    # Retain the first controlled condition for each camera. Bidirectional
    # examples then use matching loadouts whenever both trajectories exist.
    for r in rows:
        if r[key] not in result or 'spot' in r:
            result[r[key]] = r
    return list(result.values())


def export_tables(folder, catalog):
    headers = ['镜头','时序','案例','镜头分类','距离','先手方','出手过程','实际反击','先制','施法或武器','对面装备',
               '出手动作包','目标动作包','先手地形','对面地形','左锚点','右锚点','开场间距','原版镜头起点','HD镜头起点',
               '镜头推移（起帧/止帧/位移/最大步长）','原版全黑区间','HD全黑区间','原版帧数','HD轨迹帧数','HD播放帧数',
               '原版事件','HD分段（起帧/时长/释放/接触/回避/倒下）','原版镜头（帧/X）','HD镜头（帧/X）',
               '镜头位置最大误差','验证条件','补充说明','采集编号','图册分卷','开场地形','切到目标侧的帧','背景层数']
    with (folder/'conditions.csv').open('w',encoding='utf-8-sig',newline='') as f:
        out = csv.writer(f)
        out.writerow(headers)
        for row in catalog:
            t=Shot(*row['t'])
            hits = ' → '.join(('左' if int(t.left)!=int(c.islower()) else '右')+MARKS[c.upper()] for c in t.word)
            rom,hd,left,_,right,_ = row['x']
            a,b = left[1],right[1]
            def pack(v):
                return ' '.join('/'.join(map(str,group)) for group in v)
            def steps(v):
                return pack(zip(v[::2],v[1::2]))
            out.writerow(['C%04d'%row['c'],'T%05d'%row['v'],'N%05d'%row['id'],TYPES[row['k']],t.distance,
                          '左' if t.left else '右',hits,'有' if t.word!=t.word.upper() else '无',
                          '有' if t.vantage else '无',NAMES[-1 if t.source==0x5e else t.weapon],
                          '—' if t.source==0x5e or t.weapon==92 else NAMES[65535 if t.distance==1 and t.target in UNARMED else t.other],
                          'M%02X'%(t.source&127),'M%02X'%(t.target&127),
                          *[SCENES[n] for n in row['st']],a if a!=HIDDEN else '隐藏',b if b!=HIDDEN else '隐藏',
                          b-a if HIDDEN not in (a,b) and t.weapon!=92 else '—',rom[1],(hd or rom)[1],
                          pack(row['s']),pack(row['b']),pack(row['u']),row['n'],row['h'],row['p'],
                          pack(row['e']),pack(row['o']),steps(rom),steps(hd or rom),0 if not hd else '检查差异',
                          ','.join(row['g']),''.join(row['notes']),t.key,row['vol'],
                          SCENES[row['st'][int(row['arrival']==0)]],row['arrival'] if row['arrival']>0 else '—',
                          ' → '.join(row['layers'])])
    headings = ['镜头','镜头分类','距离','先手方','代表案例','时序数','实测条件数','原版起点','HD起点','原版终点',
                'HD终点','原版全黑','HD全黑','武器或法术（仅列实例）','图册分卷']
    grouped = defaultdict(list)
    for r in catalog:
        grouped[r['c']].append(r)
    with (folder/'shots.csv').open('w',encoding='utf-8-sig',newline='') as f:
        out = csv.writer(f)
        out.writerow(headings)
        for i,series in grouped.items():
            r=next((v for v in series if 'spot' in v),series[0])
            rom,other=r['x'][:2]
            hd=other or rom
            items=sorted({NAMES[-1 if v['t'][0]==0x5e else v['t'][4]] for v in series})
            out.writerow(['C%04d'%i,TYPES[r['k']],'、'.join(map(str,sorted({v['t'][2] for v in series}))),
                          '左' if r['t'][6] else '右','N%05d'%r['id'],len({v['v'] for v in series}),len(series),
                          rom[1],hd[1],rom[-1],hd[-1],compact(r['b']),compact(r['u']),'、'.join(items),r['vol']])


def render(args, folder, rows, project=ROOT):
    roles,_ = catalog(args.sources)
    images = folder/'images'
    images.mkdir(exist_ok=True)
    batch, frames = [],0

    def flush():
        prefix = folder/'stills'
        spec = []
        for row in batch:
            trial = Shot(*row['t'])
            spec.append([trial.key,row['t'],trial.actors(roles),[i for i in row['pics'] if i<row['p']]])
        manifest = prefix.with_suffix('.json')
        manifest.write_text(compact(spec))
        godot(manifest,prefix,True,args.godot,project)
        rgb = prefix.with_suffix('.rgb')
        if rgb.stat().st_size!=sum(len(v[3]) for v in spec)*512*224*3:
            raise ValueError('Missing HD screenshots')
        hd = np.memmap(rgb,mode='r',dtype='uint8').reshape(-1,224,512,3)
        start = 0
        for row in batch:
            trial = Shot(*row['t'])
            ref = native(args.cache,trial,load(args.cache,trial))
            ids = row['pics']
            # A complete replay can end earlier on one side. Leave the
            # unused half blank and let the reader mark that side as ended.
            original = [i for i in ids if i<row['n']]
            count = sum(i<row['p'] for i in ids)
            sheet = np.zeros((len(ids),112,512),dtype='<u2')
            sheet[:len(original),:,:256] = ref[original]
            for k in range(count):
                # Preserve the full original half. Downsample only the HD
                # half, rendered at exactly twice the original size.
                reduced = Image.fromarray(hd[start+k]).resize((256,112),Image.Resampling.BOX)
                pixels = np.asarray(reduced,dtype='uint16')
                sheet[k,:,256:] = ((pixels[:,:,0]>>3)<<11 | (pixels[:,:,1]>>2)<<5 | (pixels[:,:,2]>>3))
            start += count
            # Cache actual photo pairs by inputs and requested frame numbers.
            # No fabricated intermediate images or game frames in the repo.
            f = images/(trial.stem+'.pairs')
            tmp = f.with_suffix('.tmp')
            tmp.write_bytes(compact(ids).encode()+b'\n'+zlib.compress(sheet.tobytes(),1))
            tmp.replace(f)
        del hd
        rgb.unlink()
        print('Rendered',len(batch),'shots',frames,'paired frames',flush=True)

    for r in rows:
        f = images/(Shot(*r['t']).stem+'.pairs')
        if f.exists() and not getattr(args,'refresh',False):
            with f.open('rb') as stream:
                if json.loads(stream.readline())==r['pics']:
                    continue
        batch.append(r)
        frames+=len(r['pics'])
        if frames>=3000:
            flush()
            batch,frames = [],0
    if batch:
        flush()


def photos(folder, row, ticks):
    path = folder/'images'/(Shot(*row['t']).stem+'.pairs')
    key,raw = path.read_bytes().split(b'\n',1)
    ids = json.loads(key)
    result = np.frombuffer(zlib.decompress(raw),'<u2').reshape(len(ids),112,512)
    if ticks==ids:
        return result
    indices = {t:i for i,t in enumerate(ids)}
    return result[[indices[t] for t in ticks]]


def encode64(data):
    return base64.b64encode(data).decode('ascii')


def rgb565(pixels):
    return np.stack([(pixels>>11)*255//31,((pixels>>5)&63)*255//63,
                     (pixels&31)*255//31],axis=-1).astype('uint8')


class Pictures:
    """Deduplicate complete frames first, then shared 8x8 cells. The viewer
    repaints the original order into a 512x112 canvas on request."""
    size = 8
    width = 2048

    def __init__(self):
        self.frames = {}
        self.tiles = {}
        self.sheet = bytearray()
        self.index = bytearray()

    def add(self,pair):
        code = hashlib.sha256(pair.tobytes()).digest()
        if code in self.frames:
            return self.frames[code]
        b = self.size
        blocks = pair.reshape(112//b,b,512//b,b).transpose(0,2,1,3).reshape(-1,b*b)
        index = []
        for block in blocks:
            tile = block.tobytes()
            idx = self.tiles.get(tile)
            if idx is None:
                idx = len(self.tiles)
                self.tiles[tile] = idx
                self.sheet.extend(tile)
            index.append(idx)
        if len(self.tiles)>=1<<24:
            raise ValueError('Split the photo volume')
        self.index.extend(np.asarray(index,'<u4').view('uint8').reshape(-1,4)[:,:3].tobytes())
        pos = len(self.frames)
        self.frames[code] = pos
        return pos

    def pack(self):
        b = self.size
        w = self.width
        tex = []
        capacity = w*w*2
        for start in range(0,len(self.sheet),capacity):
            raw = np.frombuffer(self.sheet,'<u2',count=min(capacity,len(self.sheet)-start)//2,offset=start)
            h = ((len(raw)+w*b-1)//(w*b))*b
            pixels = np.pad(raw,(0,w*h-len(raw))).reshape(h//b,w//b,b,b).transpose(0,2,1,3).reshape(h,w)
            out = io.BytesIO()
            Image.fromarray(rgb565(pixels)).save(out,'WEBP',lossless=True,quality=40,method=3)
            tex.append(encode64(out.getvalue()))
        return dict(size=b,width=w,tiles=len(self.tiles),count=len(self.frames),tex=tex,
                    map=encode64(zlib.compress(self.index,8)))


def package(folder, reps, highlights=None):
    atlas = Pictures()
    frames = {}
    for row in reps:
        ticks = row['pics'] if highlights is None or row['c'] in highlights else [0]
        ids = [atlas.add(pair) for pair in photos(folder,row,ticks)]
        frames[row['id']] = [ticks,ids]
    data = atlas.pack()
    data['cases'] = frames
    print('pictures',len(reps),len(atlas.frames),len(atlas.tiles),
          'bytes',len(data['map'])*3//4+sum(len(t)*3//4 for t in data['tex']),flush=True)
    return data


def delta(stream):
    """Keep dwell time and every sub-tile movement, including direction."""
    return stream[:2]+[b-a for a,b in zip(stream,stream[2:])]


def document(title, rows, pictures, about, number, version):
    template = Path(__file__).with_name('camera_book.html').read_text()
    meta = dict(title=title,names=NAMES,marks=MARKS,stages=SCENES,types=TYPES,
                about=about,part=number,version=version)
    # The paired case in the overview can occur in a different photo volume.
    compact_rows = [{**{k:v for k,v in row.items() if k not in ('pics','g','x')},
                     'x':[delta(s) for s in row['x']]} for row in rows]
    raw = zlib.compress(compact(compact_rows).encode(),8)
    return (template.replace('__META__',compact(meta)).replace('__RAW__',encode64(raw))
            .replace('__PIX__',compact(pictures)))


def archive(target, html, others=None):
    with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        if html:
            z.writestr(target.stem+'.html',html)
        for source,name in (others or {}).items():
            z.write(source,name)
    return target.stat().st_size


def gap(row):
    return row['x'][4][1]-row['x'][2][1]


def different(a, b, hd):
    """Earliest differing camera tick in two cases, while both still play."""
    def line(r):
        s = (r['x'][hd] or r['x'][0])
        return np.repeat(s[1::2], np.diff([*s[::2],r['h' if hd else 'n']]))
    end = min(a['p'],a['n'],b['p'],b['n'])
    changes = np.flatnonzero(line(a)[:end]!=line(b)[:end])
    return int(changes[0]) if changes.size else -1


def comparisons(folder, rows, strict=True):
    by_trial = {Shot(*r['t']):r for r in rows}
    by_id = {r['id']:r for r in rows}
    pairs = 0
    with (folder/'counter.csv').open('w',encoding='utf-8-sig',newline='') as f:
        out = csv.writer(f)
        out.writerow(['至首击为止','有反击的交锋','首击镜头','交锋镜头','距离','先手方','出手过程',
                      '首击开场间距','交锋开场间距','原版镜头首个差异帧','HD镜头首个差异帧',
                      '原版首击起点','原版交锋起点','HD首击起点','HD交锋起点','首击分卷','交锋分卷'])
        for t,row in by_trial.items():
            if t.word==t.word.upper():
                continue
            stop = by_trial.get(replace(t,word=t.word[0]))
            if not strict and not stop:
                continue
            if not stop:
                raise ValueError('Missing terminal control '+t.key)
            pairs += 1
            def origin(r):
                return (r['x'][1] or r['x'][0])[1]
            first = [different(row,stop,j) for j in range(2)]
            if first[0]!=first[1]:
                raise ValueError('Inconsistent branching time '+t.key)
            row['alt'] = [stop['id'],first[0]]
            # A single reply is the clearest contrast. Other complete
            # exchanges are still linked back to their control.
            if 'alt' not in stop or len(t.word)<len(by_id[stop['alt'][0]]['t'][3]):
                stop['alt'] = [row['id'],first[0]]
            out.writerow(['N%05d'%stop['id'],'N%05d'%row['id'],'C%04d'%stop['c'],'C%04d'%row['c'],
                          t.distance,'左' if t.left else '右',t.word,gap(stop),gap(row),
                          *[v if v>=0 else '共同帧一致' for v in first],
                          stop['x'][0][1],row['x'][0][1],origin(stop),origin(row),stop['vol'],row['vol']])
    return pairs


def publish(folder, rows, version, limit=9_880_000):
    dest = folder/'books'
    dest.mkdir(exist_ok=True)
    by_shot = defaultdict(list)
    sections = defaultdict(list)
    for r in rows:
        by_shot[r['c']].append(r)
    for leader in representatives(rows):
        t = Shot(*leader['t'])
        # Group auxiliary shots together. They use only the right slot.
        key = (0 if t.support else min(t.distance,3), t.left)
        sections[key].append(leader)
    headings = ['杖与舞蹈','一格','两格','三至十格']
    volumes = []
    assigned = set()
    def emit_batch(reps, name):
        # Split using the actual compressed size. Repeated backgrounds
        # deduplicate very differently from full-screen spell flashes.
        while reps:
            # Size candidates by keyframe count, carrying any remainder
            # into the next volume. Avoid tiny tails at batch boundaries.
            count = 0
            estimate = 0
            for r in reps:
                count += 1
                estimate += len(r['pics'])
                if estimate>=5800:
                    break
            index = len(volumes)+1
            label = '%02d'%index
            target = dest/('FE4-HD-Camera-'+label+'.zip')
            while True:
                part = reps[:count]
                group = [r for rep in part for r in by_shot[rep['c']]]
                for r in group:
                    r['vol'] = label
                images = package(folder,part)
                about = '分册 '+label+'　·　'+name+'　·　每个镜头配一组原版与 HD 关键帧。所有时序均可逐帧查询。'
                html = document(label+' · '+name,group,images,about,index,version)
                size = archive(target,html)
                if size<=limit:
                    break
                target.unlink()
                if count==1:
                    raise ValueError('One shot exceeds the volume limit')
                if count==len(reps) and size<limit*1.4:
                    count = max(1,count//2)
                else:
                    count = max(1, min(count-1, int(count*limit/size*.93)))
            if any(r['c'] in assigned for r in part):
                raise ValueError('Duplicate camera assignment')
            assigned.update(r['c'] for r in part)
            total = sum(len(r['pics']) for r in part)
            volumes.append(dict(file=target.name,bytes=size,label=name,
                                shots=count,conditions=len(group),images=total))
            print(target.name,name,'shots',count,'conditions',len(group),'keyframes',total,size,flush=True)
            reps = reps[count:]
    for distance,side in sorted(sections,key=lambda k:(k[0] or 4,k[1])):
        name = headings[distance]+(' · '+('左' if side else '右')+'先手' if distance else '')
        emit_batch(sections[distance,side],name)
    if assigned!=set(by_shot):
        raise ValueError('Incomplete photo volumes')
    pairs = comparisons(folder,rows)
    export_tables(folder,rows)
    with (folder/'volumes.csv').open('w',encoding='utf-8-sig',newline='') as f:
        out = csv.writer(f)
        out.writerow(['图册分卷','主题','镜头数','条件数','配对截图数','压缩大小'])
        for v in volumes:
            out.writerow([v[k] for k in ('file','label','shots','conditions','images','bytes')])
    tables = {folder/(s+'.csv'):s+'.csv' for s in ('shots','conditions','counter','volumes')}
    index = dest/'FE4-HD-Camera-00.zip'
    leaders = representatives(rows)
    picks = {}
    for r in leaders:
        t = Shot(*r['t'])
        k = (r['k'],min(t.distance,3),t.left)
        picks.setdefault(k,r['c'])
    about = '总册　·　共 %d 个关键帧分册，%s 组有无反击对照。数据来自同一套实测。'%(
        len(volumes),format(pairs,','))
    focus = {r['c'] for r in leaders if 'spot' in r}
    # Preserve the keyframes of the example menu before spending space
    # on the CSV export. The latter can be opened independently.
    table = dest/'FE4-HD-Camera-CSV.zip'
    table.unlink(missing_ok=True)
    for keep in (set(picks.values())|focus,focus,set()):
        pix = package(folder,leaders,keep)
        master = document('总册',rows,pix,about,0,version)
        size = archive(index,master)
        if size>limit:
            continue
        size = archive(index,master,tables)
        if size>limit:
            if archive(table,None,tables)>limit:
                raise ValueError('CSV volume too large')
            size = archive(index,master)
        break
    else:
        raise ValueError('Overview exceeds the archive limit')
    report = dict(version=version,shots=len(leaders),cases=len(rows),pairs=pairs,
                  keyframes=sum(v['images'] for v in volumes),volumes=volumes,
                  overview=size,highlights=len(keep),separate_tables=table.exists())
    (folder/'publication.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
    print(index.name,size,len(leaders),'shots',len(rows),'cases',pairs,'pairs',len(volumes),'volumes')


def main(args):
    folder = args.output
    folder.mkdir(exist_ok=True,parents=True)
    report = json.loads(args.prefix.with_suffix('.report.json').read_text())
    if report['failed'] or report['cases']!=len(cases_for(args.sources)[1]):
        raise ValueError('Run the complete camera matrix first')
    version = report['sha256']
    receipt = folder/'review.txt'
    if args.reuse:
        if receipt.read_text().strip()!=version:
            raise ValueError('Cache belongs to a different camera matrix')
        rows = json.loads((folder/'catalogue.json').read_text())
    else:
        rows = build(args,folder)
    if len(rows)!=report['cases'] or len(representatives(rows))!=report['shots']:
        raise ValueError('Mismatched catalogue')
    shortcuts(rows)
    print('Rendering',report['shots'],'paired examples',flush=True)
    args.refresh = not args.reuse
    render(args,folder,representatives(rows))
    receipt.write_text(version+'\n')
    publish(folder,rows,version)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sources',type=Path)
    parser.add_argument('cache',type=Path)
    parser.add_argument('prefix',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--godot',default='godot')
    parser.add_argument('--reuse',action='store_true',help='Repack an existing, unchanged render')
    main(parser.parse_args())
