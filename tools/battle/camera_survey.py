"""Compare camera decisions, independent of character names or weapon IDs.

Work in physical screen order. The original is a controlled battle on the
supplied cartridge, not the Godot reference renderer. The optional local
cache includes the visible 256 x 112 field, no HUD, audio or emulator state.
"""
import argparse
import ctypes as C
from dataclasses import dataclass, astuple, replace
import hashlib
import itertools
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import time
import zlib

from capture import (catalog, flags, possible, case_id, DISTANT, MAGIC, STAFF,
                     DANCE, SPELLS, BOWS, RESULT, NO_SIEGE_MISS_END, UNARMED)
from capture_magic import BLADES
from build_motion import EXCHANGE_SETS, ROOT
from replay import Replay, build_observer
from verify_terrain import ATTACK, BALLISTAS

# Distinct physical starting gaps. The magic user may borrow one of these
# from the opponent at one tile. M13 and the other three caster packages
# have their own 234 and 160 column spacings when no melee reply follows.
NEAR = (0x24, 0x36, 0x21, 0x0e, 0x18, 0x00)
CLOSE = (*NEAR, 0x3c, 0x13)
FAR = (0x04, 0x02, 0x37, 0x80, 0x3c, 0x13)
HIDDEN = -1000
STILL = bytes(256*112*2)
# X = an ordinary lethal blow, Z = zero damage, W = Pavise.
EXTRA = dict(X=0x310, Z=0, W=0, H=99<<8)
COMMANDS = {**RESULT, **EXTRA}


@dataclass(frozen=True)
class Shot:
    source: int
    target: int
    distance: int
    word: str
    weapon: int
    other: int
    left: int
    origin: int = 25
    ground: int = 25
    chapter: int = 0
    vantage: int = 0

    @property
    def key(self):
        return "%02x%02x-%d-%s-%d-%d-%d-%d-%d-%d-%d" % astuple(self)

    @property
    def stem(self):
        # "Aa" means the enemy replies, "AA" means the attacker follows
        # up. Keep them distinct even on a case-insensitive filesystem.
        return self.key.replace("-"+self.word+"-", "-"+self.word.encode("ascii").hex()+"-")

    @property
    def pair(self):
        return case_id(self.source, self.target, min(3, self.distance))

    @property
    def order(self):
        return self.word.translate(str.maketrans("XZWHxzwh","AAAAaaaa"))

    @property
    def support(self):
        return self.source in STAFF or self.source == DANCE

    @property
    def source_field(self):
        # Fortify and Dance never open on the scratch recipient.
        if self.support:
            return self.weapon==92 or self.source==DANCE
        return bool(self.vantage)

    def actors(self, roles):
        a = (*roles[self.source][1][:3], self.weapon)
        b = (*roles[self.target][1][:3], self.other)
        if self.distance == 1 and self.target in UNARMED:
            b = UNARMED[self.target]
        elif self.target==0x3c and self.other==65535:
            # Passive, unequipped mage used in the campaign inventory.
            b = (10,52,0,65535)
        return a,b

    def prepare(self, game, roles):
        a,b = self.actors(roles)
        log = []
        for c in self.word:
            if c.upper() == 'W':
                log.append(0x02fe)
            if self.support:
                log.append(0x302)
            else:
                pack = self.target if c.islower() else self.source
                log.append(COMMANDS[c.upper()] | flags(pack, self.distance) | int(self.left != c.islower()))
        terrain = self.origin, self.ground
        maximum = 99 if self.word.startswith('H') else None
        game.prepare(*((b,a) if self.left else (a,b)), self.distance, log,
                     self.source==DANCE, 8 if self.source in STAFF else (None if self.left else maximum),
                     maximum if self.left else None,
                     terrain=terrain[::-1] if self.left else terrain,
                     left_initiator=bool(self.left != self.vantage), chapter=self.chapter)


