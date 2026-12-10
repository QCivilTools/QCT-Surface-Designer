"""TIN engine for QCT Surface Designer.

numpy / scipy only - no QGIS or Qt imports, so it can be tested alone.

Breaklines are first joined wherever they meet, then inserted into a
Delaunay triangulation one by one, so they can never cross each other
during triangulation. Every loop has a fixed end.
"""
import math

import numpy as np

SNAP = 0.005          # m - points closer than this are one point
MAX_PASSES = 60
CUT_EPS = 1e-4        # m - boundary passes "through" a node within this


class TinError(Exception):
    """A problem the user can fix; the text is shown as is."""


def _scipy():
    try:
        from scipy.spatial import Delaunay, cKDTree
    except ImportError as e:
        raise TinError(
            "scipy is missing from this QGIS Python. In the OSGeo4W "
            "Shell run: python -m pip install scipy") from e
    return Delaunay, cKDTree


def _expand(start, count):
    """Concatenate ranges start[i] .. start[i]+count[i]-1.

    Returns (owner index, value) arrays.
    """
    count = np.maximum(count, 0).astype(np.int64)
    owner = np.repeat(np.arange(len(count)), count)
    if not len(owner):
        return owner, owner
    first = np.cumsum(count) - count
    return owner, np.arange(len(owner)) - first[owner] + start[owner]


# ---------------------------------------------------------------- input

def _groups(pairs, n):
    """For each of n items, the lowest item it is linked to."""
    rep = np.arange(n)
    if len(pairs):
        lo, hi = pairs.min(axis=1), pairs.max(axis=1)
        for _ in range(MAX_PASSES):
            before = rep.copy()
            low = np.minimum(rep[lo], rep[hi])
            np.minimum.at(rep, hi, low)
            np.minimum.at(rep, lo, low)
            rep = rep[rep]
            if np.array_equal(before, rep):
                break
    return rep


def _merge_close(xyz):
    """Map each point to the first point within SNAP of it."""
    _, tree_cls = _scipy()
    return _groups(tree_cls(xyz[:, :2]).query_pairs(
        SNAP, output_type="ndarray"), len(xyz))


def _pieces(xy, seg, size):
    """Cut segments into pieces no longer than size.

    Returns (owner segment, piece midpoint xy).
    """
    a, d = xy[seg[:, 0]], xy[seg[:, 1]] - xy[seg[:, 0]]
    length = np.hypot(d[:, 0], d[:, 1])
    count = np.maximum(np.ceil(length / size), 1).astype(np.int64)
    owner, k = _expand(np.zeros(len(seg), dtype=np.int64), count)
    t = (k + 0.5) / count[owner]
    return owner, a[owner] + d[owner] * t[:, None]


def _project(p, a, b):
    """Parameter along a-b and distance from the line for points p."""
    d = b - a
    len2 = np.maximum((d ** 2).sum(axis=1), 1e-18)
    t = ((p - a) * d).sum(axis=1) / len2
    off = np.hypot(*(p - a - d * t[:, None]).T)
    return t, off, np.sqrt(len2)


def _node_breaklines(xyz, seg, tol_z):
    """Join breaklines where they meet.

    seg is in priority order. Where two lines meet at levels that
    differ by more than tol_z the later segment is dropped (its points
    are kept) and the place is reported.
    Returns (xyz, seg, conflicts [(x, y, z1, z2)]).
    """
    _, tree_cls = _scipy()
    conflicts = []
    if len(seg) < 2:
        return xyz, seg, conflicts
    xy = xyz[:, :2]
    d = xy[seg[:, 1]] - xy[seg[:, 0]]
    length = np.hypot(d[:, 0], d[:, 1])
    size = max(float(np.median(length)), float(length.sum()) / 400000, 0.05)
    owner, mid = _pieces(xy, seg, size)
    pairs = tree_cls(mid).query_pairs(size + 2 * SNAP, output_type="ndarray")
    if not len(pairs):
        return xyz, seg, conflicts
    own = np.sort(owner[pairs], axis=1)
    own = own[own[:, 0] != own[:, 1]]
    own = np.unique(own, axis=0)
    i, j = own[:, 0], own[:, 1]

    # events: (segment i, segment j, t on i, t on j, node or -1)
    events = []
    for s, o, flip in ((i, j, False), (j, i, True)):
        for end in (0, 1):
            node = seg[o, end]
            t, off, ln = _project(
                xy[node], xy[seg[s, 0]], xy[seg[s, 1]])
            hit = ((off < SNAP) & (t * ln > SNAP / 2)
                   & ((1 - t) * ln > SNAP / 2)
                   & (node != seg[s, 0]) & (node != seg[s, 1]))
            for k in np.nonzero(hit)[0]:
                events.append((int(i[k]), int(j[k]), flip,
                               float(t[k]), None, int(node[k])))
    a, b = xy[seg[i, 0]], xy[seg[i, 1]]
    c, e = xy[seg[j, 0]], xy[seg[j, 1]]
    r, s = b - a, e - c
    den = r[:, 0] * s[:, 1] - r[:, 1] * s[:, 0]
    safe = np.where(np.abs(den) < 1e-12, np.nan, den)
    q = c - a
    t = (q[:, 0] * s[:, 1] - q[:, 1] * s[:, 0]) / safe
    u = (q[:, 0] * r[:, 1] - q[:, 1] * r[:, 0]) / safe
    with np.errstate(invalid="ignore"):
        cross = (t > 0) & (t < 1) & (u > 0) & (u < 1)
    shared = ((seg[i, 0] == seg[j, 0]) | (seg[i, 0] == seg[j, 1])
              | (seg[i, 1] == seg[j, 0]) | (seg[i, 1] == seg[j, 1]))
    touched = {(v[0], v[1]) for v in events}
    for k in np.nonzero(cross & ~shared)[0]:
        key = (int(i[k]), int(j[k]))
        if key not in touched:
            events.append((key[0], key[1], False,
                           float(t[k]), float(u[k]), -1))
    events.sort(key=lambda v: (v[1], v[0]))

    def level(sg, at):
        z0, z1 = xyz[seg[sg, 0], 2], xyz[seg[sg, 1], 2]
        return z0 + (z1 - z0) * at

    dropped = set()
    for si, sj, flip, ti, tj, node in events:
        if si in dropped:
            continue
        if node >= 0:
            z1, z2 = level(sj if flip else si, ti), xyz[node, 2]
            at = xyz[node, :2]
        else:
            z1, z2 = level(si, ti), level(sj, tj)
            at = xyz[seg[si, 0], :2] * (1 - ti) + xyz[seg[si, 1], :2] * ti
        if abs(z1 - z2) > tol_z:
            dropped.add(sj)
            conflicts.append((at[0], at[1], z1, z2))

    splits = {}
    new = []
    for si, sj, flip, ti, tj, node in events:
        if si in dropped or sj in dropped:
            continue
        if node >= 0:
            splits.setdefault(sj if flip else si, []).append((ti, node))
            continue
        p = xyz[seg[si, 0]] * (1 - ti) + xyz[seg[si, 1]] * ti
        p[2] = (p[2] + level(sj, tj)) / 2
        node = len(xyz) + len(new)
        new.append(p)
        splits.setdefault(si, []).append((ti, node))
        splits.setdefault(sj, []).append((tj, node))
    if new:
        xyz = np.vstack([xyz, np.array(new)])
    keep = np.ones(len(seg), dtype=bool)
    extra, rank = [], []
    for sg, cuts in splits.items():
        keep[sg] = False
        size = len(extra)
        chain = [int(seg[sg, 0])]
        chain += [n for _, n in sorted(cuts)] + [int(seg[sg, 1])]
        extra += [(p, n) for p, n in zip(chain[:-1], chain[1:]) if p != n]
        rank += [sg] * (len(extra) - size)
    keep[list(dropped)] = False
    out, order = seg[keep], np.nonzero(keep)[0]
    if extra:
        out = np.vstack([out, np.array(extra, dtype=np.int64)])
        order = np.append(order, rank)
        out = out[np.argsort(order, kind="stable")]
    return xyz, out, conflicts


