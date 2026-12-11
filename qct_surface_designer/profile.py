"""Long and cross sections along an alignment (no widgets).

A section of a TIN surface is exact: it has a level at every triangle
edge the line crosses, plus the alignment vertices and any extra points
asked for. A DEM is sampled the same way the Earthworks tab reads it.
"""
import csv
import math

import numpy as np
from qgis.core import QgsProject, QgsRectangle

from . import core
from . import geometry_lines as lines
from .geometry_tin import TinError

COLOURS = ("#1565C0", "#C62828", "#2E7D32", "#6A1B9A", "#EF6C00",
           "#00838F", "#5D4037", "#AD1457")
MAX_POINTS = 400000         # samples in one section run


def clean_line(xy):
    """Drop repeated vertices; returns an (n, 2) array."""
    pts = np.asarray(xy, dtype=float).reshape(-1, 2)
    keep = np.append(True, np.hypot(*np.diff(pts, axis=0).T) > 1e-6)
    pts = pts[keep]
    if len(pts) < 2:
        raise TinError("The alignment needs at least two different points.")
    return pts


def chainages(pts):
    return np.append(0.0, np.cumsum(np.hypot(*np.diff(pts, axis=0).T)))


def point_at(pts, ch, dist):
    """(x, y, unit direction) at distance dist along the line."""
    i = int(np.clip(np.searchsorted(ch, dist, side="right") - 1, 0,
                    len(pts) - 2))
    a, b = pts[i], pts[i + 1]
    d = (b - a) / max(ch[i + 1] - ch[i], 1e-12)
    return a + d * (dist - ch[i]), d


def sample_dem_points(arr, x0, y1, dx, dy, x, y):
    """DEM levels at points, read the same way as Earthworks."""
    h, w = arr.shape
    fx, fy = (x - x0) / dx, (y1 - y) / dy
    inside = (fx >= 0) & (fx < w) & (fy >= 0) & (fy < h)
    cn = np.clip(np.floor(fx).astype(int), 0, w - 1)
    rn = np.clip(np.floor(fy).astype(int), 0, h - 1)
    c = np.clip(np.floor(fx - 0.5).astype(int), 0, max(w - 2, 0))
    r = np.clip(np.floor(fy - 0.5).astype(int), 0, max(h - 2, 0))
    c2, r2 = np.minimum(c + 1, w - 1), np.minimum(r + 1, h - 1)
    u, v = fx - 0.5 - c, fy - 0.5 - r
    za, zb, zc, zd = arr[r, c], arr[r, c2], arr[r2, c], arr[r2, c2]
    with np.errstate(invalid="ignore"):
        main = np.abs(za - zd) <= np.abs(zb - zc)
    main |= np.isnan(zb) | np.isnan(zc)
    z = np.where(main,
                 np.where(v >= u, za + v * (zc - za) + u * (zd - zc),
                          za + u * (zb - za) + v * (zd - zb)),
                 np.where(u + v <= 1, za + u * (zb - za) + v * (zc - za),
                          zd + (1 - u) * (zc - zd) + (1 - v) * (zb - zd)))
    bad = (u < 0) | (u > 1) | (v < 0) | (v > 1) | ~np.isfinite(z)
    z = np.where(bad, arr[rn, cn], z)
    return np.where(inside, z, np.nan)


def _parts(dist, z):
    """Split (distance, level) where the level is missing."""
    good = np.isfinite(z)
    out, start = [], None
    for i, g in enumerate(np.append(good, False)):
        if g and start is None:
            start = i
        elif not g and start is not None:
            if i - start >= 2:
                out.append((dist[start:i], z[start:i]))
            start = None
    return out


class Sampler:
    """Levels of one surface or DEM near an alignment."""

    def __init__(self, design, ref, crs, box, colour, progress=None):
        kind, key = ref
        self.colour = colour
        self.index = self.dem = None
        if kind == "surface":
            self.name = key
            if progress:
                progress(5, "Reading " + key)
            xyz, tri = core.load_mesh(design, key)
            if core.surface_crs(core.load_definition(design, key)) != crs:
                raise TinError("Surface {} is in another coordinate "
                               "system.".format(key))
            p = xyz[tri]
            lo, hi = p.min(axis=1), p.max(axis=1)
            near = ((hi[:, 0] >= box.xMinimum()) & (lo[:, 0] <= box.xMaximum())
                    & (hi[:, 1] >= box.yMinimum())
                    & (lo[:, 1] <= box.yMaximum()))
            if not near.any():
                raise TinError("Surface {} is not under the "
                               "alignment.".format(key))
            self.index = lines.TinIndex(p[near])
        else:
            layer = QgsProject.instance().mapLayer(key)
            if layer is None:
                raise TinError("The DEM layer is no longer in the project.")
            self.name = layer.name()
            self.dem = core.read_raster(layer, crs, box)
            self.pixel = self.dem[3]

    def section(self, pts, step):
        """[(distance along pts, level)] parts, exact for a TIN."""
        if self.index is not None:
            parts = lines.drape_polyline(self.index, pts.tolist(), step,
                                         chainage=True)
            return [(np.array([p[3] for p in part]),
                     np.array([p[2] for p in part])) for part in parts]
        ch = chainages(pts)
        step = step or self.pixel / 2
        n = int(ch[-1] / step) + 1
        if n > MAX_POINTS:
            raise TinError("That needs {:,} samples. Use a larger sample "
                           "step.".format(n))
        dist = np.union1d(np.arange(n) * step, ch)
        x = np.interp(dist, ch, pts[:, 0])
        y = np.interp(dist, ch, pts[:, 1])
        return _parts(dist, sample_dem_points(*self.dem, x, y))