def scenarios(roles):
    """Span camera transitions. A return to either actor becomes the next
    opening, so arbitrary chains need no arbitrary turn-count limit here.
    Keep complete multi-strike checks to catch cumulative displacement.
    """
    cases = {}
    def add(group, p, q, n, words, item=None, other=None, **kwargs):
        a = roles[p][1][3] if item is None else item
        b = roles[q][1][3] if other is None else other
        for word in words.split():
            if word!='S' and any(c.islower() for c in word) and not possible(roles,q,n):
                raise ValueError((p,q,n,word))
            for left in ((0,) if word=='S' else (0,1)):
                trial = Shot(p,q,n,word,a,b,left,**kwargs)
                cases.setdefault(trial,[]).append(group)

    # All native poses on entry. Separate the impact, the end of the
    # exchange, the transition to the other actor and the return to self.
    for n, q in ((1,0x36),(2,0x37)):
        for p in sorted(roles):
            if not possible(roles,p,n):
                continue
            add('opening',p,0x36,n,'A M B D X Z W AA MA')
            add('reply',p,q,n,'Aa Ma Am Mm AaA Aaa AAa')
        # All ordered pairs of camera spacings, including centre-to-edge,
        # edge-to-centre, and edge-to-edge. The throwing axe loops back
        # to its thrower before asking which actor comes next.
        packs = CLOSE if n==1 else FAR
        for p,q in itertools.product(packs,repeat=2):
            add('handoff',p,q,n,'Aa Ma AaA')
        for p in packs:
            add('follow',p,0x36 if n==1 else 0x37,n,'AAA MMA Aam Ama Maa MmA Mma AaAa AB AaB Ad')
            add('vantage',p,0x36 if n==1 else 0x37,n,'Aa Ma',origin=3,ground=4,vantage=1)
    for p in MAGIC:
        for i in SPELLS:
            for n in (1,2):
                add('spell',p,0x36,n,'A M AA',item=i)
            add('spell',p,0x37,2,'Aa Ma',item=i)
            for q in NEAR:
                add('near_reply',p,q,1,'Aa Ma',item=i)
    for p in BLADES:
        for i in range(15,20):
            add('sword',p,0x36,2,'A M AA',item=i)
            add('sword',p,0x37,2,'Aa Ma',item=i)
    # Distinguish cast, catch, reverse drain, target-only and scroll
    # speeds even with a different kind of counter on the same screen.
    movers = ((0x04,49),(0x02,31),(0x37,45),(0x13,62),(0x3c,72),(0x13,78),
              (0x13,77),(0x80,15),(0x80,16),(0x80,17),(0x80,18),(0x80,19))
    for (p,i),(q,j) in itertools.product(movers,repeat=2):
        add('reverse',p,q,2,'Aa Ma',item=i,other=j)
    # Same weapon class at each legal siege distance, including the four
    # spell-specific blackout patterns and a repeated target-side shot.
    for i in (*BALLISTAS,*DISTANT):
        p = 0x5c if i in BALLISTAS else 0x3c
        for n in range(3,11):
            add('distance',p,0x36,n,'A',item=i)
        add('siege',p,0x36,4,'M B D X Z W AA MA',item=i)
        for caster in (BOWS if i in BALLISTAS else MAGIC):
            if i in BALLISTAS and caster!=0x5c and i!=58:
                continue
            add('siege',caster,0x36,4,'A B AA' if caster in NO_SIEGE_MISS_END else 'A M AA',item=i)
    for p in STAFF:
        for item in range(88,103):
            add('staff',p,0x36,1,'S',item=item)
    add('dance',DANCE,0x36,1,'S',item=13)
    for p,q,n,word in [(4,0x37,2,'MmAMaM'),(0x37,4,2,'MmAMaM'),
                        (0x0e,0x36,1,'AaAaA'),(0x21,0x36,1,'AAAAA'),
                        (0x36,0x13,1,'Aaa'),(0x37,0x80,2,'MaA'),
                        (0x04,0x37,2,'MMA'),(0x04,0x36,2,'MMA')]:
        add('chain',p,q,n,word)
    # The viewer also exposes these three complete multistrike sequences.
    # Use the infantry spell-blade motion that drives the extended caster.
    add('demonstration',0xd9,0x36,2,'AAD',item=18)
    add('demonstration',0xa0,0x36,2,'AAA',item=18)
    add('demonstration',0x04,0x37,2,'AmAA AmAX')
    add('demonstration',0x04,0x37,2,'AmAX',origin=18,ground=3)
    # A stage can change the vblank of a spell, suppress the far plane or
    # change the duration of the transition itself. Repeat both directions
    # of the 176 terrain probes with the camera and both actors attached.
    spec = Path(__file__).resolve().parents[2]/"validation/battle/terrain.json"
    banks = json.loads(spec.read_text())
    seen = set()
    for chapter, key in ((0, "normal"), (4, "winter")):
        bank = banks[key]
        for stage in sorted(set(bank) - seen):
            ground = 3 if stage == bank[3] else bank.index(stage)
            # Fortify and Dance use the caster's ground. Reverse the two
            # fields for targeted staves and sample each terrain clock.
            for caster in STAFF:
                for item in range(88,103):
                    a,b = (ground,3) if item==92 else (3,ground)
                    add('assistance',caster,0x36,1,'S',item=item,origin=a,ground=b,chapter=chapter)
            add('assistance',DANCE,0x36,1,'S',item=13,origin=ground,ground=3,chapter=chapter)
            for p,item in ((4,49),(0x13,62),(0x80,16)):
                add('plane',p,0x36,2,'A',item=item,origin=3,ground=ground,chapter=chapter)
            for item, a, b in ([(i,ground,3) for i in DISTANT] +
                               [(58,3,ground),(71,3,ground),(76,3,ground),(76,4,ground)]):
                add('cut',0x5c if item==58 else 0x3c,0x36,4,'A',item=item,
                    origin=a,ground=b,chapter=chapter)
        seen.update(bank)
    # A single chapter never mixes winter-only with summer-only stages.
    # Once an origin and a destination are chosen, distance 3 through 10
    # and the four ballista variants use the same controller. The other
    # trials above verify that independently in both directions.
    pairs = set()
    for chapter, key in ((0, "normal"), (4, "winter")):
        bank = banks[key]
        for a,b in itertools.product(sorted(set(bank)), repeat=2):
            if (a,b) in pairs:
                continue
            pairs.add((a,b))
            origin = 3 if a==bank[3] else bank.index(a)
            target = 3 if b==bank[3] else bank.index(b)
            for item in (58, *DISTANT):
                add('stages',0x5c if item==58 else 0x3c,0x36,4,'A',item=item,
                    origin=origin,ground=target,chapter=chapter)
            for caster in MAGIC:
                if caster != 0x3c:
                    for item in DISTANT:
                        add('casters',caster,0x36,4,'A',item=item,
                            origin=origin,ground=target,chapter=chapter)
                # Fenrir can finish a dodge on a different VBlank from a
                # hit, even when the cut and the first reaction coincide.
                add('siege_recovery',caster,0x36,4,'M',item=82,
                    origin=origin,ground=target,chapter=chapter)
            # The second Blizzard can start a tick later after a plain
            # than after a forest, even with the same castle in view.
            add('siege_recovery',0x2a,0x36,4,'AA',item=76,
                origin=origin,ground=target,chapter=chapter)
    # Include the full exchange inventory from both rulesets, particularly
    # paths where several handoffs precede a critical or final dodge.
    for name in EXCHANGE_SETS:
        for key in json.loads((ROOT/f"validation/battle/{name}.json").read_text()):
            pair,a,b,word = key.split('_')
            p,q,n = int(pair[:2],16),int(pair[2:4],16),int(pair[4])
            second = int(b) or (65535 if q==0x3c else None)
            add('campaign',p,q,n,word,item=int(a) or None,other=second)
    # Reactions can change the contact clock before the reply. Include
    # both shield and zero damage, plus the upper-bound HP counter as a
    # synthetic timing probe. H is not a claim about a legal damage roll.
    for n, packs, q in ((1,CLOSE,0x36),(2,FAR,0x37)):
        for p in packs:
            add('reaction',p,q,n,'Wa Za')
    for p,q,item in ((0x2a,0x21,75),(0x3c,0x00,65)):
        add('reaction',p,q,1,'Wa Za Ha',item=item)
    add('reaction',0x3c,0x37,2,'Wa Za',item=70)
    # The same Earth Sword can gain or lose a frame depending on
    # who acts after the strike. Exercise both counts and shield response.
    add('reaction',0xb9,0x36,2,'HA ZA WA',item=16)
    add('reaction',0xba,0x37,2,'Ha Za Wa',item=16)
    # Confirm the field selector with the source and recipient swapped,
    # independently of the clock table above.
    for p,i in [(5,i) for i in range(88,103)]+[(DANCE,13)]:
        for a,b in itertools.product((3,4),repeat=2):
            add('support_side',p,0x36,1,'S',item=i,origin=a,ground=b)
    # The target can stay on screen for a second siege attack. Exercise
    # every blackout length and both layer choices on either side of a
    # cut. Numbers here are normal-chapter terrain cells, not artwork IDs.
    for t in tuple(cases):
        if t.distance<3 or t.word=='A' or t.origin!=25 or t.ground!=25:
            continue
        starts = (3,25,11,4,1,23) if t.weapon==71 else (3,4)
        ends = (3,14,4,9) if t.weapon==76 else (3,4)
        for a,b in itertools.product(starts,ends):
            cases.setdefault(replace(t,origin=a,ground=b),[]).append('cut_forms')
    # A scrolling horizon and a single rigid background are different
    # shots, even when the actors start at identical screen coordinates.
    for t in tuple(cases):
        if t.distance<=2 and not t.support and t.origin==t.ground==25:
            cases.setdefault(replace(t,ground=4),[]).append('one_plane')
        elif t.vantage and (t.origin,t.ground)==(3,4):
            cases.setdefault(replace(t,origin=4,ground=3),[]).append('one_plane')
    # Pair every counter opening with a terminal first attack, keeping
    # loadouts, initiative, hit / dodge and terrain identical. This is
    # a controlled comparison of the command list, not an inference of
    # a character's legal range from a missing reply.
    for t in tuple(cases):
        if t.word!=t.word.upper():
            first = cases.setdefault(replace(t,word=t.word[0]),[])
            if 'one_plane' in cases[t] and 'one_plane' not in first:
                first.append('one_plane')
            if 'stop' not in first:
                first.append('stop')
    # Toggle initiative alone, without interchanging either physical slot.
    # Non-draining spells can also cross a VBlank on long casts.
    for t in tuple(cases):
        if (t.distance<=2 and not t.support and (t.source in MAGIC or t.source>=128
                or t.target in MAGIC or t.target>=128)
                and t.origin==t.ground==25 and not t.vantage):
            cases.setdefault(replace(t,vantage=1),[]).append('initiative')
    return cases