def _merge_line_nodes(xyz, seg, used):
    """Merge breakline nodes closer than SNAP; updates used in place."""
    nodes = np.unique(seg)
    if not len(nodes):
        return seg
    rep = np.arange(len(xyz))
    rep[nodes] = nodes[_merge_close(xyz[nodes])]
    used[rep != np.arange(len(xyz))] = False
    seg = np.sort(rep[seg], axis=1)
    seg = seg[seg[:, 0] != seg[:, 1]]
    _, first = np.unique(seg, axis=0, return_index=True)
    return seg[np.sort(first)]


def _drop_points_on_lines(xyz, seg):
    """True for points to keep; loose points on a breakline are dropped."""
    _, tree_cls = _scipy()
    keep = np.ones(len(xyz), dtype=bool)
    loose = np.ones(len(xyz), dtype=bool)
    loose[seg.ravel()] = False
    idx = np.nonzero(loose)[0]
    if not len(idx) or not len(seg):
        return keep
    xy = xyz[:, :2]
    d = xy[seg[:, 1]] - xy[seg[:, 0]]
    total = float(np.hypot(d[:, 0], d[:, 1]).sum())
    span = np.ptp(xy[idx], axis=0)
    spacing = float(np.sqrt(max(span[0] * span[1], 1.0) / len(idx)))
    size = max(2 * spacing, total / 1000000, 0.1)
    owner, mid = _pieces(xy, seg, size)
    tree = tree_cls(xy[idx])
    for s in range(0, len(mid), 50000):
        near = tree.query_ball_point(mid[s:s + 50000], size / 2 + SNAP)
        count = np.array([len(v) for v in near])
        if not count.sum():
            continue
        pts = idx[np.concatenate([v for v in near if v]).astype(np.int64)]
        sg = seg[np.repeat(owner[s:s + 50000], count)]
        t, off, ln = _project(xy[pts], xy[sg[:, 0]], xy[sg[:, 1]])
        on = (off < SNAP) & (t * ln > -SNAP) & ((t - 1) * ln < SNAP)
        keep[pts[on]] = False
    return keep


# ------------------------------------------------- breakline insertion

def _orient(p, q, r):
    return ((q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]))


def _in_circle(a, b, c, d):
    """True if d is inside the circle through a, b, c (anticlockwise)."""
    ax, ay = a[0] - d[0], a[1] - d[1]
    bx, by = b[0] - d[0], b[1] - d[1]
    cx, cy = c[0] - d[0], c[1] - d[1]
    a2, b2, c2 = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
    return (ax * (by * c2 - b2 * cy) - ay * (bx * c2 - b2 * cx)
            + a2 * (bx * cy - by * cx)) > 0


class _Inserter:
    """Puts breaklines into a Delaunay TIN as triangle edges.

    The triangles a breakline crosses are removed and the gap on each
    side is filled again (Anglada 1997). One pass per line, no
    iteration and no extra points. If a line cannot be inserted
    cleanly the TIN is left as it was and the line is reported.
    """

    def __init__(self, xyz, tri, nbr, seg):
        self.p = xyz
        self.tri = tri          # anticlockwise
        self.nbr = nbr          # nbr[t, k] is opposite corner k
        self.at = np.zeros(len(xyz), dtype=np.int64)
        for k in range(3):
            self.at[tri[:, k]] = np.arange(len(tri))
        self.fixed = set(map(tuple, np.sort(seg, axis=1).tolist()))

    def _xy(self, v):
        return float(self.p[v, 0]), float(self.p[v, 1])

    def _around(self, a):
        """Triangles at node a as (triangle, next corner, last corner)."""
        start = int(self.at[a])
        for step in (1, 2):
            t = start
            while t >= 0:
                c = self.tri[t].tolist()
                i = c.index(a)
                yield t, c[(i + 1) % 3], c[(i + 2) % 3]
                t = int(self.nbr[t, (i + step) % 3])
                if t == start:
                    return

    def insert(self, a, b):
        """Returns True when a-b is now made of triangle edges."""
        while a != b:
            a = self._one(a, b)
            if a is None:
                return False
        return True

    def _one(self, a, b):
        """Insert from a towards b; returns the node reached."""
        pa, pb = self._xy(a), self._xy(b)
        ln = _dist(pa, pb)
        ahead = (pb[0] - pa[0], pb[1] - pa[1])

        def off(v):
            d = _orient(pa, pb, self._xy(v)) / ln
            return 0.0 if abs(d) < 1e-7 else d

        def forward(v):
            q = self._xy(v)
            return ((q[0] - pa[0]) * ahead[0]
                    + (q[1] - pa[1]) * ahead[1]) > 0

        t = None
        for k, r, lf in self._around(a):
            if b in (r, lf):
                return b
            dr, dl = off(r), off(lf)
            if dr == 0 and forward(r):
                return r
            if dl == 0 and forward(lf):
                return lf
            if dr < 0 < dl:
                t = k
                break
        if t is None:
            return None
        gone, left, right = [t], [lf], [r]
        while True:
            if (min(lf, r), max(lf, r)) in self.fixed:
                return None
            c = self.tri[t].tolist()
            k = next(i for i in range(3) if c[i] not in (lf, r))
            t = int(self.nbr[t, k])
            if t < 0:
                return None
            gone.append(t)
            v = next(i for i in self.tri[t].tolist() if i not in (lf, r))
            d = 0.0 if v == b else off(v)
            if d == 0:
                end = v
                break
            if d > 0:
                lf = v
                left.append(v)
            else:
                r = v
                right.append(v)
        new = self._fill(a, end, left) + self._fill(end, a, right[::-1])
        if len(new) != len(gone) or any(
                _orient(*(self._xy(v) for v in n)) <= 0 for n in new):
            return None
        self._swap(gone, new)
        return end

    def _fill(self, a, b, chain):
        """Triangulate the gap left of a-b; chain runs from a to b."""
        out, todo = [], [(a, b, chain)]
        while todo:
            a, b, chain = todo.pop()
            if not chain:
                continue
            pa, pb = self._xy(a), self._xy(b)
            k = 0
            for i in range(1, len(chain)):
                if _in_circle(pa, pb, self._xy(chain[k]),
                              self._xy(chain[i])):
                    k = i
            c = chain[k]
            out.append((a, b, c))
            todo.append((a, c, chain[:k]))
            todo.append((c, b, chain[k + 1:]))
        return out

    def _swap(self, gone, new):
        outside = {}
        old = set(gone)
        for t in gone:
            c = self.tri[t].tolist()
            for k in range(3):
                n = int(self.nbr[t, k])
                if n not in old:
                    outside[(c[(k + 1) % 3], c[(k + 2) % 3])] = n
        inner = {}
        for t, c in zip(gone, new):
            for k in range(3):
                inner[(c[(k + 1) % 3], c[(k + 2) % 3])] = t
        for t, c in zip(gone, new):
            self.tri[t] = c
            for k in range(3):
                u, v = c[(k + 1) % 3], c[(k + 2) % 3]
                n = inner.get((v, u))
                if n is None:
                    n = outside[(u, v)]
                    if n >= 0:
                        far = self.tri[n].tolist()
                        i = next(i for i in range(3)
                                 if far[i] not in (u, v))
                        self.nbr[n, i] = t
                self.nbr[t, k] = n
                self.at[c[k]] = t


