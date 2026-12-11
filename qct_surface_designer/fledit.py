"""Feature line editing (no widgets): levels, grades and vertices.

A line is a list of (x, y, z). Every function returns a new list.
"""
import math

from . import geometry_lines


def chainages(pts):
    out, total = [0.0], 0.0
    for (x1, y1, _), (x2, y2, _) in zip(pts[:-1], pts[1:]):
        total += math.hypot(x2 - x1, y2 - y1)
        out.append(total)
    return out


def grades(pts):
    """Grade ahead of each vertex in %, None for the last or a zero
    length step."""
    ch = chainages(pts)
    out = []
    for i in range(len(pts) - 1):
        run = ch[i + 1] - ch[i]
        out.append(100 * (pts[i + 1][2] - pts[i][2]) / run if run > 1e-9
                   else None)
    return out + [None]


def raise_lower(pts, rows, dz):
    return [(x, y, z + dz if i in rows else z)
            for i, (x, y, z) in enumerate(pts)]


def set_level(pts, rows, level):
    return [(x, y, level if i in rows else z)
            for i, (x, y, z) in enumerate(pts)]


def set_grade_ahead(pts, row, grade):
    """Change the level of the next vertex so the grade ahead is grade %."""
    if row >= len(pts) - 1:
        return list(pts)
    ch = chainages(pts)
    out = list(pts)
    x, y, _ = out[row + 1]
    run = ch[row + 1] - ch[row]
    out[row + 1] = (x, y, pts[row][2] + grade / 100 * run)
    return out


def grade_between(pts, first, last):
    """Straight grade from vertex first to vertex last."""
    if last - first < 2:
        return list(pts)
    ch = chainages(pts)
    z0, z1 = pts[first][2], pts[last][2]
    span = ch[last] - ch[first]
    out = list(pts)
    for i in range(first + 1, last):
        x, y, _ = pts[i]
        t = (ch[i] - ch[first]) / span if span > 1e-9 else 0
        out[i] = (x, y, z0 + (z1 - z0) * t)
    return out


def from_surface(pts, rows, index):
    """Levels from a TIN index; vertices off the surface are kept.

    Returns (points, number of vertices off the surface)."""
    out, missed = [], 0
    for i, (x, y, z) in enumerate(pts):
        if i in rows:
            level = index.z_at(x, y)
            if level is None:
                missed += 1
            else:
                z = level
        out.append((x, y, z))
    return out, missed


def densify(pts, spacing):
    """Add a vertex every spacing metres along each segment; levels
    are on the straight grade between the existing vertices."""
    if spacing <= 0 or len(pts) < 2:
        return list(pts)
    out = [pts[0]]
    for (x1, y1, z1), (x2, y2, z2) in zip(pts[:-1], pts[1:]):
        n = int(math.hypot(x2 - x1, y2 - y1) / spacing - 1e-9)
        for k in range(1, n + 1):
            t = k * spacing / math.hypot(x2 - x1, y2 - y1)
            out.append((x1 + (x2 - x1) * t, y1 + (y2 - y1) * t,
                        z1 + (z2 - z1) * t))
        out.append((x2, y2, z2))
    return out


def weed(pts, tolerance):
    """Drop vertices on a straight line in plan and on grade."""
    ch = chainages(pts)
    kept = geometry_lines._thin(  # noqa: SLF001 - shared helper
        [(x, y, z, c) for (x, y, z), c in zip(pts, ch)], tolerance)
    return [(x, y, z) for x, y, z, _c in kept]


def stats(pts):
    return geometry_lines.part_stats(pts)