def control_cases(roles):
    """Short exchanges and the three-way counter controls, in stable order.

    A prefix is another complete battle. Truncating a longer track would
    keep the pan that prepares the next attack and mask premature movement.
    """
    examples = (
        (0x37, 0x02, 2, 'AA'),   # catch and throw again
        (0x3c, 0x04, 2, 'Am'),   # dodge a countershot
        (0x3c, 0x3c, 1, 'Am'),   # stop after the missed spell
        (0x13, 0x0e, 1, 'AMa'),  # second cast misses, melee reply
        (0x3c, 0x80, 2, 'MaM'),  # spell sword counter between misses
        (0x3c, 0x37, 2, 'MAM'),  # repeated dodges with the same caster
    )
    cases = {Shot(p,q,n,word[:end],roles[p][1][3],roles[q][1][3],left): ['chains']
             for p,q,n,word in examples for end in range(1,len(word)+1) for left in (0,1)}

    # Keep the same actors, terrain, initiating weapon and first result.
    # A cannot reply. B has the range but stops. C actually counters.
    replies = (
        (0x3c, 0x36, 0x37, 74, 1, 'Aa', 4),   # Tornado
        (0x3c, 0x0e, 0x10, 68, 0, 'Ad', 4),   # Elthunder, right first
        (0x3c, 0x0e, 0x10, 68, 1, 'Ad', 4),   # Elthunder, left first
        (0x03, 0x36, 0x37, 45, 1, 'Aa', 25),  # returning axe
        (0x80, 0x36, 0x37, 16, 0, 'Aa', 25),  # draining sword
        (0x80, 0x36, 0x37, 17, 1, 'Ma', 25),  # missed sword spell
    )
    for p,short,long,weapon,left,word,ground in replies:
        for q,order in ((short,word[0]), (long,word[0]), (long,word)):
            trial = Shot(p,q,2,order,weapon,roles[q][1][3],left,ground=ground)
            cases[trial] = ['counter']
    return cases


