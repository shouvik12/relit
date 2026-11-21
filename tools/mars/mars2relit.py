"""Mars: Tharsis Outpost. Dresses Shouvik Palit's hand-made Mars level as a sci-fi base for Relit.

    python3 tools/mars/mars2relit.py maps/src/mars.wad game/freedoom1.wad maps/mars.wad

The layout, monsters, weapons and items are the ones in the source map. This pass only
changes how it looks and is lit, and adds a few things on top:

- Rooms are read by what they are, not by number, so an edited source map still works:
  a sector with a sky ceiling is the Martian surface, one whose floor meets its ceiling is
  a door, one below ground is the excavation (the biggest of those is the alien vault),
  the room with the exit switch is launch control, and every other room is a base module.
- Walls, floors and ceilings get Freedoom's tech and rock textures to match (computer banks,
  steel panels, red Martian rock, a hex-floored vault with blue energy pillars).
- Lit ceiling panels in the modules, red guide lights set into the tunnel floors, glowing
  blue strips in the vault, a landing pad on each crater floor, lit frames round the doors.
- Floor lamps, tech columns and fuel canisters along the walls, clear of every doorway.
- Monsters face the way you come in, as in Relit's other bonus levels.
- A Mars sky (dusty butterscotch, distant mesas, Phobos and Deimos, a small blue-haloed sun)
  replaces SKY1 for this level only.

Nodes are rebuilt with tools/quake2doom/nodes.py. Needs numpy.
"""
import math, os, struct, sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'quake2doom'))
from nodes import build as build_nodes, write_wad  # noqa: E402

NONE = 0xFFFF
ML_BLOCKING, ML_TWOSIDED, ML_DONTPEGTOP, ML_DONTPEGBOTTOM = 1, 4, 8, 16


# ------------------------------------------------------------------ reading

def read_lumps(path):
    d = open(path, 'rb').read()
    n, off = struct.unpack_from('<II', d, 4)
    out = []
    for i in range(n):
        p, s, nm = struct.unpack_from('<II8s', d, off + 16 * i)
        out.append((nm.rstrip(b'\0').decode('ascii').upper(), d[p:p + s]))
    return out


def s8(b):
    return b.rstrip(b'\0').decode('ascii').upper()


class Map:
    def __init__(self, lumps):
        idx = next(i for i, (nm, b) in enumerate(lumps) if not b and i + 1 < len(lumps) and lumps[i + 1][0] == 'THINGS')
        self.name = lumps[idx][0]
        L = {nm: b for nm, b in lumps[idx + 1: idx + 11]}
        self.things = [list(t) for t in struct.iter_unpack('<hhhhh', L['THINGS'])]
        self.verts = [tuple(v) for v in struct.iter_unpack('<hh', L['VERTEXES'])]
        self.lines = [dict(v1=a, v2=b, flags=f, special=sp, tag=t, front=fr, back=bk)
                      for a, b, f, sp, t, fr, bk in struct.iter_unpack('<HHHHHHH', L['LINEDEFS'])]
        self.sides = [dict(xo=x, yo=y, up=s8(u), lo=s8(lo), mid=s8(m), sec=s)
                      for x, y, u, lo, m, s in struct.iter_unpack('<hh8s8s8sH', L['SIDEDEFS'])]
        self.sectors = [dict(floor=f, ceil=c, fpic=s8(fp), cpic=s8(cp), light=li, special=sp, tag=t)
                        for f, c, fp, cp, li, sp, t in struct.iter_unpack('<hh8s8shhh', L['SECTORS'])]
        # the source map's own BSP answers "which sector is this point in" before anything is added
        self._nodes = list(struct.iter_unpack('<hhhh4h4hHH', L['NODES']))
        self._ssec = list(struct.iter_unpack('<HH', L['SSECTORS']))
        self._segs = list(struct.iter_unpack('<HHhHhh', L['SEGS']))
        self._lines0 = [dict(l) for l in self.lines]
        self._sides0 = [dict(s) for s in self.sides]

    def sector_at(self, x, y):
        i = len(self._nodes) - 1
        while True:
            nx, ny, dx, dy = self._nodes[i][:4]
            child = self._nodes[i][12] if (x - nx) * dy - (y - ny) * dx >= 0 else self._nodes[i][13]
            if child & 0x8000:
                seg = self._segs[self._ssec[child & 0x7FFF][1]]
                ln = self._lines0[seg[3]]
                return self._sides0[ln['front'] if seg[4] == 0 else ln['back']]['sec']
            i = child

    def side_sector(self, ln, back=False):
        s = ln['back'] if back else ln['front']
        return None if s == NONE else self.sides[s]['sec']

    def length(self, ln):
        (x1, y1), (x2, y2) = self.verts[ln['v1']], self.verts[ln['v2']]
        return math.hypot(x2 - x1, y2 - y1)

    def lumps(self):
        return [(self.name, b''),
                ('THINGS', b''.join(struct.pack('<hhhhh', *t) for t in self.things)),
                ('LINEDEFS', b''.join(struct.pack('<HHHHHHH', l['v1'], l['v2'], l['flags'], l['special'], l['tag'], l['front'], l['back']) for l in self.lines)),
                ('SIDEDEFS', b''.join(struct.pack('<hh8s8s8sH', s['xo'], s['yo'], s['up'].encode(), s['lo'].encode(), s['mid'].encode(), s['sec']) for s in self.sides)),
                ('VERTEXES', b''.join(struct.pack('<hh', *v) for v in self.verts)),
                ('SECTORS', b''.join(struct.pack('<hh8s8shhh', s['floor'], s['ceil'], s['fpic'].encode(), s['cpic'].encode(), s['light'], s['special'], s['tag']) for s in self.sectors))]


