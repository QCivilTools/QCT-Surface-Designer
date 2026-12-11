"""
geometry_lines.py

Dependency-free (numpy only) engine for 3D lines on a TIN: drapes 2D
polylines onto the surface, gives exact sections, and finds strings
(grade breaks) along triangle edges.

A TIN is planar inside each triangle, so the exact surface profile along
a line only changes slope where the line crosses a triangle edge. The
engine therefore places a vertex at every edge crossing, keeps the
input vertices, and can add regular interval points. Sections of the
line that fall outside the TIN are dropped, splitting the string into
parts.
"""
import math

import numpy as np

_EPS = 1e-9


class TinIndex:
    """Triangles plus a uniform grid index for fast spatial lookup."""

    def __init__(self, triangles):
        """triangles: array-like (N, 3, 3) of x, y, z per corner."""
        tri = np.asarray(triangles, dtype=float)
        if tri.ndim != 3 or tri.shape[1:] != (3, 3) or len(tri) == 0:
            raise ValueError("The TIN has no triangles.")
        # Drop degenerate (zero-area) triangles: they carry no surface.
        x0, y0 = tri[:, 0, 0], tri[:, 0, 1]
        area2 = ((tri[:, 1, 0] - x0) * (tri[:, 2, 1] - y0)
                 - (tri[:, 2, 0] - x0) * (tri[:, 1, 1] - y0))
        keep = np.abs(area2) > _EPS * _EPS
        tri = tri[keep]
        if len(tri) == 0:
            raise ValueError("The TIN has no triangles with area.")
        self.tri = tri
        self.xmin = tri[:, :, 0].min(axis=1)
        self.xmax = tri[:, :, 0].max(axis=1)
        self.ymin = tri[:, :, 1].min(axis=1)
        self.ymax = tri[:, :, 1].max(axis=1)
        self.extent = (float(self.xmin.min()), float(self.ymin.min()),
                       float(self.xmax.max()), float(self.ymax.max()))
        size = np.maximum(self.xmax - self.xmin, self.ymax - self.ymin)
        cell = float(np.median(size)) * 2.0
        if not cell > 0:
            cell = max(self.extent[2] - self.extent[0],
                       self.extent[3] - self.extent[1], 1.0) / 100.0
        # Keep the grid to a sensible number of cells.
        span = max(self.extent[2] - self.extent[0],
                   self.extent[3] - self.extent[1])
        cell = max(cell, span / 4000.0)
        self.cell = cell
        self._build_grid()

    def _build_grid(self):
        x0, y0 = self.extent[0], self.extent[1]
        c = self.cell
        ix0 = np.floor((self.xmin - x0) / c).astype(np.int64)
        ix1 = np.floor((self.xmax - x0) / c).astype(np.int64)
        iy0 = np.floor((self.ymin - y0) / c).astype(np.int64)
        iy1 = np.floor((self.ymax - y0) / c).astype(np.int64)
        self.nx = int(ix1.max()) + 2
        keys = []
        ids = []
        all_ids = np.arange(len(self.tri))
        small_span = 3
        small = ((ix1 - ix0) < small_span) & ((iy1 - iy0) < small_span)
        # Most triangles cover only a few cells: vectorised.
        for dx in range(small_span):
            mx = small & (ix0 + dx <= ix1)
            for dy in range(small_span):
                m = mx & (iy0 + dy <= iy1)
                if not m.any():
                    continue
                keys.append((iy0[m] + dy) * self.nx + ix0[m] + dx)
                ids.append(all_ids[m])
        # Few long triangles (e.g. slivers on the hull): one at a time.
        for k in np.nonzero(~small)[0]:
            gx, gy = np.meshgrid(np.arange(ix0[k], ix1[k] + 1),
                                 np.arange(iy0[k], iy1[k] + 1))
            cells = (gy * self.nx + gx).ravel()
            keys.append(cells)
            ids.append(np.full(len(cells), k, dtype=np.int64))
        keys = np.concatenate(keys)
        ids = np.concatenate(ids)
        order = np.argsort(keys, kind="stable")
        self._keys = keys[order]
        self._ids = ids[order]

    def _cells_ids(self, cell_keys):
        """Triangle ids in the given grid cells (unique)."""
        cell_keys = np.unique(np.asarray(cell_keys, dtype=np.int64))
        lo = np.searchsorted(self._keys, cell_keys, side="left")
        hi = np.searchsorted(self._keys, cell_keys, side="right")
        parts = [self._ids[a:b] for a, b in zip(lo, hi) if b > a]
        if not parts:
            return np.empty(0, dtype=np.int64)
        return np.unique(np.concatenate(parts))

    def _cell_key(self, x, y):
        ix = math.floor((x - self.extent[0]) / self.cell)
        iy = math.floor((y - self.extent[1]) / self.cell)
        return iy * self.nx + ix

    def candidates_near_point(self, x, y):
        return self._cells_ids([self._cell_key(x, y)])

    def candidates_in_box(self, x, y, radius):
        """Triangles in the grid cells within `radius` of (x, y)."""
        c = self.cell
        ix0 = math.floor((x - radius - self.extent[0]) / c)
        ix1 = math.floor((x + radius - self.extent[0]) / c)
        iy0 = math.floor((y - radius - self.extent[1]) / c)
        iy1 = math.floor((y + radius - self.extent[1]) / c)
        if (ix1 - ix0 + 1) * (iy1 - iy0 + 1) > 250000:
            raise ValueError("Zoom in further to pick a string.")
        gx, gy = np.meshgrid(np.arange(ix0, ix1 + 1),
                             np.arange(iy0, iy1 + 1))
        return self._cells_ids((gy * self.nx + gx).ravel())

    def candidates_along_segment(self, ax, ay, bx, by):
        """Conservative set of triangles a segment may touch."""
        length = math.hypot(bx - ax, by - ay)
        n = max(1, int(math.ceil(length / (self.cell * 0.5))))
        t = np.linspace(0.0, 1.0, n + 1)
        xs = ax + (bx - ax) * t
        ys = ay + (by - ay) * t
        ix = np.floor((xs - self.extent[0]) / self.cell).astype(np.int64)
        iy = np.floor((ys - self.extent[1]) / self.cell).astype(np.int64)
        keys = []
        for ddx in (-1, 0, 1):
            for ddy in (-1, 0, 1):
                keys.append((iy + ddy) * self.nx + ix + ddx)
        return self._cells_ids(np.concatenate(keys))

    def z_at(self, x, y, cand=None):
        """Surface elevation at (x, y), or None outside the TIN."""
        if cand is None:
            cand = self.candidates_near_point(x, y)
        if len(cand) == 0:
            return None
        t = self.tri[cand]
        x1, y1, z1 = t[:, 0, 0], t[:, 0, 1], t[:, 0, 2]
        x2, y2, z2 = t[:, 1, 0], t[:, 1, 1], t[:, 1, 2]
        x3, y3, z3 = t[:, 2, 0], t[:, 2, 1], t[:, 2, 2]
        det = (y2 - y3) * (x1 - x3) + (x3 - x2) * (y1 - y3)
        l1 = ((y2 - y3) * (x - x3) + (x3 - x2) * (y - y3)) / det
        l2 = ((y3 - y1) * (x - x3) + (x1 - x3) * (y - y3)) / det
        l3 = 1.0 - l1 - l2
        tol = -1e-9
        inside = (l1 >= tol) & (l2 >= tol) & (l3 >= tol)
        if not inside.any():
            return None
        k = int(np.argmax(inside))
        return float(l1[k] * z1[k] + l2[k] * z2[k] + l3[k] * z3[k])


