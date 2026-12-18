"""Data handling for QCT Surface Designer (no widgets).

A design file is a GeoPackage. Each surface keeps its definition
(sources and settings) and its finished TIN in the qct_surfaces table;
TIN and contour layers are written next to it for display.
"""
import csv
import io
import json
import math
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

import numpy as np
from osgeo import gdal
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsFeature, QgsField, QgsFields, QgsGeometry,
                       QgsMesh, QgsMeshLayer, QgsPointXY, QgsProject,
                       QgsRasterLayer, QgsRectangle, QgsVectorFileWriter,
                       QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import QVariant

from . import geometry_tin as engine
from .geometry_tin import TinError

TABLE = "qct_surfaces"
NODATA = -9999.0
MAX_DEM_POINTS = 1500000     # DEM points that go through Delaunay
MAX_GRID_PIXELS = 2500000    # DEM alone, every pixel
MAX_THIN_PIXELS = 16000000   # DEM with a level error allowed
MAX_CELLS = 40000000
MESH_EDGES = 300000         # mesh edges drawn up to this many triangles
Z_NAMES = ("z", "elev", "elevation", "rl", "level", "height", "contour")
GEOMETRY_Z = ""           # z_field value meaning "use the geometry's Z"

KINDS = {"points": "Points", "breaklines": "Breaklines / contours",
         "dem": "DEM raster", "tin": "TIN layer",
         "outer": "Outer boundary",
         "hide": "Hide boundary"}
_FIELD_TYPES = {}


# --------------------------------------------------------------- QGIS API

def field_type(kind):
    """QgsField type that works on every QGIS version (Standard 8.3)."""
    if kind not in _FIELD_TYPES:
        name, old = {"text": ("QString", "String"),
                     "real": ("Double", "Double"),
                     "int": ("Int", "Int")}[kind]
        try:
            from qgis.PyQt.QtCore import QMetaType
            value = getattr(QMetaType.Type, name)
            QgsField("probe", value)
        except (TypeError, ImportError, AttributeError):
            value = getattr(QVariant, old)
        _FIELD_TYPES[kind] = value
    return _FIELD_TYPES[kind]


def geometry_kind(layer):
    """"point", "line", "polygon" or "" for a map layer."""
    if not isinstance(layer, QgsVectorLayer):
        return ""
    types = QgsWkbTypes.GeometryType
    return {types.PointGeometry: "point", types.LineGeometry: "line",
            types.PolygonGeometry: "polygon"}.get(layer.geometryType(), "")


def layers_for(kind):
    """Project layers that can be used for a kind of source."""
    want = {"points": "point", "breaklines": "line", "outer": "polygon",
            "hide": "polygon"}.get(kind)
    out = []
    for layer in QgsProject.instance().mapLayers().values():
        if not layer.isValid():
            continue
        if kind == "dem":
            if (isinstance(layer, QgsRasterLayer)
                    and layer.providerType() == "gdal"
                    and layer.bandCount() == 1):
                out.append(layer)
        elif kind == "tin":
            if isinstance(layer, QgsMeshLayer) or (
                    geometry_kind(layer) == "polygon"
                    and (QgsWkbTypes.hasZ(layer.wkbType())
                         or layer.fields().lookupField("Z1") >= 0)):
                out.append(layer)
        elif geometry_kind(layer) == want:
            out.append(layer)
    return sorted(out, key=lambda v: v.name().lower())


def z_choices(layer):
    """[(label, field or GEOMETRY_Z)], most likely choice first."""
    out = []
    if QgsWkbTypes.hasZ(layer.wkbType()):
        out.append(("Geometry Z", GEOMETRY_Z))
    names = [f.name() for f in layer.fields() if f.isNumeric()]

    def rank(name):
        low = name.lower()
        if low in Z_NAMES:
            return 0
        return 1 if low.startswith(Z_NAMES[1:]) else 2

    names.sort(key=rank)
    return out + [("Field: " + n, n) for n in names]


# ------------------------------------------------------------ design file

def _connect(path):
    return closing(sqlite3.connect(path, timeout=15))


def create_design_file(path):
    """Create the GeoPackage, or add the table to an existing one."""
    if not os.path.exists(path):
        ds = gdal.GetDriverByName("GPKG").Create(
            path, 0, 0, 0, gdal.GDT_Unknown)
        if ds is None:
            raise TinError("Cannot create " + path)
        ds = None
    with _connect(path) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS qct_surfaces ("
            "fid INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, "
            "definition TEXT NOT NULL, mesh BLOB, updated TEXT)")
        db.execute(
            "INSERT OR IGNORE INTO gpkg_contents "
            "(table_name, data_type, identifier) "
            "VALUES ('qct_surfaces', 'attributes', 'qct_surfaces')")


def is_design_file(path):
    if not os.path.isfile(path):
        return False
    try:
        with _connect(path) as db:
            return db.execute(
                "SELECT 1 FROM sqlite_master WHERE name = ?",
                (TABLE,)).fetchone() is not None
    except sqlite3.DatabaseError:
        return False


def surface_names(path):
    with _connect(path) as db:
        return [r[0] for r in db.execute(
            "SELECT name FROM qct_surfaces ORDER BY fid")]


def crs_text(crs):
    """Text that gives the same system on any computer."""
    auth = crs.authid()
    if not auth or auth.startswith("USER"):
        auth = "WKT:" + crs.toWkt()
    return auth


def new_definition(crs):
    return {"crs": crs_text(crs), "sources": [], "max_edge": 0.0,
            "tol_z": 0.02, "outdated": True}