def _edge_keys(tri, n):
    e = np.sort(np.vstack([tri[:, [0, 1]], tri[:, [1, 2]],
                           tri[:, [2, 0]]]), axis=1)
    return e[:, 0] * n + e[:, 1]


def _triangulate(xyz, seg, progress):
    """Delaunay triangulation with seg as edges.

    Returns (tri, length of breakline not honoured).
    """
    delaunay, _ = _scipy()
    try:
        from scipy.spatial import QhullError
    except ImportError:         # older scipy
        from scipy.spatial.qhull import QhullError
    if progress:
        progress(35, "Triangulating {:,} points".format(len(xyz)))
    try:
        d = delaunay(xyz[:, :2])
    except QhullError as e:
        raise TinError("The points cannot be triangulated: they are all "
                       "on one line.") from e
    tri = d.simplices.astype(np.int64)
    nbr = d.neighbors.astype(np.int64)

    def area2():
        p = xyz[tri][:, :, :2]
        u, v = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
        return u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]

    flip = area2() < 0
    tri[flip] = tri[flip][:, [0, 2, 1]]
    nbr[flip] = nbr[flip][:, [0, 2, 1]]
    lost = 0.0
    if len(seg):
        s = np.sort(seg, axis=1)
        missing = seg[~np.isin(s[:, 0] * len(xyz) + s[:, 1],
                               _edge_keys(tri, len(xyz)))]
        mesh = _Inserter(xyz, tri, nbr, seg)
        for i, (a, b) in enumerate(missing.tolist()):
            if progress and i % 2000 == 0:
                progress(60 + 20 * i // len(missing),
                         "Adding breaklines")
            if not mesh.insert(a, b):
                lost += _dist(xyz[a], xyz[b])
    return tri[area2() > 1e-9], lost


# ----------------------------------------------------------- boundaries

def points_in_polygon(pts, rings):
    """Even-odd test. rings = outer ring and holes of one polygon."""
    order = np.argsort(pts[:, 1], kind="stable")
    x, y = pts[order, 0], pts[order, 1]
    inside = np.zeros(len(pts), dtype=bool)
    for ring in rings:
        r = np.asarray(ring, dtype=float)
        for (x1, y1), (x2, y2) in zip(r, np.roll(r, -1, axis=0)):
            if y1 == y2:
                continue
            lo, hi = np.searchsorted(y, (min(y1, y2), max(y1, y2)))
            if lo < hi:
                at = x1 + (y[lo:hi] - y1) * (x2 - x1) / (y2 - y1)
                inside[lo:hi] ^= x[lo:hi] < at
    out = np.empty_like(inside)
    out[order] = inside
    return out


def points_in_any(pts, polygons):
    out = np.zeros(len(pts), dtype=bool)
    for rings in polygons:
        out |= points_in_polygon(pts, rings)
    return out