class Video:
    def __init__(self, game):
        self.visible = None
        self.callback = C.CFUNCTYPE(None,C.c_void_p,C.c_uint,C.c_uint,C.c_size_t)(self.frame)
        game.lib.retro_set_video_refresh(self.callback)

    def frame(self, pixels, width, height, pitch):
        if not pixels or (width,height)!=(256,224) or pitch<512:
            self.visible = None
            return
        raw = C.string_at(pixels+16*pitch,112*pitch)
        self.visible = raw if pitch==512 else b''.join(raw[i:i+512] for i in range(0,len(raw),pitch))


def sample(game, video, roles, trial):
    trial.prepare(game,roles)
    events = []
    coords = []
    fields = bytearray()
    assistance = []
    healed = False
    last = [None,None]
    for _ in range(len(trial.word)*1500+500):
        row, markers = game.sample()
        tick = len(coords)
        if trial.support:
            if ('go',0,1 if trial.source==DANCE else 5) in markers and not events:
                events.append([tick,'begin'])
        elif any(k in ATTACK for k,_,_ in markers):
            events.append([tick,'begin'])
        if not events:
            continue
        for k,slot,arg in markers:
            if k in ('shoot','spell','dodge','impact'):
                events.append([tick,k])
            if k=='effect' and slot in (42,45,54) and not arg:
                events.append([tick,{42:'end',45:'fall',54:'flash'}[slot]])
        if not trial.support and trial.distance<=2:
            for j in range(2):
                last[j] = row[j] or last[j]
                row[j] = last[j]
        if trial.source==DANCE:
            row[1] = None
        if trial.support:
            if not healed and trial.source in STAFF and game.word(0xd67,1)==11:
                events.append([tick,'heal'])
                healed = True
            if not markers and not any(row) and coords:
                coords.append(coords[-1])
                if video:
                    fields.extend(video.visible)
                continue
            poses = row[:2]
            if not assistance or poses!=assistance[-1][1]:
                assistance.append([tick,poses])
        coords.append([row[slot][1] if row[slot] else HIDDEN for slot in (1,0)] + [game.camera()])
        if video:
            if video.visible is None:
                raise ValueError("Video field not available")
            fields.extend(video.visible)
        if ('effect',42,0) in markers:
            break
    else:
        raise ValueError(("missing settle",trial.key,events))
    if sum(e=='begin' for _,e in events)!=len(trial.word):
        raise ValueError(("command count",trial.key,events))
    actors=trial.actors(roles)
    result = dict(case=astuple(trial),roles=actors,events=events,screen=coords,
                  pixels=hashlib.sha256(fields).hexdigest() if fields else None)
    if trial.support:
        result['assistance'] = assistance
    return result,fields