# ------------------------------------------------------------------ geometry helpers

def seg_dist(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy or 1
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def seg_hits_rect(x1, y1, x2, y2, r):
    """Does the segment touch the rectangle r = (x0, y0, x1, y1)?"""
    rx0, ry0, rx1, ry1 = r
    if max(x1, x2) < rx0 or min(x1, x2) > rx1 or max(y1, y2) < ry0 or min(y1, y2) > ry1:
        return False
    if rx0 <= x1 <= rx1 and ry0 <= y1 <= ry1:
        return True
    # axis-aligned walls are the norm here; for others, sample along the segment
    n = int(max(abs(x2 - x1), abs(y2 - y1)) / 4) + 1
    for k in range(n + 1):
        x, y = x1 + (x2 - x1) * k / n, y1 + (y2 - y1) * k / n
        if rx0 <= x <= rx1 and ry0 <= y <= ry1:
            return True
    return False


class Dresser:
    def __init__(self, m):
        self.m = m
        self.islands = []        # rectangles already placed
        self.reserved = []       # (x, y, r): lamps and other added things
        self.roles = {}
        self.classify()

    # --- what each room is
    def classify(self):
        m = self.m
        exit_secs = {m.side_sector(l) for l in m.lines if l['special'] in (11, 51, 52, 124, 197, 198)}
        area = {i: 0.0 for i in range(len(m.sectors))}
        for l in m.lines:   # shoelace over each sector's boundary
            (x1, y1), (x2, y2) = m.verts[l['v1']], m.verts[l['v2']]
            for back in (False, True):
                s = m.side_sector(l, back)
                if s is not None:
                    area[s] += (x1 * y2 - x2 * y1) * (-0.5 if not back else 0.5)
        self.area = {k: abs(v) for k, v in area.items()}
        caves = [i for i, s in enumerate(m.sectors) if s['floor'] < 0 and s['ceil'] > s['floor']]
        vault = max(caves, key=lambda i: self.area[i]) if caves else None
        for i, s in enumerate(m.sectors):
            if s['ceil'] <= s['floor']:
                r = 'door'
            elif s['cpic'] == 'F_SKY1':
                r = 'surface'
            elif i in exit_secs:
                r = 'control'
            elif i == vault:
                r = 'vault'
            elif i in caves:
                r = 'cavern' if self.area[i] > 400_000 else 'tunnel'
            else:
                r = 'module' if self.area[i] > 600_000 else 'server'
            self.roles[i] = r

    # --- free space tests
    def rect_free(self, sec, r, margin=8, things_margin=None):
        m = self.m
        x0, y0, x1, y1 = r
        pts = [(x0, y0), (x1, y0), (x0, y1), (x1, y1), ((x0 + x1) / 2, (y0 + y1) / 2)]
        if any(m.sector_at(x, y) != sec for x, y in pts):
            return False
        grown = (x0 - margin, y0 - margin, x1 + margin, y1 + margin)
        for l in m._lines0:
            (ax, ay), (bx, by) = m.verts[l['v1']], m.verts[l['v2']]
            if seg_hits_rect(ax, ay, bx, by, grown):
                return False
        for o in self.islands:
            if not (x1 + margin < o[0] or x0 - margin > o[2] or y1 + margin < o[1] or y0 - margin > o[3]):
                return False
        if things_margin is not None:
            for t in m.things:
                if x0 - things_margin <= t[0] <= x1 + things_margin and y0 - things_margin <= t[1] <= y1 + things_margin:
                    return False
        return True

    def spot_free(self, sec, x, y, r):
        m = self.m
        if m.sector_at(x, y) != sec:
            return False
        for l in m._lines0:
            (ax, ay), (bx, by) = m.verts[l['v1']], m.verts[l['v2']]
            d = seg_dist(x, y, ax, ay, bx, by)
            if l['back'] != NONE:
                if d < 200:   # keep every opening and doorway clear
                    return False
            elif d < r + 6:
                return False
        for t in m.things:
            if math.hypot(t[0] - x, t[1] - y) < r + 56:
                return False
        for (ox, oy, orr) in self.reserved:
            if math.hypot(ox - x, oy - y) < r + orr + 40:
                return False
        for o in self.islands:
            if o[4] and o[0] - r <= x <= o[2] + r and o[1] - r <= y <= o[3] + r:   # raised pads only
                return False
        return True

    # --- adding things
    def add_island(self, parent, r, *, floor=0, ceil=0, fpic=None, cpic=None, light=None, special=0,
                   edge_lo='-', edge_up='-', raised=False):
        """A rectangular sector set into a room: a lit ceiling panel, a floor light, a pad."""
        m = self.m
        p = m.sectors[parent]
        sec = len(m.sectors)
        m.sectors.append(dict(floor=p['floor'] + floor, ceil=p['ceil'] + ceil, fpic=fpic or p['fpic'], cpic=cpic or p['cpic'],
                              light=p['light'] if light is None else light, special=special, tag=0))
        x0, y0, x1, y1 = r
        corners = [(x0, y1), (x1, y1), (x1, y0), (x0, y0)]   # clockwise: the island is on each line's right
        vi = []
        for c in corners:
            m.verts.append(c); vi.append(len(m.verts) - 1)
        for k in range(4):
            m.sides.append(dict(xo=0, yo=0, up=edge_up, lo=edge_lo, mid='-', sec=sec))   # both faces, so the edge reads from any angle
            m.sides.append(dict(xo=0, yo=0, up=edge_up, lo=edge_lo, mid='-', sec=parent))
            m.lines.append(dict(v1=vi[k], v2=vi[(k + 1) % 4], flags=ML_TWOSIDED, special=0, tag=0,
                                front=len(m.sides) - 2, back=len(m.sides) - 1))
        self.islands.append((x0, y0, x1, y1, raised))
        return sec

    def add_thing(self, typ, x, y, angle=0, r=20):
        self.m.things.append([int(x), int(y), angle, typ, 7])
        self.reserved.append((x, y, r))

    def split_line(self, li, at):
        """Split line li at distance `at` from v1; returns the index of the new second half."""
        m = self.m
        ln = m.lines[li]
        (x1, y1), (x2, y2) = m.verts[ln['v1']], m.verts[ln['v2']]
        L = math.hypot(x2 - x1, y2 - y1)
        x, y = round(x1 + (x2 - x1) * at / L), round(y1 + (y2 - y1) * at / L)
        m.verts.append((x, y)); nv = len(m.verts) - 1
        new = dict(ln); new['v1'] = nv
        fs = dict(m.sides[ln['front']]); fs['xo'] = (fs['xo'] + int(at)) % 1024
        m.sides.append(fs); new['front'] = len(m.sides) - 1
        if ln['back'] != NONE:
            m.sides.append(dict(m.sides[ln['back']])); new['back'] = len(m.sides) - 1
        ln['v2'] = nv
        m.lines.append(new)
        return len(m.lines) - 1


# ------------------------------------------------------------------ the look

WALLS = {
    'surface': ['CAVERN6', 'CAVERN7', 'CAVERN1', 'CAVERN4'],     # red-brown crater cliffs
    'tunnel': ['STONE6', 'STONE7'],                              # cracked orange Martian rock
    'cavern': ['STONE7', 'STONE6', 'CAVERN1'],
    'vault': ['TEKWALL4', 'TEKWALL1'],                           # the alien machine
    'module': ['AQPANL05', 'AQPANL07'],
    'server': ['TEKWALL1', 'TEKWALL3'],
    'control': ['COMPTALL'],
}
# (texture, x offset) per 128-unit wall piece, repeating along the wall
PATTERN = {
    'module': [('COMPSTA1', 0), ('AQPANL05', 0), ('COMPSTA2', 0), ('AQPANL07', 0)],         # consoles between steel panels
    'server': [('TEKWALL1', 0), ('SILVER3', 0), ('SILVER3', 0), ('TEKWALL3', 0)],          # racks of blinking servers
    'control': [('COMPTALL', 0), ('COMPTALL', 128), ('COMPUTE4', 0), ('COMPUTE4', 128)],  # wall-to-wall screens
    'vault': [('TEKWALL4', 0), ('TEKWALL4', 0), ('TEKWALL1', 0)],
}
PILLARS = {'surface': 'AQPANL07', 'module': 'SILVER2', 'server': 'SILVER2', 'control': 'SILVER2',
           'vault': 'COMPBLUE', 'cavern': 'SUPPORT3', 'tunnel': 'SUPPORT3'}
FLOORS = {'surface': 'FLAT5_5', 'door': 'FLOOR0_7', 'module': 'FLOOR0_6', 'server': 'FLOOR4_8', 'control': 'FLOOR0_7',
          'tunnel': 'FLAT10', 'cavern': 'FLAT10', 'vault': 'FLOOR4_8'}
CEILS = {'door': 'FLAT20', 'module': 'CEIL3_5', 'server': 'FLAT20', 'control': 'CEIL4_2',
         'tunnel': 'RROCK09', 'cavern': 'RROCK09', 'vault': 'CEIL4_2'}
LIGHT = {'module': 152, 'server': 136, 'control': 168, 'tunnel': 104, 'cavern': 120, 'vault': 144}


def pillar_lines(m, sec):
    """One-sided lines of `sec` that belong to free-standing blocks, not the room's outer wall."""
    own = [i for i, l in enumerate(m.lines) if l['back'] == NONE and m.sides[l['front']]['sec'] == sec]
    adj = {}
    for i in own:
        for v in (m.lines[i]['v1'], m.lines[i]['v2']):
            adj.setdefault(v, []).append(i)
    seen, groups = set(), []
    for i in own:
        if i in seen:
            continue
        stack, g = [i], []
        while stack:
            j = stack.pop()
            if j in seen:
                continue
            seen.add(j); g.append(j)
            for v in (m.lines[j]['v1'], m.lines[j]['v2']):
                stack.extend(adj[v])
        groups.append(g)
    # the outer wall is joined to the room's openings; a block is a closed loop of its own
    opening_verts = set()
    for l in m.lines:
        if l['back'] != NONE and sec in (m.side_sector(l), m.side_sector(l, True)):
            opening_verts |= {l['v1'], l['v2']}
    out = set()
    for g in groups:
        vs = {m.lines[j]['v1'] for j in g} | {m.lines[j]['v2'] for j in g}
        if not (vs & opening_verts) and len(g) >= 3:
            xs = [m.verts[v][0] for v in vs]; ys = [m.verts[v][1] for v in vs]
            if (max(xs) - min(xs)) * (max(ys) - min(ys)) < 200_000:
                out |= set(g)
    return out


def dress(m):
    D = Dresser(m)
    R = D.roles
    rnd = np.random.default_rng(1994)   # fixed seed: the same map every build

    # --- lit frames beside every door: split the wall next to the opening, light the 64 nearest it
    door_secs = [i for i, r in R.items() if r == 'door']
    for ds in door_secs:
        faces = [l for l in m.lines if l['back'] != NONE and ds in (m.side_sector(l), m.side_sector(l, True))
                 and {m.side_sector(l), m.side_sector(l, True)} - {ds}]
        for f in faces:
            room = ({m.side_sector(f), m.side_sector(f, True)} - {ds}).pop()
            for end in (f['v1'], f['v2']):
                for li in range(len(m.lines)):
                    w = m.lines[li]
                    if w['back'] != NONE or m.sides[w['front']]['sec'] != room or end not in (w['v1'], w['v2']):
                        continue
                    (ax, ay), (bx, by) = m.verts[f['v1']], m.verts[f['v2']]
                    (cx, cy), (dx, dy) = m.verts[w['v1']], m.verts[w['v2']]
                    if abs((bx - ax) * (dy - cy) - (by - ay) * (dx - cx)) > 1:   # not in line with the door
                        continue
                    L = m.length(w)
                    if L < 96:
                        continue
                    if w['v1'] == end:
                        m.lines[li]['_frame'] = True
                        if L > 64:
                            D.split_line(li, 64)
                    else:
                        nl = D.split_line(li, L - 64)
                        m.lines[nl]['_frame'] = True

    pillars = {s: pillar_lines(m, s) for s in R}

    # --- walls
    for li, l in enumerate(m.lines):
        f = m.sides[l['front']]
        fs = f['sec']; role = R[fs]
        if l['back'] == NONE:
            L = m.length(l)
            if role == 'door':
                f['mid'] = 'DOORTRAK'; l['flags'] |= ML_DONTPEGBOTTOM
            elif l['special']:
                f['mid'] = 'SW1COMP'        # the exit switch stays a switch
            elif l.get('_frame'):
                f['mid'] = 'SILVER2' if role != 'surface' else 'SUPPORT3'; f['xo'] = 0
            elif li in pillars[fs]:
                f['mid'] = PILLARS[role]; f['xo'] = 0
            elif role in PATTERN:
                # walls are built from 128-unit pieces: give each piece its place in a repeating run
                (x1, y1), (x2, y2) = m.verts[l['v1']], m.verts[l['v2']]
                pos = int(min(x1, x2) + min(y1, y2)) // 128
                tex, xo = PATTERN[role][pos % len(PATTERN[role])]
                f['mid'] = tex; f['xo'] = xo
            else:
                pal = WALLS[role]
                f['mid'] = pal[(li * 7 + fs) % len(pal)]
                if role in ('surface', 'tunnel', 'cavern'):
                    f['xo'] = int(rnd.integers(0, 16)) * 8   # break up the rock's repeat
            f['up'] = f['lo'] = '-'
            continue
        b = m.sides[l['back']]
        roles = {R[fs], R[b['sec']]}
        if 'door' in roles:
            for s in (f, b):   # door faces: the door itself, sliding up
                if s['up'] not in ('-', ''):
                    s['up'] = 'BIGDOOR2'
                s['lo'] = 'STEP4' if s['lo'] not in ('-', '') else s['lo']
            continue
        rock = roles <= {'tunnel', 'cavern', 'vault'}
        for s in (f, b):
            if s['up'] not in ('-', ''):
                s['up'] = 'STONE7' if rock else 'AQTRIM01'
            if s['lo'] not in ('-', ''):
                s['lo'] = 'STEP4'

    # --- floors, ceilings, light
    for i, s in enumerate(m.sectors):
        r = R[i]
        s['fpic'] = FLOORS.get(r, s['fpic'])
        if r != 'surface':
            s['cpic'] = CEILS.get(r, s['cpic'])
        if r in LIGHT:
            s['light'] = LIGHT[r]
    # one module has a failing power line: its light stutters
    mods = sorted([i for i, r in R.items() if r == 'server'], key=lambda i: -D.area[i])
    if mods:
        m.sectors[mods[-1]]['special'] = 1

    def grid(sec, w, h, step, **kw):
        """Lay islands on a 64-aligned grid across a room, wherever they fit."""
        xs = [m.verts[l['v1']][0] for l in m._lines0 if l['front'] != NONE and m._sides0[l['front']]['sec'] == sec]
        ys = [m.verts[l['v1']][1] for l in m._lines0 if l['front'] != NONE and m._sides0[l['front']]['sec'] == sec]
        n = 0
        x0 = (min(xs) // 64) * 64 + 64
        y0 = (min(ys) // 64) * 64 + 64
        for gx in range(int(x0), int(max(xs)) - w, step):
            for gy in range(int(y0), int(max(ys)) - h, step):
                r = (gx, gy, gx + w, gy + h)
                if D.rect_free(sec, r, margin=24):
                    D.add_island(sec, r, **kw); n += 1
        return n

    for i in list(R):
        r = R[i]
        if r in ('module', 'server', 'control'):
            # recessed light panels in the ceiling, with a pool of light under each
            grid(i, 128, 64, 256, ceil=16, cpic='FLAT17', light=min(255, LIGHT[r] + 48), edge_up='SILVER1')
        elif r in ('tunnel', 'cavern'):
            # red guide lights set into the floor down the middle of the dig
            grid(i, 64, 64, 192, fpic='TLITE6_5', light=min(255, LIGHT[r] + 64), special=8)
        elif r == 'vault':
            grid(i, 64, 64, 256, fpic='FLOOR1_1', light=255, special=8)   # glowing alien glyphs

    # --- a landing pad on each crater floor, with a beacon at its heart
    for i, r in R.items():
        if r != 'surface' or D.area[i] < 1_000_000:
            continue
        xs = [m.verts[l['v1']][0] for l in m._lines0 if l['front'] != NONE and m._sides0[l['front']]['sec'] == i]
        ys = [m.verts[l['v1']][1] for l in m._lines0 if l['front'] != NONE and m._sides0[l['front']]['sec'] == i]
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        best = None
        for dx in range(-768, 769, 64):
            for dy in range(-768, 769, 64):
                x, y = int((cx + dx) // 64 * 64), int((cy + dy) // 64 * 64)
                rect = (x - 192, y - 192, x + 192, y + 192)
                if D.rect_free(i, rect, margin=48, things_margin=24):
                    d = dx * dx + dy * dy
                    if best is None or d < best[0]:
                        best = (d, rect, x, y)
        if best:
            _, rect, x, y = best
            D.add_island(i, rect, floor=8, fpic='FLOOR0_6', light=224, edge_lo='STEP4', raised=True)
            pad = len(m.sectors) - 1
            D.islands.pop()   # the beacon sits inside the pad
            D.islands.append((rect[0], rect[1], rect[2], rect[3], True))
            m.sectors.append(dict(floor=m.sectors[pad]['floor'], ceil=m.sectors[pad]['ceil'], fpic='GATE4', cpic='F_SKY1', light=255, special=8, tag=0))
            beacon = len(m.sectors) - 1
            bx0, by0 = x - 32, y - 32
            corners = [(bx0, by0 + 64), (bx0 + 64, by0 + 64), (bx0 + 64, by0), (bx0, by0)]
            vi = []
            for c in corners:
                m.verts.append(c); vi.append(len(m.verts) - 1)
            for k in range(4):
                m.sides.append(dict(xo=0, yo=0, up='-', lo='-', mid='-', sec=beacon))
                m.sides.append(dict(xo=0, yo=0, up='-', lo='-', mid='-', sec=pad))
                m.lines.append(dict(v1=vi[k], v2=vi[(k + 1) % 4], flags=ML_TWOSIDED, special=0, tag=0, front=len(m.sides) - 2, back=len(m.sides) - 1))
            # four lamps on the pad's corners
            for sx in (-1, 1):
                for sy in (-1, 1):
                    D.add_thing(2028, x + sx * 160, y + sy * 160, r=16)

    # --- lamps, tech columns and canisters along the walls, away from every doorway
    PLAN = {'surface': (2028, 48, 2035), 'module': (2028, 48, 2035), 'server': (48, 2028), 'control': (2028, 48),
            'tunnel': (2028,), 'cavern': (2028, 2035), 'vault': (55, 48)}
    BUDGET = {'surface': 10, 'module': 6, 'server': 3, 'control': 4, 'tunnel': 1, 'cavern': 3, 'vault': 6}
    for i, r in R.items():
        if r not in PLAN:
            continue
        cands = []
        for li, l in enumerate(m._lines0):
            if l['back'] != NONE or m._sides0[l['front']]['sec'] != i or li in pillars[i]:
                continue
            (x1, y1), (x2, y2) = m.verts[l['v1']], m.verts[l['v2']]
            L = math.hypot(x2 - x1, y2 - y1)
            if L < 96:
                continue
            nx, ny = (y2 - y1) / L, -(x2 - x1) / L   # into the room
            for k in range(max(1, int(L // 128))):
                t = (k + 0.5) * 128 / L if L >= 128 else 0.5
                cands.append((x1 + (x2 - x1) * t + nx * 40, y1 + (y2 - y1) * t + ny * 40))
        rnd.shuffle(cands)
        placed, k, mine = 0, 0, []
        for x, y in cands:
            if placed >= BUDGET[r]:
                break
            if any(math.hypot(x - a, y - b) < 320 for a, b in mine):   # spread them round the room
                continue
            if D.spot_free(i, x, y, 24):
                D.add_thing(PLAN[r][k % len(PLAN[r])], x, y, r=24)
                mine.append((x, y)); placed += 1; k += 1

    # --- monsters face the way the player comes in
    MONSTERS = {7, 9, 16, 58, 64, 65, 66, 67, 68, 69, 71, 84, 3001, 3002, 3003, 3004, 3005, 3006}
    start = next(t for t in m.things if t[3] == 1)
    s0 = m.sector_at(start[0], start[1])
    entry, order = {s0: None}, [s0]
    for s in order:   # breadth-first from the start: the opening each room is first reached through
        for l in m._lines0:
            if l['back'] == NONE:
                continue
            a, b = m._sides0[l['front']]['sec'], m._sides0[l['back']]['sec']
            for x, y in ((a, b), (b, a)):
                if x == s and y not in entry:
                    entry[y] = l; order.append(y)
    for t in m.things[:]:
        if t[3] not in MONSTERS:
            continue
        s = m.sector_at(t[0], t[1])
        l = entry.get(s)
        if l is None:
            continue
        (x1, y1), (x2, y2) = m.verts[l['v1']], m.verts[l['v2']]
        a = math.degrees(math.atan2((y1 + y2) / 2 - t[1], (x1 + x2) / 2 - t[0]))
        t[2] = int(round(a / 45.0)) * 45 % 360

    for l in m.lines:
        l.pop('_frame', None)
    return D


# ------------------------------------------------------------------ the Mars sky

def mars_sky(playpal):
    """256 x 128 sky patch in the Doom palette. Wraps seamlessly round the horizon."""
    W, H = 256, 128
    pal = np.frombuffer(playpal[:768], dtype=np.uint8).reshape(256, 3).astype(np.float32)
    y = np.linspace(0, 1, H)[:, None]                  # 0 at the top, 1 at the horizon
    x = np.arange(W)[None, :]
    top, mid, low = np.array([46, 22, 20.]), np.array([150, 82, 52.]), np.array([214, 150, 96.])
    t = np.clip(y, 0, 1)
    sky = np.where(t[..., None] < 0.55,
                   top + (mid - top) * (t[..., None] / 0.55) ** 1.3,
                   mid + (low - mid) * ((t[..., None] - 0.55) / 0.45))
    sky = np.broadcast_to(sky, (H, W, 3)).copy()
    # thin dust bands, seamless because every wave has a whole number of cycles
    ph = 2 * np.pi * x / W
    band = 0.5 + 0.25 * np.sin(3 * ph + 1.1) + 0.15 * np.sin(7 * ph + 0.4) + 0.1 * np.sin(13 * ph + 2.0)
    haze = np.exp(-((y - 0.62) / 0.07) ** 2) * band
    sky += haze[..., None] * np.array([28, 14, 6.])
    # the sun, small and pale, with Mars' blue halo
    sx, sy = 70, 92
    dx = np.minimum(np.abs(x - sx), W - np.abs(x - sx)); dy = np.arange(H)[:, None] - sy
    r = np.sqrt(dx ** 2 + dy ** 2)
    halo = np.exp(-(r / 16.0) ** 2)
    sky = sky * (1 - 0.55 * halo[..., None]) + halo[..., None] * np.array([120, 150, 190.]) * 0.55
    sky = np.where((r < 3.2)[..., None], np.array([250, 246, 228.]), sky)
    # Phobos (lumpy) and Deimos (a speck)
    for (mx, my, rx, ry, c) in ((178, 34, 4.2, 3.0, (196, 182, 160)), (214, 20, 1.6, 1.6, (210, 200, 184))):
        dxm = np.minimum(np.abs(x - mx), W - np.abs(x - mx)); dym = np.arange(H)[:, None] - my
        inside = (dxm / rx) ** 2 + (dym / ry) ** 2 <= 1.0
        shade = np.clip(0.55 + 0.45 * ((x - mx) / rx), 0.45, 1.0)
        sky = np.where(inside[..., None], np.array(c, dtype=np.float32) * shade[..., None], sky)
    # a few faint stars high up
    rs = np.random.default_rng(7)
    for _ in range(26):
        px, py = rs.integers(0, W), rs.integers(0, 30)
        sky[py, px] = sky[py, px] * 0.3 + np.array([190, 170, 160.]) * 0.7
    # distant mesas and a nearer ridge along the horizon, both seamless
    def ridge(base, amp, waves, seed):
        rr = np.random.default_rng(seed)
        h = np.zeros(W)
        for k in waves:
            h += rr.uniform(0.4, 1.0) / k * np.sin(2 * np.pi * k * np.arange(W) / W + rr.uniform(0, 6.28))
        h = (h - h.min()) / (h.max() - h.min())
        h = np.round(h * 3) / 3 * 0.6 + h * 0.4       # flat tops: mesas
        return (base - h * amp).astype(int)
    far, near = ridge(116, 22, (2, 3, 5, 9, 17), 3), ridge(124, 12, (3, 6, 11, 23), 5)
    rows = np.arange(H)[:, None]
    sky = np.where((rows >= far[None, :])[..., None], sky * 0.55 + np.array([70, 34, 24.]) * 0.45, sky)
    sky = np.where((rows >= near[None, :])[..., None], np.array([58, 28, 20.]) + 0 * sky, sky)
    # ordered dithering keeps the gradient smooth in 256 colours
    bayer = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16.0 - 0.5
    sky = sky + np.tile(bayer, (H // 4, W // 4))[..., None] * 10
    usable = np.ones(256, bool); usable[[0, 247]] = False   # 247 is a transparent-ish index in some ports
    flat = sky.reshape(-1, 3)
    d = ((flat[:, None, :] - pal[None, usable, :]) ** 2).sum(-1)
    idx = np.nonzero(usable)[0][d.argmin(1)].reshape(H, W).astype(np.uint8)
    # Doom picture format: one post per column covering all 128 rows
    head = struct.pack('<hhhh', W, H, 0, 0)
    cols, body, off = [], b'', 8 + 4 * W
    for cx in range(W):
        cols.append(off + len(body))
        body += bytes([0, H, 0]) + idx[:, cx].tobytes() + bytes([0, 255])
    return head + b''.join(struct.pack('<I', c) for c in cols) + body, idx, pal


# ------------------------------------------------------------------ main

def main():
    src, iwad, out = sys.argv[1:4]
    lumps = read_lumps(src)
    m = Map(lumps)
    D = dress(m)
    built = build_nodes(m.lumps())
    playpal = dict(read_lumps(iwad))['PLAYPAL']
    sky, _, _ = mars_sky(playpal)
    write_wad(out, built + [('SKY1', sky)])
    roles = {}
    for r in D.roles.values():
        roles[r] = roles.get(r, 0) + 1
    print(f'{out}: {len(m.sectors)} sectors ({len(D.islands)} added), {len(m.lines)} lines, {len(m.things)} things; rooms {roles}',
          file=sys.stderr)


if __name__ == '__main__':
    main()