def _segment_crossings(index, ax, ay, bx, by):
    """Edge crossings along segment A->B as list of (t, z)."""
    cand = index.candidates_along_segment(ax, ay, bx, by)
    if len(cand) == 0:
        return [], cand
    t = index.tri[cand]
    dx, dy = bx - ax, by - ay
    out = []
    for i, j in ((0, 1), (1, 2), (2, 0)):
        px, py, pz = t[:, i, 0], t[:, i, 1], t[:, i, 2]
        qx, qy, qz = t[:, j, 0], t[:, j, 1], t[:, j, 2]
        ex, ey = qx - px, qy - py
        den = dx * ey - dy * ex
        ok = np.abs(den) > _EPS
        den_safe = np.where(ok, den, 1.0)
        wx, wy = px - ax, py - ay
        s = (wx * ey - wy * ex) / den_safe      # along segment
        u = (wx * dy - wy * dx) / den_safe      # along edge
        lo, hi = -1e-12, 1.0 + 1e-12
        m = ok & (s >= lo) & (s <= hi) & (u >= lo) & (u <= hi)
        if m.any():
            uu = np.clip(u[m], 0.0, 1.0)
            zz = pz[m] + (qz[m] - pz[m]) * uu
            ss = np.clip(s[m], 0.0, 1.0)
            out.extend(zip(ss.tolist(), zz.tolist()))
    return out, cand