def save(directory,trial,row,fields):
    if fields:
        import zstandard
        (directory/(trial.stem+'.zst')).write_bytes(zstandard.ZstdCompressor(level=3).compress(fields))
    data = zlib.compress(json.dumps(row,separators=(',',':')).encode())
    temp = directory/(trial.stem+'.tmp')
    temp.write_bytes(data)
    temp.replace(directory/(trial.stem+'.obs'))


def load(directory,trial):
    row = json.loads(zlib.decompress((directory/(trial.stem+'.obs')).read_bytes()))
    if tuple(row['case']) != astuple(trial):
        raise ValueError("Inconsistent camera cache "+trial.key)
    if trial.distance>2 and 'M' in trial.word:
        # The extended archer may request a dodge before the target
        # exists on screen, then dispatch it again after the blackout.
        # Keep both observations, but label the hidden request explicitly.
        for event in row['events']:
            tick,kind = event
            if kind=='dodge' and row['screen'][tick][trial.left]==HIDDEN:
                event[1] = 'offscreen_dodge'
        if sum(k=='dodge' for t,k in row['events'])!=trial.word.count('M'):
            raise ValueError(('Missing visible dodge',trial.key))
    if trial.support:
        # M1B repeatedly polls the same launch until the effect accepts
        # it. Only the first request starts the cast. Keep the raw polls
        # on disk, and refuse to collapse distinct, separated launches.
        launch = [t for t,k in row['events'] if k=='spell']
        if len(launch)>1:
            if trial.source!=0x1b or launch!=list(range(launch[0],launch[-1]+1)):
                raise ValueError(('Unexpected second staff cast',trial.key))
            row['events'] = [[t,k] for t,k in row['events'] if k!='spell' or t==launch[0]]
    return row


