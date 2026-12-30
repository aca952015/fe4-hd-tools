"""Design one small indexed pixel pattern per inventory weapon.

Coordinates are local to the grip. X is across the cutting edge and Y runs
towards the tip (towards the butt on a polearm). No actor, pose number,
angle or time samples are baked into the patterns.
"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BROKEN = {25, 26, 27, 37, 38, 39, 46, 47, 48, 55, 56, 57, 85, 86, 87, 103, 104, 105,
          122, 123, 124, *range(125, 137)}

# Each blade has a different edge, shoulder, hilt and inlay.
# length, radius, edge, guard, enamel, steel
BLADES = [
    (19, 1, "point", 0, "be7956", "9eadb6"), (20, 1, "ridge", 1, "74a5d9", "91b5da"),
    (21, 1, "leaf", 2, "74dbff", "d7ecff"), (20, 2, "point", 3, "e89f5a", "9b9ca3"),
    (21, 2, "ridge", 4, "50c8f6", "83acd5"), (22, 2, "leaf", 5, "ce89fc", "d6e9ff"),
    (20, 1, "cross", 5, "8dffca", "d1efd4"), (17, 1, "saber", 1, "e36792", "a9a1c7"),
    (20, 1, "twin", 4, "60f1fa", "7edee6"), (20, 2, "thorn", 2, "ff4635", "c47586"),
    (22, 1, "twin", 3, "46e69b", "c4edc5"), (19, 1, "wave", 0, "9578e4", "b2baf6"),
    (20, 1, "saber", 5, "f2a8ee", "ebd2f2"), (21, 0, "needle", 1, "78ddff", "eef8ff"),
    (19, 2, "cross", 3, "57d099", "84b4c0"), (21, 2, "flame", 1, "ff7629", "ff9f52"),
    (20, 2, "step", 4, "a1ee4f", "d6ae63"), (22, 1, "bolt", 2, "ffeb45", "ffe88e"),
    (22, 1, "wind", 5, "40efd8", "7fcdf4"), (21, 1, "cross", 2, "fff6a4", "fff8be"),
    (22, 2, "thorn", 5, "ed43e5", "9368b9"), (23, 2, "star", 4, "50e1ff", "c0ecff"),
    (23, 1, "wind", 1, "64ffd8", "8af1ff"), (18, 2, "step", 0, "d8804b", "8e99b7"),
    (21, 1, "fork", 3, "52cee9", "addff7"),
]
SPEARS = [
    ("spike", "c87f4c"), ("ridge", "69bbef"), ("leaf", "eaceff"), ("barb", "ecb740"),
    ("hook", "cbd961"), ("twin", "50e4b9"), ("needle", "99eafd"), ("trident", "65bfff"),
    ("sun", "f64b30"),
]
AXES = [("wedge", "bc7842"), ("beard", "68b0e5"), ("crescent", "dccbfe"),
        ("wing", "6be68c"), ("twin", "ee4bdb"), ("throw", "db8952")]
BOWS = ["be773b", "5397c1", "e3eefd", "47da9c", "ed5038", "6bffcd"]
BOLTS = ["d0995a", "9fb3d8", "ec422a", "c896ef"]
SCHOOLS = ["ff572b", "ffdb44", "3bd9af", "ffeca8", "b573f9"]
STAVES = ["7fffac", "48ebbb", "a6faf0", "86dffd", "f9dc6b", "6ca2ff", "b491ff",
          "57d0ff", "ff87b8", "70f8ba", "ff80bf", "ac90e7", "e284f0", "ff604e", "ed8665"]


def rgb(text):
    return tuple(bytes.fromhex(text))


def blend(a, b, fraction):
    return tuple(round(x+(y-x)*fraction) for x,y in zip(a,b))


def palette(gem, metal="acbcd7", broken=False):
    light, dark = rgb("fffde5"), rgb("120e28")
    jewel, steel = rgb(gem), rgb(metal)
    if broken:
        steel = blend(steel, rgb("87574a"), .55)
    choices = [rgb("000000"), dark, blend(steel, dark, .65), blend(steel, dark, .30), steel,
               blend(steel, light, .56), rgb("f8ffff"), rgb("553140"), rgb("995b3a"), rgb("754025"),
               rgb("cf892f"), rgb("ffe272"), blend(jewel, dark, .48), jewel, blend(jewel, light, .55), light]
    return [sum(round(v*31/255) << (k*5) for k, v in enumerate(c)) for c in choices]


class Pattern(dict):
    def line(self, a, b, ink):
        n = max(abs(a[0]-b[0]), abs(a[1]-b[1]), 1)
        for t in range(n+1):
            self[round(a[0]+(b[0]-a[0])*t/n), round(a[1]+(b[1]-a[1])*t/n)] = ink

    def band(self, y, r, inks, x=0):
        for u in range(-r, r+1):
            self[x+u, y] = inks[min(len(inks)-1, (u+r)*len(inks)//(2*r+1))]

    def pack(self):
        x, y = zip(*self)
        return [min(x), min(y), ["".join(f"{self.get((u,v),0):x}" for u in range(min(x),max(x)+1))
                                for v in range(min(y), max(y)+1)]]


def sword(item, broken):
    p = Pattern()
    if broken:
        rank = [25, 26, 27, 122].index(item)
        length, width, edge, hilt, gem, steel = BLADES[[0,1,2,21][rank]]
        length = 9+rank
    else:
        length, width, edge, hilt, gem, steel = BLADES[item]
    for y in range(-3, 4):
        p.band(y, 1, [1, 7 if y%2 else 8, 1])
    p.band(-4, 1, [9, 11, 10])
    p[0,-5] = 13 if item >= 6 else 9
    for y in range(3, length+1):
        d = length-y
        radius = min(width, d)
        x = 0
        if edge in ("thorn", "step", "star", "flame"):
            radius = min(radius, 1) if d in (3,4,8) else radius
        if edge in ("wind","wave","saber","flame","bolt"):
            x = (int(d < 6)+int(d < 2)) if edge in ("wind","saber") else (y//3)%2
            if edge == "bolt":
                x = (y//4)%2 * 2-1
        if edge in ("leaf","fork","twin","cross","wind") and 5 <= y <= 8:
            radius = min(2, width+1)
        if edge in ("leaf","saber","wind") and 2 <= d <= 4:
            radius = min(2, width+1)
        if edge == "ridge" and y < 7:
            radius = 2
        if edge == "needle" and y < 9:
            radius = 1
        if not radius:
            p[x,y] = 6 if d%7 < 4 else 4
        else:
            p.band(y, radius, [5,6,4,3,2] if radius == 2 else [6,4,2], x)
            if d in (2,3,9,10):
                p[x,y] = 6
        if edge in ("twin","cross","thorn","star","step","bolt","flame","wave","wind") and y < length-3:
            p[x,y] = 13 if (y+item)%5 else 14
        if edge == "fork" and 1 < d < 5:
            p[-2,y] = 5
        if edge == "thorn" and y in (7, 12, 16):
            p[-3,y-1] = 4
            p[3,y-1] = 2
        if edge == "star" and y in (8,16):
            p.band(y,2,[5,13,15,13,2])
    if broken:
        for x in range(-2,3):
            for y in range(length - (x+rank)%3, length+1):
                p.pop((x,y),None)
        p[1, length-1] = 3
    # Rivets, quillons, either a straight or swept guard and a central stone.
    for sign in (-1, 1):
        reach = [3,4,4,4,5,5][hilt]
        lift = [0,-2,1,0,2,3][hilt]
        end = (sign*reach, 3+lift)
        p.line((0,2),(end[0],end[1]-1),9)
        p.line((0,3),end,11 if sign < 0 else 10)
        if hilt > 1:
            p[end[0],end[1]+1] = 13 if hilt != 3 else 11
        if hilt in (3,5):
            p.line((sign,2),(sign*3,0),10)
        if item in (20,21,22):
            p[2*sign,5] = 11
            p[3*sign,6] = 13
            p[0, length-3] = 15
    p.band(3,1,[12,14,12])
    p[0,2] = 13
    p[0,4] = 11
    return p, palette(gem, steel, broken)


def pole(item, broken=False, bolt=False):
    kind, gem = (("spike","a48574") if broken else
                 (["barb","ridge","hook","trident"][item-58], BOLTS[item-58]) if bolt else SPEARS[item-28])
    p = Pattern()
    for y in range(55):
        p[0,y] = 9 if y%3 else 8
        if bolt:
            p.band(y,2,[1,10,8,7,1])
    if broken:
        rank = [37,38,39,123].index(item)
        for y in range(5+rank):
            del p[0,y]
        p[1,6+rank] = 4
        p[-1,7+rank] = 2
        p.band(10,1,[7,8,7])
    else:
        for y in range(13):
            width = min(y//2, 1 if kind=="needle" else 3 if kind in ("leaf","sun","hook") or bolt else 2)
            if kind in ("leaf","spike") and y>9:
                width = 1
            if kind == "barb" and y in (8,9):
                width = 4 if bolt else 3
            p.band(y,width,[5,6,4,3,2])
            if kind in ("ridge","sun","trident","twin","hook") and 2<y<11:
                p[0,y] = 13
            if y<2:
                p[0,y] = 6
            if kind in ("trident","twin") and y>=4:
                for s in (-1,1):
                    u = 4 if kind=="trident" else 3
                    p[u*s,y] = 5 if s<0 else 3
                    if y>9:
                        p[(u-1)*s,y] = 11
            if kind=="hook" and y>6:
                p[-4,y+1] = 4
        for y in range(12,16):
            p.band(y,1 if y%2 else 2,[9,11,13,10,9])
        if kind=="sun":
            for s in (-1,1):
                p.line((0,9),(s*4,12),11)
                p.line((0,15),(s*4,12),10)
            p.band(12,2,[10,12,14,12,10])
    return p, palette(gem, "d6efff" if item in (30,35,36) else "91a9cc", broken)


def axe(item, broken):
    p = Pattern()
    kind, gem = AXES[item-40] if not broken else ("chipped","a48160")
    for y in range(-4,20):
        p.band(y,1,[7,8 if y%5 else 10,1])
    p.band(-4,1,[9,11,9])
    center = 12 if kind=="throw" else 16
    for sign in ([1,-1] if kind in ("twin","throw") else [1]):
        for w in range(1,7):
            length = 1+w//2
            if kind in ("crescent","twin"):
                length = 2+int(w>=4)+int(w>=6)
            if kind=="throw":
                length = 2+int(w>4)
            for y in range(-length,length+1):
                if broken and (w+y+item)%4==0:
                    continue
                off = int(kind in ("beard","wing") and y<0)*(w//2)
                dx = w-int(kind in ("crescent","wing","twin") and abs(y)<length-1)
                ink = [1,2,3,3,4,5,6][w]
                p[sign*max(dx,1),center+y-off] = ink if y!=0 or w>4 else 12
        if kind=="wing":
            p.line((1,center+2),(6,center+5),5)
    if kind not in ("twin","throw"):
        p.line((-1,center),(-4,center+1),4)
        p[-2,center-1] = 2
    for y in range(center-2,center+3):
        p.band(y,1,[10,13 if y==center else 11,9])
    p[0,center+1] = 14
    if kind=="throw":
        for y in range(center+3,20):
            for x in (-1,0,1):
                p.pop((x,y),None)
    return p, palette(gem, "c3d1ec" if item!=44 else "b2a6ee", broken)


def bow(item, broken):
    # A single nock-to-grip limb. Its centreline bends with the measured
    # limb slots on draw and release. Negative Y is the matching arrow.
    k = [55,56,57,124].index(item) if broken else item-49
    p = Pattern()
    for y in range(16):
        r = 1 if y<13 else 0
        if k in (1,3,4,5) and y in range(5, 7+k//2):
            r += 1
        if k==2 and y in (8,9,10):
            r += 1
        p.band(y,r,[2,4,3] if k==2 else [1,13 if y>4 else 8,12])
        if y in (3,4,11,14):
            p.band(y,r,[9,11,10])
        if k in (3,5) and y in (6,9,10):
            p[-2,y] = 14
            p[-3,y+1] = 13
        if broken and y>=10+k:
            for dx in range(-2,3):
                p.pop((dx,y),None)
    for j in range(22):
        y = j-24
        if j<5:
            p.band(y, min(j,1+int(k>=3)), [6,4,3])
        elif j>16:
            p.band(y,1 if j%2 else 0,[14,13,12])
        else:
            p[0,y] = 10 if k<3 else 13
    return p,palette(BOWS[k],broken=broken)


def tome(item, kind, broken):
    # The top contour and rune distinguish the school. The brass binding,
    # ribbon and foot of the spine distinguish books in the same school.
    school = kind-5
    tier = item-[62,67,72,77,81][school] if not broken else item%4
    crown = [(2,1,1,0,-1,0,0), (2,1,1,0,0,0,-1), (2,1,0,0,0,1,2),
             (0,1,1,0,0,1,1), (2,0,1,1,0,0,-1)][school]
    rune = [("010","011","111","010"), ("011","110","011","110"),
            ("001","011","110","100"), ("010","101","101","010"),
            ("110","100","100","111")][school]
    p = Pattern()
    for x in range(-6,7):
        edge = abs(x)
        first = crown[edge]
        y = 9+int(edge<4)+int(not x)
        for v in range(first,y+1):
            p[x,v] = 1 if v in (first,y) or edge==6 else 12
        p[x,first+1] = 10
        p[x,first+2] = 3 if broken else 14
        p[x,y-1] = 9
        if tier in (1,3) and edge in (5,6):
            p[x,y+1] = 11
        if tier>=2 and not x:
            p[x,y+1] = 11
            if tier==4:
                p[x,y+2] = 13
                p[-1,y+1] = 10
                p[1,y+1] = 10
    p.line((0,crown[0]+1),(0,10),11)
    for d in (-1,1):
        p[d*5,8] = 11
        p[d*5,4] = 10
        for y,line in enumerate(rune):
            for x,c in enumerate(line):
                if c=="1":
                    p[d*(2+x),4+y] = 14 if y==0 else 13
        if broken:
            p.line((d,3),(d*(3+tier),7),1)
            p.pop((d*6,6),None)
            p.pop((d*5,7),None)
        if tier==3:
            p[d,11] = 10
            p[d*2,10] = 11
            p[d*2,9] = 13
    p[0,4] = 15 if tier==3 else 10
    return p,palette(SCHOOLS[school],broken=broken)


def staff(item, broken):
    p = Pattern()
    k = [103,104,105,136].index(item) if broken else item-88
    for y in range(32):
        p[0,y] = 10 if k%2 else 8
    p[0,30] = 11
    p.band(29,1,[9,11,10])
    if broken:
        for y in range(4+k):
            del p[0,y]
        p[1,6+k] = 8
    else:
        # Each staff has its own finial around a crystal.
        r = 3+k%3
        for sign in (-1,1):
            if k in (0,2,5,10,12):
                p.line((0,7),(sign*r,3),10)
                p.line((sign*r,3),(0,0),11)
            elif k in (1,6,7,11):
                p.line((sign,8),(sign*r,5),11)
                p.line((sign*r,5),(sign*(r-1),1),10)
                p[sign*(r-2),0] = 11
            else:
                p.line((0,6),(sign*r,2),11)
                p.line((sign*r,2),(sign*r,5+k%2),10)
                p.line((0,5),(sign*(r-1),5),10)
            if k in (2,4,8,10,13):
                p.line((sign,5),(sign*5,7),11)
            p[sign*(1+k%4),k//4] = 13
        p.band(3,1,[12,15,13])
        p[0,2] = 14
        p[0,4] = 13
        p.band(8,1,[9,11,9])
        p[0,9+k%4] = 13
    return p, palette(STAVES[k], broken=broken)


def design(item, info):
    kind = info["weapon_type"]
    broken = item in BROKEN
    if kind == 0:
        p, colors = sword(item, broken)
    elif kind == 1:
        p, colors = pole(item, broken)
    elif kind == 2:
        p, colors = axe(item, broken)
    elif kind == 3 and (item < 58 or item == 124):
        p, colors = bow(item, broken)
    elif kind == 3:
        p, colors = pole(item, bolt=True)
    elif kind == 4:
        p, colors = staff(item, broken)
    else:
        p, colors = tome(item, kind, broken)
    return dict(name=info["name"], family=kind, broken=broken, pattern=p.pack(), palette=colors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--content", type=Path, default=ROOT/"content/fe4.prologue.json")
    parser.add_argument("--out", type=Path, default=ROOT/"hd_data/battle/weapons.json")
    args = parser.parse_args()
    items = json.loads(args.content.read_text(encoding="utf-8"))["items"]
    data = {k: design(int(k), v) for k, v in items.items() if v.get("weapon_type") is not None}
    # Designs must remain distinguishable even in a solid silhouette.
    shapes = {tuple("".join("0" if c=="0" else "1" for c in line)
                    for line in d["pattern"][2]) for d in data.values()}
    if len(shapes) != len(data):
        raise ValueError(f"Only {len(shapes)} unique patterns for {len(data)} weapons")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False)+"\n", encoding="utf-8")
    print(len(shapes), "unique weapon designs")