def drape_polyline(index, xy, interval=0.0, z_tolerance=0.0,
                   chainage=False):
    """Drape one 2D polyline on the TIN.

    xy: sequence of (x, y) vertices.
    interval: add a point every `interval` metres along the line (0 = off).
    z_tolerance: drop vertices whose elevation lies within this distance
        of the straight grade between their neighbours (0 = keep all).

    Returns a list of parts; each part is a list of (x, y, z) with at
    least two points, or (x, y, z, distance along the line) when chainage
    is True. Parts are separated where the line leaves the TIN.
    """
    pts = [(float(p[0]), float(p[1])) for p in xy]
    # Remove consecutive duplicates.
    clean = [pts[0]] if pts else []
    for p in pts[1:]:
        if math.hypot(p[0] - clean[-1][0], p[1] - clean[-1][1]) > 1e-9:
            clean.append(p)
    if len(clean) < 2:
        return []

    # Each station: (chainage, x, y, z or None, is_crossing)
    stations = []
    chain0 = 0.0
    for si in range(len(clean) - 1):
        ax, ay = clean[si]
        bx, by = clean[si + 1]
        seg_len = math.hypot(bx - ax, by - ay)
        crossings, cand = _segment_crossings(index, ax, ay, bx, by)
        local = [(s, z) for s, z in crossings]
        local.append((0.0, None))
        local.append((1.0, None))
        if interval and interval > 0:
            first = math.ceil(chain0 / interval - 1e-9) * interval
            c = first
            while c < chain0 + seg_len - 1e-9:
                if c > chain0 + 1e-9:
                    local.append(((c - chain0) / seg_len, None))
                c += interval
        local.sort(key=lambda v: (v[0], v[1] is None))
        merged = []
        tol_s = 1e-6 / max(seg_len, 1e-6)
        for s, z in local:
            if merged and abs(s - merged[-1][0]) <= tol_s:
                if merged[-1][1] is None and z is not None:
                    merged[-1] = (merged[-1][0], z)
                continue
            merged.append((s, z))
        for k, (s, z) in enumerate(merged):
            if si > 0 and k == 0:
                # Shared vertex with previous segment; keep any Z found.
                if z is not None and stations[-1][3] is None:
                    st = stations[-1]
                    stations[-1] = (st[0], st[1], st[2], z, True)
                continue
            x = ax + (bx - ax) * s
            y = ay + (by - ay) * s
            if z is None:
                z = index.z_at(x, y, cand)
                crossing = False
            else:
                crossing = True
            stations.append((chain0 + s * seg_len, x, y, z, crossing))
        chain0 += seg_len

    # Split into parts where the line is outside the TIN.
    parts = []
    current = []
    for i, st in enumerate(stations):
        if st[3] is None:
            if len(current) >= 2:
                parts.append(current)
            current = []
            continue
        if current:
            prev = stations[i - 1]
            mx = (prev[1] + st[1]) / 2.0
            my = (prev[2] + st[2]) / 2.0
            if index.z_at(mx, my) is None:
                if len(current) >= 2:
                    parts.append(current)
                current = []
        current.append(st)
    if len(current) >= 2:
        parts.append(current)

    result = []
    for part in parts:
        p3 = [(st[1], st[2], st[3], st[0]) for st in part]
        if z_tolerance and z_tolerance > 0:
            p3 = _thin(p3, z_tolerance)
        if chainage:
            result.append(p3)
        else:
            result.append([(x, y, z) for x, y, z, _c in p3])
    return result