def make_samplers(design, refs, crs, pts, width, progress=None):
    if not refs:
        raise TinError("Tick at least one surface or DEM.")
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    box = QgsRectangle(lo[0], lo[1], hi[0], hi[1])
    box.grow(width + 5.0)
    return [Sampler(design, ref, crs, box, COLOURS[i % len(COLOURS)],
                    progress) for i, ref in enumerate(refs)]


def long_section(samplers, pts, step, start=0.0, progress=None):
    """Long section result for the viewer and the exports."""
    out = []
    for i, s in enumerate(samplers):
        if progress:
            progress(20 + 60 * i // len(samplers), "Long section: " + s.name)
        parts = [(d + start, z) for d, z in s.section(pts, step)]
        out.append({"name": s.name, "colour": s.colour, "parts": parts})
    if not any(r["parts"] for r in out):
        raise TinError("None of the surfaces is under the alignment.")
    return {"kind": "long", "series": out, "start": start,
            "length": float(chainages(pts)[-1]), "pts": pts}


def cross_sections(samplers, pts, every, left, right, step, start=0.0,
                   progress=None):
    """Sections square to the alignment every `every` metres."""
    ch = chainages(pts)
    first = math.ceil(start / every - 1e-9) * every - start
    stations = list(np.arange(first, ch[-1] + 1e-9, every))
    if not stations or stations[0] > 1e-6:
        stations.insert(0, 0.0)
    if ch[-1] - stations[-1] > 1e-6:
        stations.append(float(ch[-1]))
    if len(stations) > 2000:
        raise TinError("That gives {:,} sections. Use a larger "
                       "interval.".format(len(stations)))
    out = []
    for k, dist in enumerate(stations):
        if progress and k % 10 == 0:
            progress(20 + 70 * k // len(stations), "Cross sections")
        p, d = point_at(pts, ch, dist)
        n = np.array([-d[1], d[0]])         # to the left
        line = np.array([p + n * left, p - n * right])
        series = []
        for s in samplers:
            parts = [(off - left, z) for off, z in s.section(line, step)]
            series.append({"name": s.name, "colour": s.colour,
                           "parts": parts})
        out.append({"ch": float(dist + start), "xy": p, "line": line,
                    "series": series})
    return {"kind": "cross", "sections": out, "left": left,
            "right": right}


def level_at(parts, dist):
    for d, z in parts:
        if d[0] - 1e-9 <= dist <= d[-1] + 1e-9:
            return float(np.interp(dist, d, z))
    return None


def table(result, interval):
    """Rows of chainage, easting, northing and each level."""
    pts, start = result["pts"], result["start"]
    ch = chainages(pts)
    first = math.ceil(start / interval - 1e-9) * interval
    marks = list(np.arange(first, start + ch[-1] + 1e-9, interval))
    marks = sorted(set([start] + [float(m) for m in marks]
                       + [start + float(ch[-1])]))
    rows = []
    for m in marks:
        p, _ = point_at(pts, ch, m - start)
        rows.append([m, p[0], p[1]] + [level_at(s["parts"], m)
                                       for s in result["series"]])
    return rows


def chainage_text(value):
    """Chainage as 1+234.567."""
    km = int(value // 1000)
    return "{}+{:07.3f}".format(km, value - km * 1000)


def save_long_csv(result, interval, path):
    names = [s["name"] for s in result["series"]]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Chainage", "Easting", "Northing"] + names)
        for row in table(result, interval):
            w.writerow([chainage_text(row[0]), "{:.3f}".format(row[1]),
                        "{:.3f}".format(row[2])]
                       + ["" if v is None else "{:.3f}".format(v)
                          for v in row[3:]])
    return len(names)


def save_cross_csv(result, path):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Chainage", "Surface", "Offset", "Level"])
        for sec in result["sections"]:
            for s in sec["series"]:
                for d, z in s["parts"]:
                    for off, lv in zip(d.tolist(), z.tolist()):
                        w.writerow([chainage_text(sec["ch"]), s["name"],
                                    "{:.3f}".format(off),
                                    "{:.3f}".format(lv)])


# --------------------------------------------------------------- DXF

def _dxf_layer(name):
    return "".join(c if c.isalnum() or c in "-_" else "_"
                   for c in name)[:60] or "SURFACE"


class _Dxf:
    """Minimal AutoCAD R12 DXF writer (lines, polylines, text)."""

    def __init__(self):
        self.rows = []

    def add(self, *pairs):
        for code, value in pairs:
            self.rows.append("{}\n{}\n".format(code, value))

    def line(self, layer, a, b):
        self.add((0, "LINE"), (8, layer), (10, a[0]), (20, a[1]), (30, 0),
                 (11, b[0]), (21, b[1]), (31, 0))

    def polyline(self, layer, xy, colour=256):
        self.add((0, "POLYLINE"), (8, layer), (62, colour), (66, 1),
                 (10, 0), (20, 0), (30, 0), (70, 0))
        for x, y in xy:
            self.add((0, "VERTEX"), (8, layer), (10, "{:.4f}".format(x)),
                     (20, "{:.4f}".format(y)), (30, 0))
        self.add((0, "SEQEND"), (8, layer))

    def text(self, layer, xy, height, value, align=0):
        self.add((0, "TEXT"), (8, layer), (10, xy[0]), (20, xy[1]), (30, 0),
                 (40, height), (1, value))
        if align:
            self.add((72, align), (11, xy[0]), (21, xy[1]), (31, 0))

    def save(self, path):
        with open(path, "w", encoding="ascii", errors="replace",
                  newline="\n") as f:
            f.write("0\nSECTION\n2\nENTITIES\n")
            f.write("".join(self.rows))
            f.write("0\nENDSEC\n0\nEOF\n")


def save_dxf(result, path, exaggeration=1.0, interval=20.0):
    """Drawing units are metres; levels are multiplied by exaggeration.

    A long section is drawn with chainage along X; cross sections are
    laid out in columns, each with its centre line.
    """
    dxf = _Dxf()
    aci = (5, 1, 3, 6, 30, 4, 34, 210)
    if result["kind"] == "long":
        series = result["series"]
        zs = np.concatenate([z for s in series for _, z in s["parts"]])
        datum = math.floor(zs.min()) - 1
        top = math.ceil(zs.max()) + 1
        x0 = result["start"]
        x1 = x0 + result["length"]
        for k, s in enumerate(series):
            for d, z in s["parts"]:
                dxf.polyline(_dxf_layer(s["name"]),
                             zip(d.tolist(), ((z - datum) * exaggeration)
                                 .tolist()), aci[k % len(aci)])
        h = max(result["length"] / 250, 0.5)
        dxf.line("GRID", (x0, 0), (x1, 0))
        m = math.ceil(x0 / interval - 1e-9) * interval
        while m <= x1 + 1e-9:
            dxf.line("GRID", (m, 0), (m, (top - datum) * exaggeration))
            dxf.text("TEXT", (m, -1.5 * h), h, chainage_text(m), 1)
            m += interval
        lv = datum
        while lv <= top + 1e-9:
            y = (lv - datum) * exaggeration
            dxf.line("GRID", (x0, y), (x1, y))
            dxf.text("TEXT", (x0 - h, y), h * 0.8, "{:.1f}".format(lv), 2)
            lv += 1
        dxf.text("TEXT", (x0, -4 * h), h * 1.2,
                 "Datum RL {:.1f}  Vertical scale x{:g}".format(
                     datum, exaggeration))
    else:
        width = result["left"] + result["right"]
        gap = width * 0.3
        per_col = 10
        for k, sec in enumerate(result["sections"]):
            ox = (k // per_col) * (width + gap) + result["left"]
            oy = -(k % per_col) * width * 0.6
            zs = [z for s in sec["series"] for _, z in s["parts"]]
            if not zs:
                continue
            datum = math.floor(np.concatenate(zs).min()) - 1
            for j, s in enumerate(sec["series"]):
                for d, z in s["parts"]:
                    dxf.polyline(_dxf_layer(s["name"]), zip(
                        (d + ox).tolist(),
                        ((z - datum) * exaggeration + oy).tolist()),
                        aci[j % len(aci)])
            dxf.line("GRID", (ox - result["left"], oy),
                     (ox + result["right"], oy))
            dxf.line("CL", (ox, oy), (ox, oy + width * 0.4))
            dxf.text("TEXT", (ox, oy - width * 0.05), width * 0.025,
                     "CH {}  Datum RL {:.1f}".format(
                         chainage_text(sec["ch"]), datum), 1)
    dxf.save(path)