def load_definition(path, name):
    with _connect(path) as db:
        row = db.execute("SELECT definition FROM qct_surfaces "
                         "WHERE name = ?", (name,)).fetchone()
    if row is None:
        raise TinError("Surface '{}' is not in the design file.".format(name))
    return json.loads(row[0])


def save_definition(path, name, definition):
    text = json.dumps(definition)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _connect(path) as db, db:
        done = db.execute(
            "UPDATE qct_surfaces SET definition = ?, updated = ? "
            "WHERE name = ?", (text, now, name)).rowcount
        if not done:
            db.execute("INSERT INTO qct_surfaces "
                       "(name, definition, updated) VALUES (?, ?, ?)",
                       (name, text, now))


def delete_surface(path, name):
    with _connect(path) as db, db:
        db.execute("DELETE FROM qct_surfaces WHERE name = ?", (name,))


def save_mesh(path, name, xyz, tri):
    buf = io.BytesIO()
    np.savez_compressed(buf, xyz=xyz, tri=tri.astype(np.int32))
    if buf.tell() > 900000000:
        raise TinError("The surface is too large to save in one file. Use "
                       "fewer points.")
    with _connect(path) as db, db:
        db.execute("UPDATE qct_surfaces SET mesh = ? WHERE name = ?",
                   (buf.getvalue(), name))


def load_mesh(path, name):
    with _connect(path) as db:
        row = db.execute("SELECT mesh FROM qct_surfaces WHERE name = ?",
                         (name,)).fetchone()
    if row is None or row[0] is None:
        raise TinError("Build surface '{}' first.".format(name))
    with np.load(io.BytesIO(row[0]), allow_pickle=False) as data:
        return data["xyz"], data["tri"].astype(np.int64)


def surface_crs(definition):
    return QgsCoordinateReferenceSystem(definition["crs"])


# ---------------------------------------------------------------- sources

def make_source(kind, layer, z_field=GEOMETRY_Z, tolerance=0.0):
    return {"kind": kind, "layer_id": layer.id(), "name": layer.name(),
            "uri": layer.source(), "z_field": z_field,
            "tolerance": tolerance}


def make_drawn_source(kind, geometry):
    return {"kind": kind, "name": "Drawn on map", "wkt": geometry.asWkt(4)}


def source_layer(source):
    """The project layer for a source, by id and then by data path."""
    layers = QgsProject.instance().mapLayers()
    layer = layers.get(source["layer_id"])
    if layer is None:
        layer = next((v for v in layers.values()
                      if v.source() == source["uri"]), None)
    if layer is None or not layer.isValid():
        raise TinError("Layer '{}' is not in the project. Load it again or "
                       "remove it from the surface.".format(source["name"]))
    return layer


def _geometries(layer, crs, selected=False):
    """(feature, geometry in crs) with curves turned into lines."""
    move = None
    if layer.crs() != crs:
        move = QgsCoordinateTransform(layer.crs(), crs,
                                      QgsProject.instance())
    for feat in (layer.getSelectedFeatures() if selected
                 else layer.getFeatures()):
        geom = QgsGeometry(feat.geometry())
        if geom.isNull() or geom.isEmpty():
            continue
        if QgsWkbTypes.isCurvedType(geom.wkbType()):
            geom = QgsGeometry(geom.constGet().segmentize())
        if move is not None:
            geom.transform(move)
        yield feat, geom


def _field_level(feat, field):
    try:
        value = float(feat[field])
    except (TypeError, ValueError):     # NULL or text
        return math.nan
    return value


def read_points(layer, z_field, crs):
    """(n, 3) array and the number of points skipped for no level."""
    _check_z(layer, z_field)
    out = []
    for feat, geom in _geometries(layer, crs):
        level = _field_level(feat, z_field) if z_field else None
        for v in geom.vertices():
            out.append((v.x(), v.y(), v.z() if level is None else level))
    pts = np.array(out, dtype=float).reshape(-1, 3)
    good = np.isfinite(pts).all(axis=1)
    return pts[good], int((~good).sum())


def read_lines(layer, z_field, crs):
    """List of (n, 3) arrays and the number of lines with no level."""
    _check_z(layer, z_field)
    out, skipped = [], 0
    for feat, geom in _geometries(layer, crs):
        level = _field_level(feat, z_field) if z_field else None
        for part in geom.constParts():
            line = np.array([
                (v.x(), v.y(), v.z() if level is None else level)
                for v in part.vertices()], dtype=float).reshape(-1, 3)
            if np.isfinite(line).all():
                out.append(line)
            else:
                skipped += 1
    return out, skipped


def _check_z(layer, z_field):
    if z_field:
        if layer.fields().indexOf(z_field) < 0:
            raise TinError("Field '{}' is no longer in layer '{}'.".format(
                z_field, layer.name()))
    elif not QgsWkbTypes.hasZ(layer.wkbType()):
        raise TinError("Layer '{}' is 2D. Choose a level field.".format(
            layer.name()))


def polygon_rings(geom):
    """[[ring, hole, ...], ...] as (n, 2) arrays without closing point."""
    polys = geom.asMultiPolygon() if geom.isMultipart() else [
        geom.asPolygon()]
    return [[np.array([(p.x(), p.y()) for p in ring[:-1]])
             for ring in poly] for poly in polys if poly]


def read_polygons(source, crs):
    if "wkt" in source:
        return polygon_rings(QgsGeometry.fromWkt(source["wkt"]))
    return layer_polygons(source_layer(source), crs)