def _thin(points, tol):
    """Drop points that sit on the grade between kept neighbours."""
    if len(points) <= 2:
        return points
    kept = [points[0]]
    for i in range(1, len(points) - 1):
        a = kept[-1]
        b = points[i]
        c = points[i + 1]
        span = c[3] - a[3]
        if span <= 0:
            kept.append(b)
            continue
        z_line = a[2] + (c[2] - a[2]) * (b[3] - a[3]) / span
        # Also keep plan bends: only thin points on a straight plan line.
        cross = ((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
        plan_off = abs(cross) / \
            max(math.hypot(c[0] - a[0], c[1] - a[1]), 1e-12)
        if abs(b[2] - z_line) > tol or plan_off > 1e-6:
            kept.append(b)
    kept.append(points[-1])
    return kept


def part_stats(part):
    """Lengths and elevation summary of one 3D part."""
    l2 = 0.0
    l3 = 0.0
    for (x1, y1, z1), (x2, y2, z2) in zip(part[:-1], part[1:]):
        d = math.hypot(x2 - x1, y2 - y1)
        l2 += d
        l3 += math.sqrt(d * d + (z2 - z1) ** 2)
    zs = [p[2] for p in part]
    return {
        "len_2d": l2,
        "len_3d": l3,
        "z_start": zs[0],
        "z_end": zs[-1],
        "z_min": min(zs),
        "z_max": max(zs),
        "n_vertices": len(part),
    }


def fan_triangles(ring):
    """Split a polygon ring (list of (x, y, z), not closed) into triangles."""
    if len(ring) < 3:
        return []
    return [(ring[0], ring[i], ring[i + 1]) for i in range(1, len(ring) - 1)]


# --------------------------------------------------------------------------
# String extraction from the TIN's own edges
# --------------------------------------------------------------------------

_BOUNDARY_BREAK = 180.0   # grade-break value given to TIN boundary edges


def _wrap(a):
    """Wrap an angle in radians to (-pi, pi]."""
    return (a + math.pi) % (2.0 * math.pi) - math.pi


class TinTopology:
    """Shared vertices, unique edges and grade breaks of a TinIndex.

    A string in a TIN is a chain of triangle edges that runs on smoothly
    from vertex to vertex (a kerb, lip, edge of seal, batter toe...).
    Each edge gets a grade-break angle: the angle in degrees between the
    planes of its two triangles (0 = same plane). Boundary edges get 180.
    """

    def __init__(self, index, merge_tol=1e-3):
        self.index = index
        tri = index.tri
        n = len(tri)
        xy = tri[:, :, :2].reshape(-1, 2)
        z = tri[:, :, 2].reshape(-1)
        key = np.round(xy / merge_tol).astype(np.int64)
        _u, first, inv = np.unique(key, axis=0, return_index=True,
                                   return_inverse=True)
        inv = np.asarray(inv).reshape(-1)
        self.vx = xy[first, 0]
        self.vy = xy[first, 1]
        self.vz = z[first]
        nv = len(first)
        tv = inv.reshape(-1, 3)
        valid = ((tv[:, 0] != tv[:, 1]) & (tv[:, 1] != tv[:, 2])
                 & (tv[:, 0] != tv[:, 2]))

        a = tv
        b = tv[:, [1, 2, 0]]
        lo = np.minimum(a, b).ravel()
        hi = np.maximum(a, b).ravel()
        tri_of = np.repeat(np.arange(n), 3)
        hvalid = np.repeat(valid, 3)
        ekey = lo.astype(np.int64) * nv + hi
        ukeys, e_inv, counts = np.unique(ekey[hvalid], return_inverse=True,
                                         return_counts=True)
        e_inv = np.asarray(e_inv).reshape(-1)
        self.ea = (ukeys // nv).astype(np.int64)
        self.eb = (ukeys % nv).astype(np.int64)
        ne = len(ukeys)
        tri_edges = np.full(3 * n, -1, dtype=np.int64)
        tri_edges[hvalid] = e_inv
        self.tri_edges = tri_edges.reshape(-1, 3)

        # Triangles each side of every edge.
        order = np.argsort(e_inv, kind="stable")
        starts = np.concatenate([[0], np.cumsum(counts)[:-1]])
        tv_tri = tri_of[hvalid]
        t1 = tv_tri[order[starts]]
        has2 = counts >= 2
        t2 = np.full(ne, -1, dtype=np.int64)
        t2[has2] = tv_tri[order[starts[has2] + 1]]

        # Upward unit normals per triangle.
        p0 = np.stack([self.vx[tv[:, 0]], self.vy[tv[:, 0]],
                       self.vz[tv[:, 0]]], axis=1)
        p1 = np.stack([self.vx[tv[:, 1]], self.vy[tv[:, 1]],
                       self.vz[tv[:, 1]]], axis=1)
        p2 = np.stack([self.vx[tv[:, 2]], self.vy[tv[:, 2]],
                       self.vz[tv[:, 2]]], axis=1)
        nrm = np.cross(p1 - p0, p2 - p0)
        nrm[nrm[:, 2] < 0] *= -1.0
        ln = np.linalg.norm(nrm, axis=1)
        ln[ln == 0] = 1.0
        nrm /= ln[:, None]
        brk = np.full(ne, _BOUNDARY_BREAK)
        dots = np.clip(np.einsum("ij,ij->i", nrm[t1[has2]], nrm[t2[has2]]),
                       -1.0, 1.0)
        brk[has2] = np.degrees(np.arccos(dots))
        self.grade_break = brk
        self.is_boundary = ~has2

        # Edges at each vertex (CSR).
        ends = np.concatenate([self.ea, self.eb])
        eids = np.concatenate([np.arange(ne), np.arange(ne)])
        o = np.argsort(ends, kind="stable")
        self._v_edges = eids[o]
        self._v_start = np.searchsorted(ends[o], np.arange(nv + 1))
        self.edge_count = ne

    # ---------------------------------------------------------- helpers
    def edges_at(self, v):
        return self._v_edges[self._v_start[v]:self._v_start[v + 1]]

    def other_end(self, e, v):
        return int(self.eb[e]) if int(self.ea[e]) == v else int(self.ea[e])

    def heading(self, v, w):
        return math.atan2(self.vy[w] - self.vy[v], self.vx[w] - self.vx[v])

    def nearest_edge(self, x, y, radius):
        """Edge id nearest to (x, y) within radius, or None.

        Among edges almost as near as the nearest, the one with the
        biggest grade break is chosen.
        """
        cand = self.index.candidates_in_box(x, y, radius)
        if len(cand) == 0:
            return None
        eids = np.unique(self.tri_edges[cand].ravel())
        eids = eids[eids >= 0]
        if len(eids) == 0:
            return None
        ax, ay = self.vx[self.ea[eids]], self.vy[self.ea[eids]]
        bx, by = self.vx[self.eb[eids]], self.vy[self.eb[eids]]
        dx, dy = bx - ax, by - ay
        ll = dx * dx + dy * dy
        ll[ll == 0] = 1.0
        t = np.clip(((x - ax) * dx + (y - ay) * dy) / ll, 0.0, 1.0)
        d = np.hypot(ax + t * dx - x, ay + t * dy - y)
        k = int(np.argmin(d))
        if d[k] > radius:
            return None
        # Near a vertex several edges are about as close; a string is a
        # grade break, so take the one with the biggest break.
        close = np.nonzero(d <= d[k] + radius * 0.2)[0]
        k = close[int(np.argmax(self.grade_break[eids[close]]))]
        return int(eids[k])

    def _score(self, e_from, e_to, dev_deg):
        """Lower is better: plan deviation plus grade-break difference."""
        return dev_deg + abs(self.grade_break[e_to] - self.grade_break[e_from])

    # ------------------------------------------------------------- pick
    def trace(self, e0, max_dev=30.0, used=None, allowed=None):
        """Follow the string through edge e0 both ways.

        At each vertex the walk takes the edge that best continues the
        line's direction and curvature, and has a similar grade break.
        It stops where no edge turns less than max_dev degrees from the
        expected direction, at a vertex it has already passed, or where
        it closes back on its start.

        Returns (vertex ids, closed, edge ids).
        """
        used = set() if used is None else used
        used.add(e0)
        a, b = int(self.ea[e0]), int(self.eb[e0])
        fwd, closed, e_f = self._walk(a, b, e0, max_dev, used, a,
                                      allowed=allowed)
        if closed:
            return [a, b] + fwd, True, [e0] + e_f
        back, _c, e_b = self._walk(b, a, e0, max_dev, used, None,
                                   stop_at=set([b] + fwd), allowed=allowed)
        verts = list(reversed(back)) + [a, b] + fwd
        return verts, False, list(reversed(e_b)) + [e0] + e_f

    def _walk(self, prev_v, v, e_prev, max_dev, used, start_v,
              stop_at=None, allowed=None):
        path = []
        edges = []
        seen = {prev_v, v} | (stop_at or set())
        heading = self.heading(prev_v, v)
        prev_turn = 0.0
        max_rad = math.radians(max_dev)
        while True:
            best = None
            for e in self.edges_at(v):
                e = int(e)
                if e in used or (allowed is not None and not allowed[e]):
                    continue
                w = self.other_end(e, v)
                if w in seen and w != start_v:
                    continue
                ang = self.heading(v, w)
                turn = _wrap(ang - heading)
                if abs(turn) > math.radians(120.0):
                    continue
                dev = abs(_wrap(turn - prev_turn))
                if dev > max_rad:
                    continue
                score = self._score(e_prev, e, math.degrees(dev))
                if best is None or score < best[0]:
                    best = (score, e, w, ang, turn)
            if best is None:
                return path, False, edges
            _s, e, w, ang, turn = best
            used.add(e)
            edges.append(e)
            if w == start_v:
                return path, True, edges
            path.append(w)
            seen.add(w)
            # Carry curvature on, but limit it so one kink does not
            # steer the rest of the walk.
            prev_turn = max(-max_rad, min(max_rad, turn))
            heading = ang
            e_prev = e
            v = w

    # -------------------------------------------------------------- all
    def extract_all(self, min_break=2.0, max_dev=30.0, include_boundary=False,
                    min_length=0.0, progress=None, min_vertices=3):
        """Chain every grade-break edge into strings.

        Edges whose grade break is at least min_break degrees (and TIN
        boundary edges if asked) are joined vertex by vertex, pairing the
        edges that run on most smoothly (deviation up to max_dev).
        Returns [(vertex ids, closed)].
        """
        cand = self.grade_break >= min_break
        if not include_boundary:
            cand &= ~self.is_boundary
        cand_ids = np.nonzero(cand)[0]
        if progress:
            progress("%d grade-break edges found" % len(cand_ids))
        # Strongest grade breaks first, so main strings are traced
        # before weaker ones can claim their edges.
        order = cand_ids[np.argsort(-self.grade_break[cand_ids],
                                    kind="stable")]
        used = set()
        strings = []
        for n, e in enumerate(order):
            e = int(e)
            if e in used:
                continue
            vs, closed, _es = self.trace(e, max_dev, used, allowed=cand)
            strings.append((vs, closed))
            if progress and n and n % 20000 == 0:
                progress("Tracing: %d of %d edges" % (n, len(order)))

        out = []
        for vs, closed in strings:
            if closed and vs[0] != vs[-1]:
                vs = vs + [vs[0]]
            if min_length > 0 and self.length_2d(vs) < min_length:
                continue
            if len(set(vs)) < min_vertices:
                continue
            out.append((vs, closed))
        return out

    # ------------------------------------------------------------ output
    def length_2d(self, verts):
        x = self.vx[verts]
        y = self.vy[verts]
        return float(np.hypot(np.diff(x), np.diff(y)).sum())

    def coords(self, verts, closed=False, z_tolerance=0.0):
        """[(x, y, z)] for a vertex chain, optionally thinned."""
        vs = list(verts)
        if closed and vs[0] != vs[-1]:
            vs.append(vs[0])
        pts = []
        chain = 0.0
        for i, v in enumerate(vs):
            if i > 0:
                p = vs[i - 1]
                chain += math.hypot(self.vx[v] - self.vx[p],
                                    self.vy[v] - self.vy[p])
            pts.append((float(self.vx[v]), float(self.vy[v]),
                        float(self.vz[v]), chain))
        if z_tolerance and z_tolerance > 0:
            pts = _thin(pts, z_tolerance)
        return [(x, y, z) for x, y, z, _c in pts]


# --------------------------------------------------------------------------
# DXF 3D faces
# --------------------------------------------------------------------------

def read_dxf_3dfaces(path):
    """Triangles from the 3DFACE entities of an ASCII DXF file.

    Only the ENTITIES section is read (faces inside block definitions
    are not). A four-sided face is split into two triangles.
    Returns (triangles, info) with info = {"faces": n, "layers": set}.
    """
    with open(path, "rb") as fb:
        if fb.read(22).startswith(b"AutoCAD Binary DXF"):
            raise ValueError("Binary DXF files are not supported. Save the "
                             "drawing as an ASCII DXF.")
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    tris = []
    layers = set()
    faces = 0
    in_entities = False
    section_next = False
    face = None
    n = len(lines) - 1
    i = 0
    while i < n:
        try:
            code = int(lines[i].strip())
        except ValueError:
            i += 1          # out of step: resynchronise
            continue
        val = lines[i + 1].strip()
        i += 2
        if code == 0:
            if face is not None:
                faces += _add_face(face, tris)
                layers.add(face.get("layer", "0"))
                face = None
            if val == "SECTION":
                section_next = True
            elif val == "ENDSEC":
                in_entities = False
            elif val == "3DFACE" and in_entities:
                face = {}
            continue
        if code == 2 and section_next:
            in_entities = val == "ENTITIES"
            section_next = False
            continue
        if face is not None:
            if code == 8:
                face["layer"] = val
            elif 10 <= code <= 13 or 20 <= code <= 23 or 30 <= code <= 33:
                try:
                    face[code] = float(val)
                except ValueError:
                    pass
    if face is not None:
        faces += _add_face(face, tris)
        layers.add(face.get("layer", "0"))
    return tris, {"faces": faces, "layers": layers}


def _add_face(face, tris):
    try:
        v = [(face[10 + k], face[20 + k], face[30 + k]) for k in range(3)]
    except KeyError:
        return 0
    v4 = (face.get(13, v[2][0]), face.get(23, v[2][1]), face.get(33, v[2][2]))
    tris.append(v)
    if v4 != v[2] and v4 != v[0]:
        tris.append([v[0], v[2], v4])
    return 1