class _Cutter:
    """Cuts boundary lines into a TIN without changing its shape.

    New nodes are placed on existing triangles and edges only, so the
    surface stays exactly the same; it just gains edges that follow
    the boundary. Works on the triangles near the boundary.
    """

    def __init__(self, xyz, tri):
        self.xyz = [tuple(p) for p in xyz]
        self.tri = {i: tuple(int(v) for v in t) for i, t in enumerate(tri)}
        self.kids = {i: [i] for i in self.tri}
        self.root = {i: i for i in self.tri}
        self.next = len(self.tri)
        self.edge = {}
        for i in self.tri:
            self._link(i)

    @staticmethod
    def _edges(t):
        return ((t[0], t[1], t[2]), (t[1], t[2], t[0]), (t[2], t[0], t[1]))

    def _link(self, i):
        for a, b, _ in self._edges(self.tri[i]):
            self.edge.setdefault((min(a, b), max(a, b)), set()).add(i)

    def _replace(self, i, new):
        for a, b, _ in self._edges(self.tri[i]):
            key = (min(a, b), max(a, b))
            self.edge[key].discard(i)
            if not self.edge[key]:
                del self.edge[key]
        root = self.root.pop(i)
        self.kids[root].remove(i)
        del self.tri[i]
        for t in new:
            self.tri[self.next] = t
            self.root[self.next] = root
            self.kids[root].append(self.next)
            self._link(self.next)
            self.next += 1

    def split_edge(self, a, b, t):
        """Split edge a-b at fraction t (from a)."""
        p, q = self.xyz[a], self.xyz[b]
        m = len(self.xyz)
        self.xyz.append(tuple(u + (v - u) * t for u, v in zip(p, q)))
        for i in list(self.edge[(min(a, b), max(a, b))]):
            for u, v, w in self._edges(self.tri[i]):
                if {u, v} == {a, b}:
                    self._replace(i, [(u, m, w), (m, v, w)])
                    break
        return m

    def add_vertex(self, x, y, roots):
        for i in [k for r in roots for k in self.kids[r]]:
            t = self.tri[i]
            pts = [self.xyz[v] for v in t]
            off = []
            for k in range(3):
                p, q = pts[k], pts[(k + 1) % 3]
                dx, dy = q[0] - p[0], q[1] - p[1]
                ln = max((dx * dx + dy * dy) ** 0.5, 1e-12)
                off.append((dx * (y - p[1]) - dy * (x - p[0])) / ln)
            if min(off) < -CUT_EPS:
                continue
            for p in pts:
                if (p[0] - x) ** 2 + (p[1] - y) ** 2 < CUT_EPS ** 2:
                    return
            k = off.index(min(off))
            if off[k] <= CUT_EPS:
                p, q = pts[k], pts[(k + 1) % 3]
                dx, dy = q[0] - p[0], q[1] - p[1]
                f = (((x - p[0]) * dx + (y - p[1]) * dy)
                     / (dx * dx + dy * dy))
                if 0 < f < 1:
                    self.split_edge(t[k], t[(k + 1) % 3], f)
                    return
                continue
            w = [off[(k + 1) % 3] * _dist(pts[(k + 1) % 3],
                                          pts[(k + 2) % 3])
                 for k in range(3)]
            z = sum(u * p[2] for u, p in zip(w, pts)) / sum(w)
            m = len(self.xyz)
            self.xyz.append((x, y, z))
            self._replace(i, [(t[0], t[1], m), (t[1], t[2], m),
                              (t[2], t[0], m)])
            return

    def cut(self, p, q, roots):
        dx, dy = q[0] - p[0], q[1] - p[1]
        ln = (dx * dx + dy * dy) ** 0.5
        if ln < CUT_EPS:
            return
        dx, dy = dx / ln, dy / ln
        side = {}

        def off(v):
            if v not in side:
                x, y = self.xyz[v][0] - p[0], self.xyz[v][1] - p[1]
                d = dx * y - dy * x
                side[v] = (0.0 if abs(d) < CUT_EPS else d, dx * x + dy * y)
            return side[v]

        # Splitting an edge never breaks another one, so find them all
        # first.
        edges = {(min(a, b), max(a, b))
                 for r in roots for i in self.kids[r]
                 for a, b, _ in self._edges(self.tri[i])}
        for a, b in sorted(edges):
            (da, sa), (db, sb) = off(a), off(b)
            if da * db >= 0:
                continue
            t = da / (da - db)
            at = sa + (sb - sa) * t
            if -1e-9 < at < ln + 1e-9:
                side[self.split_edge(a, b, t)] = (0.0, at)