def layer_polygons(layer, crs, selected=False):
    out = []
    if selected and not layer.selectedFeatureCount():
        raise TinError("No polygons are selected in layer '{}'.".format(
            layer.name()))
    for _, geom in _geometries(layer, crs, selected):
        out += polygon_rings(geom)
    if not out:
        raise TinError("Layer '{}' has no polygons.".format(layer.name()))
    return out


def polygon_box(polygons):
    pts = np.vstack([r for poly in polygons for r in poly[:1]])
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    return QgsRectangle(lo[0], lo[1], hi[0], hi[1])


def read_raster(layer, crs, box=None, limit=MAX_CELLS, hint=""):
    """Read every pixel of a DEM that touches box.

    Returns (array with NaN for NoData, x0, y1, dx, dy).
    """
    if layer.crs() != crs:
        raise TinError("DEM '{}' is in {} but the surface is in {}. "
                       "Reproject the DEM first.".format(
                           layer.name(), layer.crs().authid(),
                           crs.authid() or "another system"))
    ext = layer.extent()
    dx, dy = layer.rasterUnitsPerPixelX(), layer.rasterUnitsPerPixelY()
    c0, r0, c1, r1 = 0, 0, layer.width(), layer.height()
    if box is not None:
        c0 = max(int((box.xMinimum() - ext.xMinimum()) // dx) - 1, 0)
        c1 = min(int((box.xMaximum() - ext.xMinimum()) // dx) + 2, c1)
        r0 = max(int((ext.yMaximum() - box.yMaximum()) // dy) - 1, 0)
        r1 = min(int((ext.yMaximum() - box.yMinimum()) // dy) + 2, r1)
    w, h = c1 - c0, r1 - r0
    if w < 1 or h < 1:
        raise TinError("DEM '{}' does not cover the area.".format(
            layer.name()))
    if w * h > limit:
        raise TinError(
            "DEM '{}' has {:,} pixels here and the limit is {:,}. Use a "
            "smaller boundary{}.".format(layer.name(), w * h, limit, hint))
    x0, y1 = ext.xMinimum() + c0 * dx, ext.yMaximum() - r0 * dy
    arr = _read_gdal(layer, c0, r0, w, h)
    if arr is None:
        arr = _read_provider(layer, x0, y1, dx, dy, w, h)
    arr[np.abs(arr) > 1e6] = np.nan
    return arr, x0, y1, dx, dy


def _dem_path(layer):
    try:
        from qgis.core import QgsProviderRegistry
        parts = QgsProviderRegistry.instance().decodeUri("gdal",
                                                         layer.source())
        return parts.get("path") or layer.source()
    except (AttributeError, TypeError):
        return layer.source()


def _read_gdal(layer, c0, r0, w, h):
    """Pixels straight from the file, or None if GDAL cannot do it."""
    try:
        return _gdal_window(layer, c0, r0, w, h)
    except RuntimeError:        # GDAL errors raised as exceptions
        return None


def _gdal_window(layer, c0, r0, w, h):
    ds = gdal.OpenEx(_dem_path(layer), gdal.OF_RASTER | gdal.OF_READONLY)
    if ds is None:
        return None
    gt = ds.GetGeoTransform()
    ext = layer.extent()
    same = (ds.RasterXSize == layer.width()
            and ds.RasterYSize == layer.height()
            and abs(gt[2]) < 1e-12 and abs(gt[4]) < 1e-12
            and abs(gt[0] - ext.xMinimum()) < abs(gt[1]) * 1e-3
            and abs(gt[3] - ext.yMaximum()) < abs(gt[5]) * 1e-3)
    if not same:
        return None
    band = ds.GetRasterBand(1)
    arr = np.full((h, w), np.nan)
    for s in range(0, h, 1024):
        n = min(1024, h - s)
        data = band.ReadAsArray(c0, r0 + s, w, n)
        if data is None:
            return None
        data = data.astype(float)
        nd = band.GetNoDataValue()
        if nd is not None:
            data[np.isclose(data, nd, rtol=1e-6, atol=0) | (data == nd)] = \
                np.nan
        mask = band.GetMaskFlags()
        if not mask & gdal.GMF_ALL_VALID and not mask & gdal.GMF_NODATA:
            valid = band.GetMaskBand().ReadAsArray(c0, r0 + s, w, n)
            if valid is not None:
                data[valid == 0] = np.nan
        data = data * (band.GetScale() or 1.0) + (band.GetOffset() or 0.0)
        arr[s:s + n] = data
    return arr


def _read_provider(layer, x0, y1, dx, dy, w, h):
    """Pixels through the QGIS data provider (when GDAL cannot open the
    file directly)."""
    arr = np.full((h, w), np.nan)
    prov = layer.dataProvider()
    kinds = {1: "u1", 2: "u2", 3: "i2", 4: "u4", 5: "i4", 6: "f4", 7: "f8"}
    for s in range(0, h, 1024):
        n = min(1024, h - s)
        rect = QgsRectangle(x0, y1 - (s + n) * dy, x0 + w * dx, y1 - s * dy)
        block = prov.block(1, rect, w, n)
        if not block.isValid():
            # (the provider's own error() is not called: it can crash QGIS)
            detail = gdal.GetLastErrorMsg()
            raise TinError(
                "Cannot read DEM '{}' ({}, {:,} x {:,} pixels, file {}). {}"
                "Check the file opens in QGIS, or save a copy as GeoTIFF "
                "(right click the layer, Export, Save As).".format(
                    layer.name(), prov.name(), layer.width(),
                    layer.height(), _dem_path(layer),
                    "GDAL: " + detail + ". " if detail else ""))
        code = block.dataType()
        code = kinds.get(getattr(code, "value", code))
        if code is None:
            raise TinError("DEM '{}' is not a plain number raster.".format(
                layer.name()))
        data = np.frombuffer(bytes(block.data()), dtype=code)
        data = data.reshape(n, w).astype(float)
        if block.hasNoDataValue():
            nd = block.noDataValue()
            data[np.isclose(data, nd, rtol=1e-6, atol=0)] = np.nan
        arr[s:s + n] = data
    return arr


class DemPart:
    """The part of a DEM a surface is made from.

    tri leaves NoData open. It is only made when the DEM is the only
    data or a level error is allowed.
    """

    def __init__(self, source, crs, box, alone, progress):
        self.tol = source.get("tolerance", 0.0)
        limit = MAX_THIN_PIXELS if self.tol else (
            MAX_GRID_PIXELS if alone else MAX_DEM_POINTS)
        hint = "" if self.tol else (
            ", or set Max level error (for example 0.05 m)")
        self.z, self.x0, self.y1, self.dx, self.dy = read_raster(
            source_layer(source), crs, box, limit, hint)
        if np.isfinite(self.z).sum() < 3:
            raise TinError("DEM '{}' has no data here.".format(
                source["name"]))
        if self.tol:
            nodes, self.tri = engine.thin_dem(
                self.z, self.tol, MAX_DEM_POINTS, progress)
        elif alone:
            nodes, self.tri = engine.grid_tin(self.z)
        else:
            rows, cols = np.nonzero(np.isfinite(self.z))
            nodes = np.column_stack([cols, rows, self.z[rows, cols]])
        self.xyz = nodes * (self.dx, -self.dy, 1) + (
            self.x0 + self.dx / 2, self.y1 - self.dy / 2, 0)

    def check(self, xyz, tri):
        """Compare the finished surface with every DEM pixel."""
        at = (xyz - (self.x0, self.y1, 0)) / (self.dx, self.dy, 1)
        h, w = self.z.shape
        return engine.compare_grid(
            engine.tin_to_grid(at, tri, 0.0, 0.0, 1.0, w, h), self.z)


def read_tin(layer, crs):
    """Triangles of a TIN layer as (n, 3, 3), and how many were skipped.

    Takes a mesh layer, 3D triangle polygons, or 2D triangles with
    Z1, Z2, Z3 fields (QCT Surfaces).
    """
    if isinstance(layer, QgsMeshLayer):
        return _read_mesh(layer, crs)
    names = {f.name().upper(): f.name() for f in layer.fields()}
    keys = [names.get(k) for k in ("Z1", "Z2", "Z3")]
    solid = QgsWkbTypes.hasZ(layer.wkbType())
    if not solid and None in keys:
        raise TinError("TIN layer '{}' has no levels. It needs 3D triangles "
                       "or Z1, Z2 and Z3 fields.".format(layer.name()))
    out, skipped = [], 0
    for feat, geom in _geometries(layer, crs):
        for part in geom.constParts():
            pts = [(v.x(), v.y(), v.z()) for v in part.vertices()]
            if len(pts) > 1 and pts[0][:2] == pts[-1][:2]:
                pts.pop()
            if len(pts) != 3:
                skipped += 1
                continue
            if not solid:
                pts = [(p[0], p[1], _field_level(feat, k))
                       for p, k in zip(pts, keys)]
            out.append(pts)
    tri = np.array(out, dtype=float).reshape(-1, 3, 3)
    good = np.isfinite(tri).all(axis=(1, 2))
    skipped += int((~good).sum())
    tri = tri[good]
    if not len(tri):
        raise TinError("Layer '{}' has no triangles.".format(layer.name()))
    if not solid:
        # Shapefiles may store the corners in reverse, which swaps Z2
        # and Z3. The right order is the one where neighbours agree.
        same = engine.level_mismatch(tri[:, :, :2], tri[:, :, 2])
        back = engine.level_mismatch(tri[:, :, :2], tri[:, [0, 2, 1], 2])
        if back < same:
            tri[:, :, 2] = tri[:, [0, 2, 1], 2]
    return tri, skipped


def _read_mesh(layer, crs):
    mesh = QgsMesh()
    layer.dataProvider().populateMesh(mesh)
    move = None
    if layer.crs() != crs:
        move = QgsCoordinateTransform(layer.crs(), crs,
                                      QgsProject.instance())
    pts = []
    for i in range(mesh.vertexCount()):
        v = mesh.vertex(i)
        xy = move.transform(v.x(), v.y()) if move else v
        pts.append((xy.x(), xy.y(), v.z()))
    faces = []
    for i in range(mesh.faceCount()):
        f = mesh.face(i)
        faces += [(f[0], f[k], f[k + 1]) for k in range(1, len(f) - 1)]
    if not faces:
        raise TinError("Mesh '{}' has no faces.".format(layer.name()))
    tri = np.array(pts, dtype=float)[np.array(faces, dtype=np.int64)]
    good = np.isfinite(tri).all(axis=(1, 2))
    if not good.any():
        raise TinError("Mesh '{}' has no levels.".format(layer.name()))
    return tri[good], int((~good).sum())


def _from_tin(source, crs, outer, hide, max_edge, progress):
    if progress:
        progress(5, "Reading " + source["name"])
    corners, skipped = read_tin(source_layer(source), crs)
    xyz, tri, flat = engine.weld_triangles(corners)
    over = engine.overlapping_edges(tri)
    result = engine.trim_tin(xyz, tri, outer, hide, max_edge, progress)
    result["report"].update(skipped_faces=skipped, flat=flat, overlaps=over)
    return result


def build_surface(path, name, definition, progress=None):
    """Read the sources, build the TIN and save it. Returns the result."""
    crs = surface_crs(definition)
    groups = {k: [s for s in definition["sources"] if s["kind"] == k]
              for k in KINDS}
    data = [s for k in ("tin", "points", "breaklines", "dem")
            for s in groups[k]]
    if not data:
        raise TinError("Add points, breaklines, a DEM or a TIN first.")
    if groups["tin"] and len(data) > 1:
        raise TinError("A TIN layer is used as it is, so it must be the only "
                       "data in the surface (boundaries are fine). Remove "
                       "the other data or use a new surface.")
    outer = [p for s in groups["outer"] for p in read_polygons(s, crs)]
    hide = [p for s in groups["hide"] for p in read_polygons(s, crs)]
    max_edge = definition["max_edge"]
    definition.pop("origin", None)
    definition.pop("pixel", None)
    if groups["tin"]:
        result = _from_tin(data[0], crs, outer, hide, max_edge, progress)
    else:
        result = _from_data(groups, crs, outer, hide, definition,
                            len(data) == 1, progress)
    result["stats"] = engine.tin_stats(result["xyz"], result["tri"])
    if progress:
        progress(90, "Saving surface")
    save_mesh(path, name, result["xyz"], result["tri"])
    definition["outdated"] = False
    save_definition(path, name, definition)
    return result


def _from_data(groups, crs, outer, hide, definition, alone, progress):
    points, lines, skipped = [np.zeros((0, 3))], [], 0
    for s in groups["points"]:
        if progress:
            progress(2, "Reading " + s["name"])
        pts, bad = read_points(source_layer(s), s["z_field"], crs)
        points.append(pts)
        skipped += bad
    for s in groups["breaklines"]:
        if progress:
            progress(4, "Reading " + s["name"])
        new, bad = read_lines(source_layer(s), s["z_field"], crs)
        lines += new
        skipped += bad
    box = polygon_box(outer) if outer else None
    dem = None
    for s in groups["dem"]:
        if progress:
            progress(6, "Reading " + s["name"])
        dem = DemPart(s, crs, box, alone, progress)
        # later grids line up with the DEM pixels
        definition.setdefault("origin", [dem.x0, dem.y1])
        definition.setdefault("pixel", dem.dx)
        if not alone:
            points.append(dem.xyz)
    if dem is not None and alone:
        result = engine.trim_tin(dem.xyz, dem.tri, outer, hide,
                                 definition["max_edge"], progress)
        if progress:
            progress(85, "Checking against the DEM")
        result["report"]["dem_check"] = dem.check(result["xyz"],
                                                  result["tri"])
        result["report"]["dem_tol"] = dem.tol
    else:
        result = engine.build_tin(
            np.vstack(points), lines, outer, hide, definition["max_edge"],
            definition["tol_z"], progress)
    result["report"]["skipped"] = skipped
    return result


# ----------------------------------------------------------------- layers

def _wkb_polygons(p):
    """WKB PolygonZ for each triangle of a (n, 3, 3) array."""
    rec = np.zeros(len(p), dtype=[
        ("order", "u1"), ("type", "<u4"), ("rings", "<u4"),
        ("count", "<u4"), ("xyz", "<f8", (4, 3))])
    rec["order"], rec["type"] = 1, 1003
    rec["rings"], rec["count"] = 1, 4
    rec["xyz"] = p[:, [0, 1, 2, 0]]
    return rec


def tin_features(xyz, tri):
    """Triangles as 3D polygons with levels, slope, aspect and area."""
    for s in range(0, len(tri), 100000):
        p = xyz[tri[s:s + 100000]]
        n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        flat = np.abs(n[:, 2])
        slope = 100 * np.hypot(n[:, 0], n[:, 1]) / np.maximum(flat, 1e-12)
        # aspect: compass bearing the triangle faces (downhill), 0 = north
        aspect = np.degrees(np.arctan2(n[:, 0], n[:, 1])) % 360
        aspect = np.where(np.hypot(n[:, 0], n[:, 1]) < 1e-12, -1, aspect)
        for rec, z, sl, asp, a in zip(
                _wkb_polygons(p), p[:, :, 2].tolist(), slope.tolist(),
                aspect.tolist(), (flat / 2).tolist()):
            geom = QgsGeometry()
            geom.fromWkb(rec.tobytes())
            yield geom, [round(v, 4) for v in z] + [
                round(sum(z) / 3, 4), round(sl, 2), round(asp, 1),
                round(a, 4)]


def point_features(xyz):
    for i, (x, y, z) in enumerate(xyz.tolist(), 1):
        geom = QgsGeometry.fromWkt("PointZ ({:.4f} {:.4f} {:.4f})".format(
            x, y, z))
        yield geom, [i, round(z, 4)]


def outline_features(xyz, tri):
    polys = engine.tin_outline(xyz, tri)
    geom = QgsGeometry.fromMultiPolygonXY([
        [[QgsPointXY(x, y) for x, y in np.vstack([r, r[:1]]).tolist()]
         for r in poly] for poly in polys])
    if not geom.isGeosValid():
        geom = geom.makeValid()
    yield geom, [len(polys), round(geom.area(), 3), round(geom.length(), 3)]


def feature_line_rows(parts, name, method, surface):
    """parts: [(closed, [(x, y, z), ...])] -> rows for write_layer."""
    from . import geometry_lines
    for closed, part in parts:
        s = geometry_lines.part_stats(part)
        pts = ", ".join("{:.4f} {:.4f} {:.4f}".format(x, y, z)
                        for x, y, z in part)
        yield (QgsGeometry.fromWkt("LineStringZ (" + pts + ")"),
               [name, method, surface, 1 if closed else 0,
                round(s["len_2d"], 3), round(s["len_3d"], 3),
                round(s["z_start"], 3), round(s["z_end"], 3),
                round(s["z_min"], 3), round(s["z_max"], 3),
                s["n_vertices"]])


def in_box(xyz, tri, box):
    """Triangles whose centre is inside box, and the corners they use."""
    if box is None:
        return xyz, tri
    mid = xyz[tri][:, :, :2].mean(axis=1)
    keep = ((mid[:, 0] >= box.xMinimum()) & (mid[:, 0] <= box.xMaximum())
            & (mid[:, 1] >= box.yMinimum()) & (mid[:, 1] <= box.yMaximum()))
    tri = tri[keep]
    used = np.zeros(len(xyz), dtype=bool)
    used[tri.ravel()] = True
    return xyz[used], (np.cumsum(used) - 1)[tri]


def contour_features(lines, interval, major):
    for level, xy in lines:
        pts = ", ".join("{:.4f} {:.4f} {:.4f}".format(x, y, level)
                        for x, y in xy.tolist())
        is_major = round(level / interval) % max(major, 1) == 0
        yield (QgsGeometry.fromWkt("LineStringZ (" + pts + ")"),
               [level, "Major" if is_major else "Minor"])


def conflict_features(conflicts):
    for x, y, z1, z2 in conflicts:
        yield (QgsGeometry.fromPointXY(QgsPointXY(x, y)),
               [round(float(z1), 3), round(float(z2), 3),
                round(abs(float(z1 - z2)), 3)])


LAYOUTS = {
    "triangles": ("PolygonZ", [
        ("z1", "real"), ("z2", "real"), ("z3", "real"), ("avg_z", "real"),
        ("slope_pct", "real"), ("aspect_deg", "real"), ("area_m2", "real")]),
    "points": ("PointZ", [("point", "int"), ("z", "real")]),
    "feature lines": ("LineStringZ", [
        ("name", "text"), ("method", "text"), ("surface", "text"),
        ("closed", "int"), ("len_2d", "real"), ("len_3d", "real"),
        ("z_start", "real"), ("z_end", "real"), ("z_min", "real"),
        ("z_max", "real"), ("vertices", "int")]),
    "outline": ("MultiPolygon", [("parts", "int"), ("area_m2", "real"),
                                 ("perimeter_m", "real")]),
    "contours": ("LineStringZ", [("level", "real"), ("type", "text")]),
    "conflicts": ("Point", [("level_used", "real"),
                            ("level_ignored", "real"),
                            ("difference", "real")]),
}


def write_layer(path, name, what, crs, rows, progress=None, append=False):
    """Write or refill a layer in the design file; returns its name.

    An existing layer is emptied and refilled rather than replaced, so
    it can stay open in QGIS and keep its styling. With append, new
    features are added to it instead. An empty name gives a layer
    called just what (shared by all surfaces).
    """
    table = "{} {}".format(name, what) if name else what
    wkb, columns = LAYOUTS[what]
    fields = QgsFields()
    for col, kind in columns:
        fields.append(QgsField(col, field_type(kind)))
    if not _has_table(path, table):
        opts = QgsVectorFileWriter.SaveVectorOptions()
        opts.driverName = "GPKG"
        opts.layerName = table
        opts.actionOnExistingFile = (
            QgsVectorFileWriter.ActionOnExistingFile
            .CreateOrOverwriteLayer)
        writer = QgsVectorFileWriter.create(
            path, fields, getattr(QgsWkbTypes.Type, wkb), crs,
            QgsProject.instance().transformContext(), opts)
        error = writer.errorMessage()
        del writer
        if error:
            raise TinError("Cannot write '{}': {}".format(table, error))
    uri = layer_uri(path, table)
    layer = next((v for v in QgsProject.instance().mapLayers().values()
                  if same_source(v, uri)), None)
    if layer is None:
        layer = QgsVectorLayer(uri, table, "ogr")
    elif layer.isEditable():
        raise TinError("Stop editing layer '{}' first.".format(
            layer.name()))
    prov = layer.dataProvider()
    if not layer.isValid() or not (append or prov.truncate()):
        raise TinError("Cannot update layer '{}'.".format(table))
    index = [prov.fieldNameIndex(c) for c, _ in columns]
    batch = []

    def flush():
        if batch and not prov.addFeatures(batch)[0]:
            raise TinError("Cannot write '{}': {}".format(
                table, prov.lastError()))
        batch.clear()

    for i, (geom, values) in enumerate(rows):
        feat = QgsFeature(prov.fields())
        feat.setGeometry(geom)
        for k, v in zip(index, values):
            feat.setAttribute(k, v)
        batch.append(feat)
        if len(batch) >= 20000:
            flush()
            if progress:
                progress(95, "Writing {} ({:,})".format(what, i + 1))
    flush()
    prov.updateExtents()
    layer.updateExtents()
    layer.triggerRepaint()
    return table


def mesh_format():
    """"ply" (binary, fast) where QGIS can read it, otherwise "2dm"."""
    try:
        from qgis.core import QgsProviderRegistry
        meta = QgsProviderRegistry.instance().providerMetadata("mdal")
        names = {d.name() for d in meta.meshDriversMetadata()}
    except AttributeError:      # very old QGIS
        names = set()
    return "ply" if "PLY" in names else "2dm"


def mesh_path(design, name):
    """A new mesh file name for a surface, next to the design file.

    A new name each time, as Windows locks a file that is open in QGIS.
    """
    stem = re.sub(r"[^\w.-]+", "_", "{}_{}_TIN".format(
        os.path.splitext(os.path.basename(design))[0], name))
    folder, n = os.path.dirname(design), 1
    while True:
        path = os.path.join(folder, "{}_{}.{}".format(stem, n,
                                                      mesh_format()))
        if not any(os.path.exists(os.path.splitext(path)[0] + e)
                   for e in (".ply", ".2dm")):
            return path, stem
        n += 1


def write_mesh(path, xyz, tri, progress=None):
    """Write the TIN as a mesh file; corner levels become Bed Elevation."""
    if progress:
        progress(92, "Writing mesh ({:,} triangles)".format(len(tri)))
    tmp = path + ".tmp"
    if path.endswith(".ply"):
        nodes = np.zeros(len(xyz), dtype=[("x", "<f8"), ("y", "<f8"),
                                          ("z", "<f8")])
        nodes["x"], nodes["y"], nodes["z"] = xyz.T
        faces = np.zeros(len(tri), dtype=[("n", "u1"), ("i", "<i4", (3,))])
        faces["n"], faces["i"] = 3, tri
        head = ("ply\nformat binary_little_endian 1.0\n"
                "element vertex {}\nproperty double x\nproperty double y\n"
                "property double z\nelement face {}\n"
                "property list uchar int vertex_indices\nend_header\n"
                ).format(len(nodes), len(faces))
        with open(tmp, "wb") as f:
            f.write(head.encode("ascii"))
            f.write(nodes.tobytes())
            f.write(faces.tobytes())
    else:
        with open(tmp, "w", encoding="ascii", newline="\n") as f:
            f.write("MESH2D\n")
            ids = np.arange(1, len(tri) + 1)
            np.savetxt(f, np.column_stack([ids, tri + 1, ids * 0 + 1]),
                       fmt="E3T %d %d %d %d %d")
            ids = np.arange(1, len(xyz) + 1)
            np.savetxt(f, np.column_stack([ids, xyz]),
                       fmt="ND %d %.4f %.4f %.4f")
    os.replace(tmp, path)


def old_meshes(design, stem, keep):
    """Mesh files of a surface other than keep."""
    folder = os.path.dirname(design)
    pattern = re.compile(re.escape(stem) + r"_\d+\.(ply|2dm)$")
    return [os.path.join(folder, f) for f in os.listdir(folder)
            if pattern.match(f) and os.path.join(folder, f) != keep]


def has_layer(path, name, what):
    return _has_table(path, "{} {}".format(name, what) if name else what)


def _has_table(path, table):
    with _connect(path) as db:
        return db.execute("SELECT 1 FROM gpkg_contents WHERE table_name = ?",
                          (table,)).fetchone() is not None


def layer_uri(path, table):
    return "{}|layername={}".format(path.replace("\\", "/"), table)


def same_source(layer, uri):
    """Compare sources, ignoring slashes, case of drive and geometry type."""
    def split(text):
        parts = text.replace("\\", "/").split("|")
        name = [p for p in parts[1:] if p.startswith("layername=")]
        return os.path.normcase(os.path.abspath(parts[0])), name
    return split(layer.source()) == split(uri)


# ------------------------------------------------------- grids and volumes

def _snap_grid(box, cell, origin=None):
    """Grid covering box, lined up with origin (a DEM pixel corner)."""
    ox, oy = origin or (0.0, 0.0)
    x0 = ox + math.floor((box.xMinimum() - ox) / cell + 1e-6) * cell
    y1 = oy + math.ceil((box.yMaximum() - oy) / cell - 1e-6) * cell
    ncols = int(math.ceil((box.xMaximum() - x0) / cell - 1e-6))
    nrows = int(math.ceil((y1 - box.yMinimum()) / cell - 1e-6))
    if ncols < 1 or nrows < 1:
        raise TinError("The surfaces and the area do not overlap.")
    if ncols * nrows > MAX_CELLS:
        raise TinError("{:,} x {:,} cells is too many. Use a larger cell "
                       "size or a smaller area.".format(ncols, nrows))
    return x0, y1, ncols, nrows


def _mesh_box(xyz):
    lo, hi = xyz.min(axis=0), xyz.max(axis=0)
    return QgsRectangle(lo[0], lo[1], hi[0], hi[1])


def write_geotiff(path, grid, x0, y1, cell, crs):
    data = np.where(np.isfinite(grid), grid, NODATA).astype(np.float32)
    ds = gdal.GetDriverByName("GTiff").Create(
        path, data.shape[1], data.shape[0], 1, gdal.GDT_Float32,
        ["COMPRESS=DEFLATE", "TILED=YES", "BIGTIFF=IF_SAFER"])
    if ds is None:
        raise TinError("Cannot write {}. Is it open in another "
                       "program?".format(path))
    ds.SetGeoTransform((x0, cell, 0, y1, 0, -cell))
    ds.SetProjection(crs.toWkt())
    band = ds.GetRasterBand(1)
    band.SetNoDataValue(NODATA)
    band.WriteRaster(0, 0, data.shape[1], data.shape[0], data.tobytes())
    band.FlushCache()
    band = None
    ds = None


def export_geotiff(design, name, cell, out, progress=None):
    xyz, tri = load_mesh(design, name)
    definition = load_definition(design, name)
    crs = surface_crs(definition)
    x0, y1, ncols, nrows = _snap_grid(_mesh_box(xyz), cell,
                                      definition.get("origin"))
    grid = engine.tin_to_grid(xyz, tri, x0, y1, cell, ncols, nrows, progress)
    write_geotiff(out, grid, x0, y1, cell, crs)
    return ncols, nrows


def export_points_csv(design, name, out):
    xyz, _ = load_mesh(design, name)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Point", "Easting", "Northing", "Elevation", "Code"])
        for i, (x, y, z) in enumerate(xyz.tolist(), 1):
            w.writerow([i, "{:.3f}".format(x), "{:.3f}".format(y),
                        "{:.3f}".format(z), name])
    return len(xyz)


class Model:
    """A surface from the design file, or a DEM layer in the project."""

    def __init__(self, design, ref):
        kind, key = ref
        self.mesh = self.layer = None
        if kind == "surface":
            definition = load_definition(design, key)
            self.name, self.crs = key, surface_crs(definition)
            self.outdated = definition["outdated"]
            self.origin = definition.get("origin")
            self.mesh = load_mesh(design, key)
            self.box = _mesh_box(self.mesh[0])
        else:
            self.layer = QgsProject.instance().mapLayer(key)
            if self.layer is None:
                raise TinError("The DEM layer is no longer in the project.")
            self.name, self.crs = self.layer.name(), self.layer.crs()
            self.outdated = False
            self.box = self.layer.extent()
            self.origin = (self.box.xMinimum(), self.box.yMaximum())

    def grid(self, x0, y1, cell, ncols, nrows, progress):
        if self.mesh is not None:
            return engine.tin_to_grid(*self.mesh, x0, y1, cell, ncols,
                                      nrows, progress)
        box = QgsRectangle(x0, y1 - nrows * cell, x0 + ncols * cell, y1)
        arr, rx, ry, dx, dy = read_raster(self.layer, self.crs, box)
        xs = x0 + (np.arange(ncols) + 0.5) * cell
        ys = y1 - (np.arange(nrows) + 0.5) * cell
        return engine.sample_dem(arr, rx, ry, dx, dy, xs, ys)


def earthworks(base, design, cell, polygons=None, depth_path="",
               progress=None):
    """Cut and fill between two Models. Writes depth_path if given."""
    if base.crs != design.crs:
        raise TinError("The two surfaces are in different coordinate "
                       "systems.")
    if base.crs.isGeographic():
        raise TinError("Volumes need a metre coordinate system such as "
                       "NZTM2000.")
    box = base.box.intersect(design.box)
    if polygons:
        box = box.intersect(polygon_box(polygons))
    if box.isEmpty():
        raise TinError("The surfaces and the area do not overlap.")
    x0, y1, ncols, nrows = _snap_grid(box, cell,
                                      base.origin or design.origin)
    a = base.grid(x0, y1, cell, ncols, nrows, progress)
    b = design.grid(x0, y1, cell, ncols, nrows, progress)
    cover = None
    if polygons:
        cover = engine.polygon_cover(polygons, x0, y1, cell, ncols, nrows)
    res, depth, weight = engine.cut_fill(a, b, cell, cover)
    if polygons:
        # area of the polygon outside the surfaces' shared extent counts
        # as missing too
        whole = QgsGeometry.unaryUnion([
            QgsGeometry.fromPolygonXY(
                [[QgsPointXY(*p) for p in ring] for ring in poly])
            for poly in polygons]).area()
        res["missing_area"] = max(whole - res["total_area"], 0.0)
    if res["total_area"] <= 0:
        raise TinError("The surfaces do not overlap in this area.")
    res["base"], res["design"] = base.name, design.name
    if depth_path:
        write_geotiff(depth_path, depth, x0, y1, cell, base.crs)
    return res, (depth, weight)


def earthworks_rows(res):
    """Result as (label, value, unit) for the panel and the CSV."""
    rows = [("Cut volume", res["cut_volume"], "m³"),
            ("Fill volume", res["fill_volume"], "m³"),
            ("Net (cut - fill)", res["net_volume"], "m³"),
            ("Cut area", res["cut_area"], "m²"),
            ("Fill area", res["fill_area"], "m²"),
            ("Area compared", res["total_area"], "m²"),
            ("Deepest cut", res["max_cut"], "m"),
            ("Deepest fill", res["max_fill"], "m")]
    if "missing_area" in res:
        rows.append(("Area with no data", res["missing_area"], "m²"))
    return rows


def export_earthworks_csv(res, out, ranges=()):
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Earthworks summary", "", ""])
        w.writerow(["Existing surface", res["base"], ""])
        w.writerow(["Design surface", res["design"], ""])
        w.writerow(["Area", res["area_name"], ""])
        w.writerow(["Grid cell size", res["cell"], "m"])
        w.writerow(["Solid volumes, no bulking or compaction", "", ""])
        for label, value, unit in earthworks_rows(res):
            w.writerow([label, "{:.3f}".format(value), unit])
        if ranges:
            w.writerow([])
            w.writerow(["Depth ranges (fill +, cut -)"])
            w.writerow(["Type", "From (m)", "To (m)", "Area (m²)",
                        "Volume (m³)"])
            for kind, low, high, area, vol in ranges:
                w.writerow([kind, "{:.3f}".format(low), "{:.3f}".format(high),
                            "{:.3f}".format(area), "{:.3f}".format(vol)])