def measure(opts):
    roles,_ = catalog(opts.sources)
    if opts.cases:
        cases = {Shot(*values):[] for values in json.loads(opts.cases.read_text())}
    else:
        cases = control_cases(roles) if getattr(opts,'controls',False) else scenarios(roles)
    if opts.group:
        cases = {k:v for k,v in cases.items() if any(g in opts.group for g in v)}
    tasks = list(cases)[opts.part::opts.parts]
    if opts.limit:
        tasks = tasks[:opts.limit]
    print(len(cases),'trials',len(tasks),'in this run',flush=True)
    if opts.count:
        from collections import Counter
        print(Counter(s for groups in cases.values() for s in groups))
        return
    opts.cache.mkdir(exist_ok=True,parents=True)
    start = time.monotonic()
    errors = []
    with TemporaryDirectory() as temp:
        game = Replay(opts.sources,opts.core.resolve(),build_observer(Path(temp)))
        video = None if opts.no_pixels else Video(game)
        try:
            for i,trial in enumerate(tasks):
                path = opts.cache/(trial.stem+'.obs')
                if path.is_file() and (not video or path.with_suffix('.zst').is_file()):
                    cached = load(opts.cache,trial)
                    if not trial.support or 'assistance' in cached:
                        continue
                try:
                    row,fields = sample(game,video,roles,trial)
                    save(opts.cache,trial,row,fields)
                except ValueError as ex:
                    errors.append(str(ex))
                    print('ERROR',str(ex),flush=True)
                if i%100==0:
                    print(i,trial.key,round(time.monotonic()-start,2),flush=True)
        finally:
            game.close()
    print('Measured',len(tasks),'errors',len(errors),round(time.monotonic()-start,2),flush=True)
    if errors:
        raise SystemExit(1)


if __name__=='__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('sources',type=Path)
    ap.add_argument('core',type=Path)
    ap.add_argument('cache',type=Path)
    ap.add_argument('--part',type=int,default=0)
    ap.add_argument('--parts',type=int,default=1)
    ap.add_argument('--limit',type=int)
    ap.add_argument('--count',action='store_true')
    ap.add_argument('--no-pixels',action='store_true')
    ap.add_argument('--group',action='append')
    selection = ap.add_mutually_exclusive_group()
    selection.add_argument('--controls',action='store_true',help='Only the 48 handoff and counter controls')
    selection.add_argument('--cases',type=Path)
    measure(ap.parse_args())