def _dist(p, q):
    return ((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** 0.5


def _cut_boundaries(xyz, tri, polygons):
    segs = []
    for rings in polygons:
        for ring in rings:
            r = np.asarray(ring, dtype=float)
            segs += [(p, q) for p, q in zip(r, np.roll(r, -1, axis=0))
                     if _dist(p, q) > CUT_EPS]
    if not segs or not len(tri):
        return xyz, tri
    p = xyz[tri][:, :, :2]
    lo, hi = p.min(axis=1) - SNAP, p.max(axis=1) + SNAP
    hits = []
    for a, b in segs:
        box = np.nonzero(
            (lo[:, 0] <= max(a[0], b[0])) & (hi[:, 0] >= min(a[0], b[0]))
            & (lo[:, 1] <= max(a[1], b[1]))
            & (hi[:, 1] >= min(a[1], b[1])))[0]
        d = (b - a) / _dist(a, b)
        off = (d[0] * (p[box][:, :, 1] - a[1])
               - d[1] * (p[box][:, :, 0] - a[0]))
        hits.append(box[(off.min(axis=1) < SNAP)
                        & (off.max(axis=1) > -SNAP)])
    local = np.unique(np.concatenate(hits))
    if not len(local):
        return xyz, tri
    nodes, inv = np.unique(tri[local], return_inverse=True)
    mesh = _Cutter(xyz[nodes], inv.reshape(-1, 3))
    roots = [np.searchsorted(local, h).tolist() for h in hits]
    for (a, b), r in zip(segs, roots):
        mesh.add_vertex(float(a[0]), float(a[1]), r)
        mesh.add_vertex(float(b[0]), float(b[1]), r)
    for (a, b), r in zip(segs, roots):
        mesh.cut(a, b, r)
    added = np.array(mesh.xyz[len(nodes):], dtype=float).reshape(-1, 3)
    ids = np.concatenate([nodes, len(xyz) + np.arange(len(added))])
    new = ids[np.array(list(mesh.tri.values()), dtype=np.int64)]
    keep = np.ones(len(tri), dtype=bool)
    keep[local] = False
    return np.vstack([xyz, added]), np.vstack([tri[keep], new])


# ---------------------------------------------------------------- build

def build_tin(points, breaklines=(), outer=(), hide=(), max_edge=0.0,
              tol_z=0.02, progress=None):
    """Build a TIN.

    points      (n, 3) array
    breaklines  list of (m, 3) arrays, highest priority first
    outer, hide lists of polygons, each a list of (k, 2) rings
    Returns {"xyz", "tri", "conflicts", "report"}.
    """
    points = np.asarray(points, dtype=float).reshape(-1, 3)
    lines = [np.asarray(b, dtype=float).reshape(-1, 3) for b in breaklines]
    lines = [b for b in lines if len(b) > 1]
    every = np.vstack(lines + [points])
    if not np.isfinite(every).all():
        raise TinError("Some points or breaklines have no level.")
    if len(every) < 3:
        raise TinError("At least 3 points are needed.")
    origin = np.append(np.floor(every[:, :2].mean(axis=0)), 0.0)
    xyz = every - origin
    n_line = len(every) - len(points)
    report = {"points": len(points), "breaklines": len(lines)}

    if progress:
        progress(10, "Checking for repeated points")
    starts = np.cumsum([0] + [len(b) for b in lines])
    seg = [np.column_stack([np.arange(s, e - 1), np.arange(s + 1, e)])
           for s, e in zip(starts[:-1], starts[1:])]
    seg = np.vstack(seg) if seg else np.zeros((0, 2), dtype=np.int64)
    rep = _merge_close(xyz)
    moved = np.nonzero(rep != np.arange(len(xyz)))[0]
    clash = moved[np.abs(xyz[moved, 2] - xyz[rep[moved], 2]) > tol_z]
    conflicts = [(xyz[k, 0], xyz[k, 1], xyz[rep[k], 2], xyz[k, 2])
                 for k in clash]
    report["repeated"] = int((moved >= n_line).sum())
    seg = rep[seg]
    seg = seg[seg[:, 0] != seg[:, 1]]
    if len(seg):
        _, first = np.unique(np.sort(seg, axis=1), axis=0,
                             return_index=True)
        seg = seg[np.sort(first)]

    if progress:
        progress(20, "Joining breaklines")
    used = np.zeros(len(xyz), dtype=bool)
    used[rep] = True
    # Joining moves lines by up to SNAP, which can make them meet
    # somewhere new, so repeat until nothing changes.
    for _ in range(8):
        was = seg
        xyz, seg, crossing = _node_breaklines(xyz, seg, tol_z)
        conflicts += crossing
        used = np.append(used, np.ones(len(xyz) - len(used), dtype=bool))
        seg = _merge_line_nodes(xyz, seg, used)
        if np.array_equal(was, seg):
            break
    if len(seg):
        keep = _drop_points_on_lines(xyz, seg)
        report["on_breakline"] = int((used & ~keep).sum())
        used &= keep
    else:
        report["on_breakline"] = 0
    ids = np.cumsum(used) - 1
    xyz, seg = xyz[used], ids[seg]
    if len(xyz) < 3:
        raise TinError("At least 3 different points are needed.")

    tri, report["not_honoured"] = _triangulate(xyz, seg, progress)

    xyz, tri = _trim(xyz, tri, origin, outer, hide, max_edge, progress)
    conflicts = [(c[0] + origin[0], c[1] + origin[1], c[2], c[3])
                 for c in conflicts]
    return {"xyz": xyz, "tri": tri, "conflicts": conflicts,
            "report": report}


def trim_tin(xyz, tri, outer=(), hide=(), max_edge=0.0, progress=None):
    """Apply boundaries and maximum length to a finished TIN."""
    origin = np.append(np.floor(xyz[:, :2].mean(axis=0)), 0.0)
    xyz, tri = _trim(xyz - origin, tri, origin, outer, hide, max_edge,
                     progress)
    return {"xyz": xyz, "tri": tri, "conflicts": [], "report": {}}


def _trim(xyz, tri, origin, outer, hide, max_edge, progress):
    """xyz is relative to origin; the result is in full coordinates."""
    if max_edge > 0:
        p = xyz[tri][:, :, :2]
        side = np.linalg.norm(p - np.roll(p, 1, axis=1), axis=2)
        tri = tri[side.max(axis=1) <= max_edge]
    outer = [[np.asarray(r, dtype=float) - origin[:2] for r in poly]
             for poly in outer]
    hide = [[np.asarray(r, dtype=float) - origin[:2] for r in poly]
            for poly in hide]
    if (outer or hide) and len(tri):
        if progress:
            progress(80, "Cutting boundaries")
        xyz, tri = _cut_boundaries(xyz, tri, outer + hide)
        mid = xyz[tri][:, :, :2].mean(axis=1)
        keep = np.ones(len(tri), dtype=bool)
        if outer:
            keep &= points_in_any(mid, outer)
        if hide:
            keep &= ~points_in_any(mid, hide)
        tri = tri[keep]
    if not len(tri):
        raise TinError("No triangles are left. Check the boundary and the "
                       "maximum triangle length.")
    used = np.zeros(len(xyz), dtype=bool)
    used[tri.ravel()] = True
    return xyz[used] + origin, (np.cumsum(used) - 1)[tri]


# ------------------------------------------------------------ DEM to TIN

def grid_tin(z):
    """TIN through every pixel centre of a DEM, NoData left open.

    Returns (nodes as (column, row, level), tri). Each square of four
    pixels is split along the diagonal with the smaller level
    difference, so ridges and drains are followed.
    """
    h, w = z.shape
    good = np.isfinite(z)
    ids = np.cumsum(good.ravel()).reshape(h, w) - 1
    rows, cols = np.nonzero(good)
    a, b = (slice(None, -1),) * 2, (slice(None, -1), slice(1, None))
    c, d = (slice(1, None), slice(None, -1)), (slice(1, None),) * 2
    ga, gb, gc, gd = good[a], good[b], good[c], good[d]
    ia, ib, ic, i_d = ids[a], ids[b], ids[c], ids[d]
    count = ga.astype(np.int8) + gb + gc + gd
    with np.errstate(invalid="ignore"):
        main = np.abs(z[a] - z[d]) <= np.abs(z[b] - z[c])
    full = count == 4
    out = []
    # rows run south, so these orders are anticlockwise on the map
    for where, p, q, r in (
            (full & main, ia, ic, i_d), (full & main, ia, i_d, ib),
            (full & ~main, ia, ic, ib), (full & ~main, ib, ic, i_d),
            ((count == 3) & ~ga, ib, ic, i_d),
            ((count == 3) & ~gb, ia, ic, i_d),
            ((count == 3) & ~gc, ia, i_d, ib),
            ((count == 3) & ~gd, ia, ic, ib)):
        out.append(np.column_stack([p[where], q[where], r[where]]))
    tri = np.vstack(out).astype(np.int64)
    return np.column_stack([cols, rows, z[good]]).astype(float), tri


def thin_dem(z, tol, limit, progress=None):
    """Choose the pixels needed to keep a TIN within tol of every pixel.

    Starts coarse and keeps adding the worst pixels. Stops early at
    limit points. Returns (nodes as (column, row, level), tri). The
    triangles must be kept: pixels are on a regular grid, so another
    triangulation could join them differently.
    """
    h, w = z.shape
    good = np.isfinite(z)
    pick = np.zeros_like(good)
    coarse = 16
    pick[::coarse, ::coarse] = pick[-1, ::coarse] = True
    pick[::coarse, -1] = pick[-1, -1] = True
    # pixels beside NoData keep the outline of the data
    pad = np.pad(good, 1, constant_values=True)
    near = ~(pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2]
             & pad[1:-1, 2:])
    pick = (pick | near) & good
    last = 60
    for n in range(last + 1):
        rows, cols = np.nonzero(pick)
        if progress:
            progress(min(10 + 2 * n, 34),
                     "Fitting DEM, {:,} points".format(len(rows)))
        nodes = np.column_stack([cols + 0.5, -rows - 0.5, z[pick]])
        tri, _ = _triangulate(nodes, np.zeros((0, 2), dtype=np.int64), None)
        fit = tin_to_grid(nodes, tri, 0.0, 0.0, 1.0, w, h)
        err = np.abs(fit - z)
        err[good & ~np.isfinite(fit)] = np.inf
        err[~good | pick] = 0
        bad = err > tol
        left = int(bad.sum())
        room = limit - len(rows)
        if not left or room <= 0 or n == last:
            break
        # worst pixel of each block, with smaller blocks as it converges
        size = max(8 >> n, 2)
        r, c = np.nonzero(bad)
        key = (r // size) * (w // size + 1) + c // size
        order = np.lexsort((-err[r, c], key))
        first = np.append(True, np.diff(key[order]) > 0)
        chosen = order[first]
        if len(chosen) > room:
            chosen = chosen[np.argsort(-err[r, c][chosen])[:room]]
        pick[r[chosen], c[chosen]] = True
    nodes = np.column_stack([cols, rows, z[pick]]).astype(float)
    mid = nodes[tri].mean(axis=1) + 0.5
    return nodes, tri[good[mid[:, 1].astype(int), mid[:, 0].astype(int)]]


def compare_grid(fit, z):
    """Difference between a surface and its DEM at every shared pixel."""
    d = (fit - z)[np.isfinite(fit) & np.isfinite(z)]
    if not len(d):
        return None
    return {"pixels": len(d), "max": float(np.abs(d).max()),
            "rms": float(np.sqrt((d ** 2).mean())), "mean": float(d.mean())}


# ----------------------------------------------------------- TIN import

def weld_triangles(corners):
    """Make a TIN from loose triangles, an (n, 3, 3) array.

    Corners within 1 mm in plan and level become one node. Returns
    (xyz, tri, flat triangles dropped).
    """
    _, tree_cls = _scipy()
    pts = corners.reshape(-1, 3)
    origin = np.append(np.floor(pts[:, :2].mean(axis=0)), 0.0)
    pts, inv = np.unique(np.round(pts - origin, 5), axis=0,
                         return_inverse=True)
    rep = _groups(tree_cls(pts).query_pairs(0.001, output_type="ndarray"),
                  len(pts))
    tri = rep[inv.reshape(-1, 3)]
    p = pts[tri][:, :, :2]
    u, v = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
    area2 = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    flip = area2 < 0
    tri[flip] = tri[flip][:, [0, 2, 1]]
    keep = np.abs(area2) > 1e-7
    tri = tri[keep]
    _, once = np.unique(np.sort(tri, axis=1), axis=0, return_index=True)
    tri = tri[np.sort(once)]
    if not len(tri):
        raise TinError("The TIN has no usable triangles.")
    return pts + origin, tri, int((~keep).sum())


def overlapping_edges(tri):
    """Edges shared by more than two triangles (a sign of overlaps)."""
    _, n = np.unique(_edge_keys(tri, int(tri.max()) + 1),
                     return_counts=True)
    return int((n > 2).sum())


def level_mismatch(xy, z):
    """How badly triangle corners at the same place disagree in level."""
    _, inv = np.unique(np.round(xy.reshape(-1, 2), 3), axis=0,
                       return_inverse=True)
    inv, z = inv.ravel(), z.ravel()
    low = np.full(inv.max() + 1, np.inf)
    high = -low
    np.minimum.at(low, inv, z)
    np.maximum.at(high, inv, z)
    return float((high - low).mean())


def tin_outline(xyz, tri):
    """Outer edges and holes of a TIN as polygons.

    Returns [[outer ring, hole, ...], ...], rings as (n, 2) arrays without
    the closing point. Triangles are anticlockwise, so an outer ring runs
    anticlockwise and a hole clockwise.
    """
    n = len(xyz)
    e = np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    key = e[:, 0] * n + e[:, 1]
    back = e[:, 1] * n + e[:, 0]
    edge = e[~np.isin(key, back)]
    nxt = {}
    for a, b in edge.tolist():
        nxt.setdefault(a, []).append(b)
    rings = []
    for start in list(nxt):
        while nxt.get(start):
            ring, cur = [start], nxt[start].pop()
            for _ in range(len(edge) + 1):
                if cur == start:
                    break
                ring.append(cur)
                if not nxt.get(cur):
                    break
                cur = nxt[cur].pop()
            if cur == start and len(ring) > 2:
                rings.append(xyz[ring, :2])
    area = [0.5 * float(np.sum(r[:, 0] * np.roll(r[:, 1], -1)
                               - np.roll(r[:, 0], -1) * r[:, 1]))
            for r in rings]
    shells = sorted([i for i, a in enumerate(area) if a > 0],
                    key=lambda i: area[i])
    out = {i: [rings[i]] for i in shells}
    for i, a in enumerate(area):
        if a >= 0:
            continue
        p = rings[i][:1]
        for s in shells:            # smallest shell that holds the hole
            if points_in_polygon(p, [rings[s]])[0]:
                out[s].append(rings[i])
                break
    return [out[i] for i in sorted(out, key=lambda i: -area[i])]


def tin_stats(xyz, tri):
    plan = full = 0.0
    for s in range(0, len(tri), 500000):
        p = xyz[tri[s:s + 500000]]
        n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        plan += float(np.abs(n[:, 2]).sum() / 2)
        full += float(np.linalg.norm(n, axis=1).sum() / 2)
    return {"nodes": len(xyz), "triangles": len(tri),
            "z_min": float(xyz[:, 2].min()), "z_max": float(xyz[:, 2].max()),
            "area_2d": plan, "area_3d": full}


# ----------------------------------------------------------------- grid

def tin_to_grid(xyz, tri, x0, y1, cell, ncols, nrows, progress=None):
    """Levels at cell centres (linear on each triangle), NaN outside.

    x0, y1 = top left corner of the grid; row 0 is the north row.
    """
    grid = np.full((nrows, ncols), np.nan)
    flat = grid.ravel()
    off = np.array([x0, y1, 0.0])
    for s in range(0, len(tri), 100000):
        if progress:
            progress(int(100 * s / len(tri)), "Sampling surface")
        p = (xyz[tri[s:s + 100000]] - off)
        px, py, pz = p[:, :, 0] / cell, -p[:, :, 1] / cell, p[:, :, 2]
        # plane z = z0 + gx (x - x0) + gy (y - y0) in cell units
        ux, uy = px[:, 1] - px[:, 0], py[:, 1] - py[:, 0]
        vx, vy = px[:, 2] - px[:, 0], py[:, 2] - py[:, 0]
        uz, vz = pz[:, 1] - pz[:, 0], pz[:, 2] - pz[:, 0]
        det = ux * vy - uy * vx
        det = np.where(det == 0, np.nan, det)
        gx, gy = (uz * vy - vz * uy) / det, (vz * ux - uz * vx) / det
        r0 = np.maximum(np.ceil(py.min(axis=1) - 0.5 - 1e-9), 0)
        r1 = np.minimum(np.floor(py.max(axis=1) - 0.5 + 1e-9), nrows - 1)
        own, row = _expand(r0.astype(np.int64), r1 - r0 + 1)
        if not len(own):
            continue
        yc = row + 0.5
        left = np.full(len(own), np.inf)
        right = np.full(len(own), -np.inf)
        for a, b in ((0, 1), (1, 2), (2, 0)):
            xa, ya = px[own, a], py[own, a]
            xb, yb = px[own, b], py[own, b]
            on = ((np.minimum(ya, yb) - 1e-9 <= yc)
                  & (np.maximum(ya, yb) + 1e-9 >= yc))
            level = np.abs(yb - ya) < 1e-12
            f = np.clip((yc - ya) / np.where(level, 1.0, yb - ya), 0, 1)
            x = xa + (xb - xa) * f
            left = np.where(on, np.minimum(left, x), left)
            right = np.where(on, np.maximum(right, x), right)
            flat_edge = on & level
            left = np.where(flat_edge, np.minimum(left, xb), left)
            right = np.where(flat_edge, np.maximum(right, xb), right)
        ok = right >= left
        own, row, left, right = own[ok], row[ok], left[ok], right[ok]
        c0 = np.maximum(np.ceil(left - 0.5 - 1e-9), 0)
        c1 = np.minimum(np.floor(right - 0.5 + 1e-9), ncols - 1)
        # work in blocks so that large triangles cannot exhaust memory
        size = np.cumsum(np.maximum(c1 - c0 + 1, 0))
        cuts = np.searchsorted(
            size, np.arange(4000000, size[-1] if len(size) else 0, 4000000))
        for part in np.split(np.arange(len(own)), cuts):
            k, col = _expand(c0[part].astype(np.int64),
                             c1[part] - c0[part] + 1)
            if not len(k):
                continue
            t, rw = own[part][k], row[part][k]
            z = (pz[t, 0] + gx[t] * (col + 0.5 - px[t, 0])
                 + gy[t] * (rw + 0.5 - py[t, 0]))
            good = np.isfinite(z)
            flat[(rw * ncols + col)[good]] = z[good]
    return grid


def sample_dem(arr, x0, y1, dx, dy, xs, ys):
    """Sample a north-up array on the grid xs (columns) by ys (rows).

    Between pixel centres this uses the same triangles as grid_tin, so
    a DEM and an exact surface made from it agree everywhere. Outside
    the triangles the pixel's own value is used.
    """
    h, w = arr.shape
    fx, fy = (xs - x0) / dx, (y1 - ys) / dy
    inx, iny = (fx >= 0) & (fx < w), (fy >= 0) & (fy < h)
    cn = np.clip(np.floor(fx).astype(int), 0, w - 1)
    rn = np.clip(np.floor(fy).astype(int), 0, h - 1)
    c = np.clip(np.floor(fx - 0.5).astype(int), 0, max(w - 2, 0))
    r = np.clip(np.floor(fy - 0.5).astype(int), 0, max(h - 2, 0))
    c2, r2 = np.minimum(c + 1, w - 1), np.minimum(r + 1, h - 1)
    u = fx - 0.5 - c
    out = np.empty((len(ys), len(xs)))
    for s in range(0, len(ys), 512):
        k = slice(s, s + 512)
        v = (fy[k] - 0.5 - r[k])[:, None]
        za, zb = arr[np.ix_(r[k], c)], arr[np.ix_(r[k], c2)]
        zc, zd = arr[np.ix_(r2[k], c)], arr[np.ix_(r2[k], c2)]
        with np.errstate(invalid="ignore"):
            main = np.abs(za - zd) <= np.abs(zb - zc)
        main |= np.isnan(zb) | np.isnan(zc)
        z = np.where(
            main,
            np.where(v >= u, za + v * (zc - za) + u * (zd - zc),
                     za + u * (zb - za) + v * (zd - zb)),
            np.where(u + v <= 1, za + u * (zb - za) + v * (zc - za),
                     zd + (1 - u) * (zc - zd) + (1 - v) * (zb - zd)))
        z[(v[:, 0] < 0) | (v[:, 0] > 1)] = np.nan
        z[:, (u < 0) | (u > 1)] = np.nan
        out[k] = np.where(np.isfinite(z), z, arr[np.ix_(rn[k], cn)])
    out[~iny] = np.nan
    out[:, ~inx] = np.nan
    return out


def polygon_cover(polygons, x0, y1, cell, ncols, nrows):
    """Share of each cell inside the polygons.

    Cells near the boundary use 16 x 16 test points, others the centre.
    """
    cover = np.zeros((nrows, ncols), dtype=np.float32)
    xs = x0 + (np.arange(ncols) + 0.5) * cell
    for s in range(0, nrows, 512):
        ys = y1 - (np.arange(s, min(s + 512, nrows)) + 0.5) * cell
        gx, gy = np.meshgrid(xs, ys)
        cover[s:s + 512] = points_in_any(
            np.column_stack([gx.ravel(), gy.ravel()]),
            polygons).reshape(gx.shape)
    edge = np.zeros((nrows + 2, ncols + 2), dtype=bool)
    for rings in polygons:
        for ring in rings:
            p = (np.asarray(ring, dtype=float) - (x0, y1)) / (cell, -cell)
            d = np.roll(p, -1, axis=0) - p
            n = np.ceil(np.abs(d).max(axis=1) * 2).astype(np.int64) + 1
            own, k = _expand(np.zeros(len(n), dtype=np.int64), n)
            at = np.floor(p[own] + d[own] * (k / n[own])[:, None])
            at = at.astype(np.int64) + 1
            ok = ((at >= 0) & (at < (ncols + 2, nrows + 2))).all(axis=1)
            edge[at[ok, 1], at[ok, 0]] = True
    wide = edge.copy()
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            wide |= np.roll(edge, (dr, dc), axis=(0, 1))
    rows, cols = np.nonzero(wide[1:-1, 1:-1])
    off = (np.arange(16) + 0.5) / 16
    ox, oy = (v.ravel() for v in np.meshgrid(off, off))
    for s in range(0, len(rows), 8000):
        r, c = rows[s:s + 8000], cols[s:s + 8000]
        pts = np.column_stack([(x0 + (c[:, None] + ox) * cell).ravel(),
                               (y1 - (r[:, None] + oy) * cell).ravel()])
        cover[r, c] = points_in_any(pts, polygons).reshape(
            len(r), -1).mean(axis=1)
    return cover


def cut_fill(base, design, cell, cover=None):
    """Volumes between two grids. Depth = design - base, so fill is +.

    Returns (result dict, depth grid, weight grid). The weight is the
    share of each cell that counts.
    """
    depth = design - base
    weight = np.isfinite(depth) * 1.0
    if cover is not None:
        weight *= cover
        depth = np.where(cover > 0, depth, np.nan)
    d = np.nan_to_num(depth, nan=0.0)
    area = cell * cell
    cut, fill = d < -0.001, d > 0.001
    res = {"cut_volume": float(-(d * weight)[d < 0].sum() * area) + 0.0,
           "fill_volume": float((d * weight)[d > 0].sum() * area),
           "cut_area": float(weight[cut].sum() * area),
           "fill_area": float(weight[fill].sum() * area),
           "total_area": float(weight.sum() * area),
           "max_cut": float(max(-d.min(), 0)) + 0.0 if d.size else 0.0,
           "max_fill": float(max(d.max(), 0)) if d.size else 0.0,
           "cell": cell}
    res["net_volume"] = res["cut_volume"] - res["fill_volume"]
    if cover is not None:
        res["missing_area"] = float(cover.sum() * area) - res["total_area"]
    return res, depth, weight


# --------------------------------------------------------- depth ranges

MAX_RANGES = 60


def make_ranges(low, high, method, value):
    """Depth ranges [(from, to)] covering low..high.

    method "interval": ranges value apart on whole multiples of it.
    method "count": value ranges in cut and value ranges in fill.
    0 is always a range edge, so no range mixes cut and fill.
    """
    low, high = min(low, 0.0), max(high, 0.0)
    if low < 0:
        low = math.floor(low * 1000 - 1e-6) / 1000
    if high > 0:
        high = math.ceil(high * 1000 + 1e-6) / 1000
    if high - low < 0.002:
        low, high = -0.001, 0.001
    if method == "interval":
        a = math.floor(low / value + 1e-9)
        b = math.ceil(high / value - 1e-9)
        if b - a > MAX_RANGES:
            raise TinError("That interval gives {} ranges. Use a larger "
                           "interval.".format(b - a))
        edges = [round(k * value, 6) for k in range(a, max(b, a + 1) + 1)]
    else:
        n = int(value)
        edges = []
        if low < 0:
            edges += [round(low * (1 - k / n), 6) for k in range(n)]
        edges.append(0.0)
        if high > 0:
            edges += [round(high * k / n, 6) for k in range(1, n + 1)]
    return list(zip(edges[:-1], edges[1:]))


def range_stats(depth, weight, cell, ranges):
    """Area and volume in each range.

    A range includes its From depth; the last includes its To depth too.
    Volumes are positive for cut and fill alike. Returns
    ([(area, volume)], area outside every range).
    """
    good = np.isfinite(depth) & (weight > 0)
    d, w = depth[good], weight[good]
    size = cell * cell
    used = np.zeros(len(d), dtype=bool)
    out = []
    top = max((r[1] for r in ranges), default=0.0)
    for low, high in ranges:
        hit = (d >= low) & ((d < high) | ((d == high) & (high == top)))
        hit &= ~used
        used |= hit
        out.append((float(w[hit].sum() * size),
                    float(np.abs(d[hit] * w[hit]).sum() * size)))
    return out, float(w[~used].sum() * size)


# ------------------------------------------------------------- contours

def contours(xyz, tri, interval, progress=None):
    """Exact TIN contours. Returns [(level, (n, 2) array)]."""
    z = xyz[:, 2][tri]
    nudge = 1e-7       # a contour never runs exactly through a node
    k0 = np.ceil((z.min(axis=1) - nudge) / interval)
    k1 = np.floor((z.max(axis=1) - nudge) / interval)
    total = float(np.maximum(k1 - k0 + 1, 0).sum())
    if total > 4000000:
        raise TinError("That interval gives {:,.0f} contour pieces. Use a "
                       "larger interval.".format(total))
    own, k = _expand(k0.astype(np.int64), k1 - k0 + 1)
    out = []
    if not len(own):
        return out
    order = np.argsort(k, kind="stable")
    own, k = own[order], k[order]
    levels, first = np.unique(k, return_index=True)
    ends = np.append(first[1:], len(k))
    n = len(xyz)
    for i, (lv, s, e) in enumerate(zip(levels, first, ends)):
        if progress and i % 10 == 0:
            progress(int(100 * i / len(levels)), "Drawing contours")
        t = tri[own[s:e]]
        h = float(lv) * interval + nudge
        up = xyz[t, 2] > h
        pair = np.stack([t, np.roll(t, -1, axis=1)], axis=2)
        cross = up != np.roll(up, -1, axis=1)
        ok = cross.sum(axis=1) == 2
        ed = np.sort(pair[ok][cross[ok]], axis=1)
        a, b = xyz[ed[:, 0]], xyz[ed[:, 1]]
        f = ((h - a[:, 2]) / (b[:, 2] - a[:, 2]))[:, None]
        key = ed[:, 0] * n + ed[:, 1]
        uniq, idx, inv = np.unique(key, return_index=True,
                                   return_inverse=True)
        pts = (a[:, :2] + (b[:, :2] - a[:, :2]) * f)[idx]
        for chain in _chains(inv.reshape(-1, 2), len(uniq)):
            line = pts[chain]
            step = np.abs(np.diff(line, axis=0)).max(axis=1) > 1e-6
            line = line[np.append(True, step)]
            if len(line) > 1:
                out.append((round(float(lv) * interval, 6), line))
    return out


def _chains(links, n):
    """Join two-ended links into lines; every node has 1 or 2 links."""
    nbr = [[] for _ in range(n)]
    for a, b in links.tolist():
        nbr[a].append(b)
        nbr[b].append(a)
    seen = [False] * n
    ends = [i for i in range(n) if len(nbr[i]) == 1]
    for start in ends + list(range(n)):
        if seen[start]:
            continue
        chain, cur = [start], start
        seen[start] = True
        while True:
            ahead = [v for v in nbr[cur] if not seen[v]]
            if not ahead:
                break
            cur = ahead[0]
            seen[cur] = True
            chain.append(cur)
        if len(chain) > 2 and len(nbr[start]) == 2 and start in nbr[cur]:
            chain.append(start)
        yield chain
