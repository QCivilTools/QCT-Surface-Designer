"""Feature Lines tab: 3D lines from a surface (strings and draping)."""
import numpy as np
from qgis.core import (QgsCoordinateTransform, QgsFeatureRequest,
                       QgsGeometry, QgsPointXY, QgsProject, QgsRectangle,
                       QgsVectorLayer)
from qgis.PyQt.QtWidgets import (QCheckBox, QFormLayout, QHBoxLayout, QLabel,
                                 QLineEdit, QVBoxLayout, QWidget)

from .. import core, fledit
from .. import geometry_lines as lines
from ..fl_editor import FeatureLineEditor
from ..maptool import line_band
from .widgets import (button, combo, fill, fill_surfaces, group, number,
                      surface_picker)

LAYER = "feature lines"


class FeaturesTab(QWidget):
    def __init__(self, dock):
        super().__init__()
        self.dock = dock
        self.cache = None           # (key, index, topology)
        self.picks = []             # [(closed, [(x, y, z), ...])]
        self.drawn = []             # [(points, crs)] lines drawn to drape
        self.bands = []
        self.pick_tool = None
        self.editor = None
        root = QVBoxLayout(self)

        box = group("Surface and output", "fl_surface")
        form = QFormLayout(box)
        self.surface = surface_picker(dock)
        self.surface.currentIndexChanged.connect(lambda _: self._clear())
        form.addRow("Surface", self.surface)
        self.name = QLineEdit("Feature line")
        self.name.setToolTip("Written to the name field of new lines, "
                             "for example Kerb or Batter toe")
        form.addRow("Name", self.name)
        self.thin = number(0, 0, 10, 3, special="Keep all")
        self.thin.setToolTip("Leave out points that lie on the straight "
                             "grade between their neighbours, within "
                             "this height")
        form.addRow("Drop points on grade", self.thin)
        root.addWidget(box)

        box = group("Strings on the surface", "fl_strings")
        form = QFormLayout(box)
        self.method = combo()
        fill(self.method, [("Pick on map", "pick"),
                           ("All grade breaks", "all")])
        self.method.currentIndexChanged.connect(lambda _: self._options())
        form.addRow("Method", self.method)
        self.turn = number(30, 1, 90, 0, " deg")
        self.turn.setToolTip("A string stops where the next edge turns "
                             "more than this")
        form.addRow("Max turn between edges", self.turn)
        self.pick_row = QWidget()
        lay = QVBoxLayout(self.pick_row)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(button("Pick", self.start_pick,
                             tip="Click near a TIN edge to follow its "
                                 "string. Right click: undo."))
        row.addWidget(button("Undo", self.undo))
        row.addWidget(button("Clear", self._clear))
        lay.addLayout(row)
        self.pick_label = QLabel("0 picked")
        lay.addWidget(self.pick_label)
        lay.addWidget(button("Save picked", self.save_picks, True))
        form.addRow(self.pick_row)
        self.all_row = QWidget()
        sub = QFormLayout(self.all_row)
        sub.setContentsMargins(0, 0, 0, 0)
        self.min_break = number(2, 0.1, 90, 1, " deg")
        self.min_break.setToolTip("Change of slope across an edge")
        self.min_length = number(10, 0, 100000)
        self.boundary = QCheckBox("Include outer edge and holes")
        sub.addRow("Min grade break", self.min_break)
        sub.addRow("Min length", self.min_length)
        sub.addRow(self.boundary)
        sub.addRow(button("Extract all", self.extract_all, True))
        form.addRow(self.all_row)
        root.addWidget(box)

        box = group("Create feature lines", "fl_create")
        form = QFormLayout(box)
        self.source = combo()
        fill(self.source, [("From layer (lines or polygons)", "layer"),
                           ("Draw on map", "draw")])
        self.source.currentIndexChanged.connect(lambda _: self._options())
        form.addRow("Lines", self.source)
        self.layer_row = QWidget()
        lay = QVBoxLayout(self.layer_row)
        lay.setContentsMargins(0, 0, 0, 0)
        self.layer = combo()
        self.layer.setToolTip("Line layers, or polygon layers whose outlines "
                              "become closed lines")
        self.selected = QCheckBox("Selected features only")
        lay.addWidget(self.layer)
        lay.addWidget(self.selected)
        form.addRow(self.layer_row)
        self.draw_row = QWidget()
        lay = QHBoxLayout(self.draw_row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(button("Draw", self.draw,
                             tip="Left click: point. Right click: finish."))
        lay.addWidget(button("Clear", self.clear_drawn))
        self.drawn_label = QLabel("0 lines")
        lay.addWidget(self.drawn_label)
        form.addRow(self.draw_row)
        self.levels = combo()
        fill(self.levels, [("From the surface", "surface"),
                           ("Fixed level", "fixed")])
        self.levels.currentIndexChanged.connect(lambda _: self._options())
        form.addRow("Levels", self.levels)
        self.fixed = number(0, -10000, 100000, 3)
        self.fixed_label = QLabel("Level")
        form.addRow(self.fixed_label, self.fixed)
        self.extra = number(0, 0, 10000, special="None")
        self.extra.setToolTip("Extra vertices at this spacing. From the "
                              "surface, a vertex is also added at every "
                              "triangle edge.")
        form.addRow("Extra point every", self.extra)
        form.addRow(button("Create", self.create, True))
        root.addWidget(box)

        box = group("Edit feature line", "fl_edit")
        lay = QVBoxLayout(box)
        lay.addWidget(QLabel("Levels and grades in an editor window. Move, "
                             "add or delete vertices in plan with the "
                             "QGIS vertex tool, then check the levels "
                             "here."))
        lay.itemAt(0).widget().setWordWrap(True)
        lay.addWidget(button("Select line on map", self.select_line, True,
                             tip="Click a line of the feature lines layer"))
        root.addWidget(box)
        root.addStretch()
        self._options()

    # ------------------------------------------------------------ state
    def refresh(self):
        fill_surfaces(self.surface, self.dock)
        fill(self.layer, [(v.name(), v.id()) for v in
                          core.layers_for("breaklines")
                          + core.layers_for("outer")])
        self.setEnabled(self.surface.count() > 0)

    def _options(self):
        pick = self.method.currentData() == "pick"
        self.pick_row.setVisible(pick)
        self.all_row.setVisible(not pick)
        draw = self.source.currentData() == "draw"
        self.draw_row.setVisible(draw)
        self.layer_row.setVisible(not draw)
        fixed = self.levels.currentData() == "fixed"
        self.fixed.setVisible(fixed)
        self.fixed_label.setVisible(fixed)
        if not pick and self.pick_tool is not None:
            self.pick_tool.remove()

    def _crs(self):
        return core.surface_crs(core.load_definition(
            self.dock.path, self._name()))

    def _name(self):
        name = self.surface.currentData()
        if not name:
            raise core.TinError("Choose a surface.")
        return name

    def _topology(self, progress, need_edges):
        """TIN index (and edges) of the surface, kept between runs."""
        name = self._name()
        if core.load_definition(self.dock.path, name)["outdated"]:
            self.dock.log("WARNING: {} has changed since it was last "
                          "built.".format(name))
        xyz, tri = core.load_mesh(self.dock.path, name)
        key = (self.dock.path, name, len(tri), float(xyz[:, 2].sum()))
        if self.cache is None or self.cache[0] != key:
            if progress:
                progress(10, "Indexing {:,} triangles".format(len(tri)))
            self.cache = [key, lines.TinIndex(xyz[tri]), None]
        if need_edges and self.cache[2] is None:
            if progress:
                progress(30, "Finding triangle edges")
            self.cache[2] = lines.TinTopology(self.cache[1])
        return self.cache[1], self.cache[2]

    def _write(self, parts, method):
        name = self.surface.currentData()
        if not parts:
            raise core.TinError("No lines were made.")
        core.write_layer(self.dock.path, "", LAYER, self._crs(),
                         core.feature_line_rows(parts, self.name.text(),
                                                method, name), append=True)
        self.dock.show_layer("", LAYER)
        self.dock.log("{}: {:,} feature line{} added ({})".format(
            name, len(parts), "" if len(parts) == 1 else "s", method))

    # ---------------------------------------------------------- strings
    def start_pick(self):
        def job(progress):
            self._topology(progress, True)
        self.dock.run("Pick", job)
        if self.cache is None or self.cache[2] is None:
            return
        self.pick_tool = self.dock.pick(self._picked, self.undo)

    def _picked(self, point, crs):
        crs_s = self._crs()
        p = QgsCoordinateTransform(crs, crs_s, QgsProject.instance()) \
            .transform(point)
        canvas = self.dock.iface.mapCanvas()
        radius = canvas.mapUnitsPerPixel() * 12
        topo = self.cache[2]
        try:
            edge = topo.nearest_edge(p.x(), p.y(), radius)
        except ValueError as e:
            self.dock.warn(str(e))
            return
        if edge is None:
            self.dock.log("No triangle edge there. Click closer to one.")
            return
        verts, closed, _ = topo.trace(edge, self.turn.value())
        coords = topo.coords(verts, closed, self.thin.value())
        if len(coords) < 2:
            return
        self.picks.append((closed, coords))
        self._show()

    def undo(self):
        if self.picks:
            self.picks.pop()
            self._show()

    def save_picks(self):
        def job(_):
            self._write(self.picks, "pick")
            self.picks = []
            self._show()
        self.dock.run("Save picked", job)

    def extract_all(self):
        def job(progress):
            _, topo = self._topology(progress, True)
            progress(50, "Following grade breaks")
            strings = topo.extract_all(
                self.min_break.value(), self.turn.value(),
                self.boundary.isChecked(), self.min_length.value(), None)
            parts = []
            for verts, closed in strings:
                coords = topo.coords(verts, closed, self.thin.value())
                if len(coords) >= 2:
                    parts.append((closed, coords))
            self._write(parts, "grade break")
        self.dock.run("Extract all", job)

    # ----------------------------------------------------------- drape
    def draw(self):
        def done(pts, crs):
            self.drawn.append((pts, crs))
            self._show()
        self.dock.draw_line(done, "#D84315")

    def clear_drawn(self):
        self.drawn = []
        self._show()

    def _lines(self, crs):
        """2D lines to make into feature lines: [(points, closed)]."""
        out = []
        if self.source.currentData() == "draw":
            if not self.drawn:
                raise core.TinError("Draw a line first.")
            return [(self._move(pts, source, crs), False)
                    for pts, source in self.drawn]
        layer = self.dock.project_layer(self.layer.currentData())
        if layer is None:
            raise core.TinError("Load a line or polygon layer, or draw the "
                                "lines.")
        if self.selected.isChecked() and not layer.selectedFeatureCount():
            raise core.TinError("Nothing is selected in layer '{}'.".format(
                layer.name()))
        polygon = core.geometry_kind(layer) == "polygon"
        for _, geom in core._geometries(layer, crs, self.selected.isChecked()):
            if polygon:
                for poly in core.polygon_rings(geom):
                    for ring in poly:
                        pts = [tuple(p) for p in ring.tolist()]
                        out.append((pts + pts[:1], True))
                continue
            for part in geom.constParts():
                pts = [(v.x(), v.y()) for v in part.vertices()]
                if len(pts) > 1:
                    closed = len(pts) > 3 and pts[0] == pts[-1]
                    out.append((pts, closed))
        return out

    @staticmethod
    def _move(pts, source, crs):
        if source == crs:
            return pts
        move = QgsCoordinateTransform(source, crs, QgsProject.instance())
        return [(q.x(), q.y()) for q in
                (move.transform(QgsPointXY(x, y)) for x, y in pts)]

    def create(self):
        def job(progress):
            crs = self._crs()
            todo = self._lines(crs)
            parts, method = [], "drape"
            fixed = self.levels.currentData() == "fixed"
            if fixed:
                method = "fixed level"
                for pts, closed in todo:
                    line = [(x, y, self.fixed.value()) for x, y in pts]
                    parts.append((closed,
                                  fledit.densify(line, self.extra.value())))
            else:
                index, _ = self._topology(progress, False)
                for i, (pts, closed) in enumerate(todo):
                    progress(40 + 50 * i // max(len(todo), 1), "Draping")
                    got = lines.drape_polyline(
                        index, pts, self.extra.value(), self.thin.value())
                    whole = len(got) == 1 and closed
                    parts += [(whole, part) for part in got]
            self._write(parts, method)
            if self.source.currentData() == "draw":
                self.drawn = []
                self._show()
        self.dock.run("Create feature lines", job)

    # ------------------------------------------------------------ edit
    def select_line(self):
        layer = self._fl_layer()
        if layer is None or not layer.featureCount():
            self.dock.warn("There are no feature lines yet. Create some "
                           "first.")
            return
        self.dock.pick(lambda p, crs: self._edit_at(p, crs), lambda: None,
                       "Click a feature line to edit it. Esc: stop.")

    def _fl_layer(self):
        if not self.dock.path or not core.has_layer(self.dock.path, "",
                                                    LAYER):
            return None
        uri = core.layer_uri(self.dock.path, LAYER)
        for layer in QgsProject.instance().mapLayers().values():
            if core.same_source(layer, uri):
                return layer
        return QgsVectorLayer(uri, LAYER, "ogr")

    def _edit_at(self, point, crs):
        layer = self._fl_layer()
        p = QgsCoordinateTransform(crs, layer.crs(), QgsProject.instance()) \
            .transform(point)
        radius = self.dock.iface.mapCanvas().mapUnitsPerPixel() * 10
        box = QgsRectangle(p.x() - radius, p.y() - radius, p.x() + radius,
                           p.y() + radius)
        click = QgsGeometry.fromPointXY(p)
        best = None
        for feat in layer.getFeatures(QgsFeatureRequest().setFilterRect(box)):
            d = feat.geometry().distance(click)
            if d <= radius and (best is None or d < best[0]):
                best = (d, feat)
        if best is None:
            self.dock.log("No feature line there. Click on one.")
            return
        feat = best[1]
        pts = [(v.x(), v.y(), v.z()) for v in feat.geometry().vertices()]
        if self.editor is None:
            self.editor = FeatureLineEditor(self.dock, self)
        if self.dock.tool is not None:
            self.dock.tool.remove()
            self.dock.tool = None
        self.editor.open_line(feat.id(), pts, layer.crs(), feat["name"])

    def save_line(self, fid, pts):
        """Write edited vertices (and their lengths and levels) back."""
        layer = self._fl_layer()
        if layer.isEditable():
            raise core.TinError("The feature lines layer is being edited "
                                "in QGIS. Save or stop editing first.")
        rows = list(core.feature_line_rows([(False, pts)], "", "", ""))
        geom, values = rows[0]
        prov = layer.dataProvider()
        names = ["len_2d", "len_3d", "z_start", "z_end", "z_min", "z_max",
                 "vertices"]
        changes = {prov.fieldNameIndex(n): v
                   for n, v in zip(names, values[4:])}
        if not (prov.changeGeometryValues({fid: geom})
                and prov.changeAttributeValues({fid: changes})):
            raise core.TinError("Cannot save: " + prov.lastError())
        layer.triggerRepaint()
        self.dock.log("Feature line {} saved ({} vertices).".format(
            fid, len(pts)))

    # ------------------------------------------------------------- map
    def _clear(self):
        self.picks = []
        self._show()

    def clear_map(self):
        canvas = self.dock.iface.mapCanvas()
        for band in self.bands:
            canvas.scene().removeItem(band)
        self.bands = []

    def _show(self):
        """Picked strings (green) and lines drawn to drape (orange)."""
        self.clear_map()
        self.pick_label.setText("{} picked".format(len(self.picks)))
        self.drawn_label.setText("{} lines".format(len(self.drawn)))
        if self.dock.isHidden():
            return
        canvas = self.dock.iface.mapCanvas()
        if self.picks:
            crs = self._crs()
            for _, part in self.picks:
                self.bands.append(line_band(
                    canvas, np.asarray(part)[:, :2], crs, "#2E7D32", 4))
        for pts, crs in self.drawn:
            self.bands.append(line_band(canvas, pts, crs, "#D84315", 2,
                                        dash=True))
