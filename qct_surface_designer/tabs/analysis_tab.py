"""Analysis tab: alignment, long section and cross sections."""
import numpy as np
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsGeometry, QgsPointXY, QgsProject, QgsWkbTypes)
from qgis.gui import QgsVertexMarker
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QIcon, QPixmap
from qgis.PyQt.QtWidgets import (QCheckBox, QFormLayout, QHBoxLayout, QLabel,
                                 QListWidget, QListWidgetItem, QVBoxLayout,
                                 QWidget)

from .. import core, profile
from ..maptool import line_band
from .widgets import button, combo, fill, group, number

SCOPE = "QCTSurfaceDesigner"


def swatch(colour):
    pix = QPixmap(14, 14)
    pix.fill(QColor(colour))
    return QIcon(pix)


class AnalysisTab(QWidget):
    def __init__(self, dock):
        super().__init__()
        self.dock = dock
        self.drawn = None           # (points, crs) of a drawn alignment
        self.used = None            # (points, crs) of the last run
        self.bands = []
        self.marker = None
        self.window = None
        root = QVBoxLayout(self)

        box = group("Alignment", "an_alignment")
        form = QFormLayout(box)
        self.mode = combo()
        fill(self.mode, [("Draw on map", "draw"), ("From layer", "layer")])
        self.mode.currentIndexChanged.connect(lambda _: self._options())
        form.addRow("Alignment", self.mode)
        self.draw_row = QWidget()
        row = QHBoxLayout(self.draw_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(button("Draw", self.draw,
                             tip="Left click: point. Right click: finish."))
        self.clear_btn = button("Clear", lambda: self._set_drawn(None))
        row.addWidget(self.clear_btn)
        form.addRow(self.draw_row)
        self.layer_row = QWidget()
        lay = QVBoxLayout(self.layer_row)
        lay.setContentsMargins(0, 0, 0, 0)
        self.layer = combo()
        self.layer.setToolTip("Line layers in the project")
        self.selected = QCheckBox("Selected feature")
        self.selected.setToolTip("Use the line selected in QGIS. Without "
                                 "it, the layer must hold one line.")
        lay.addWidget(self.layer)
        lay.addWidget(self.selected)
        form.addRow(self.layer_row)
        self.start = number(0, -1e7, 1e7, 3)
        self.start.setToolTip("Chainage at the start of the alignment")
        form.addRow("Start chainage", self.start)
        self.reverse = QCheckBox("Reverse direction")
        self.reverse.toggled.connect(lambda _: self._options())
        form.addRow(self.reverse)
        self.info = QLabel()
        form.addRow(self.info)
        root.addWidget(box)

        box = group("Surfaces", "an_surfaces")
        lay = QVBoxLayout(box)
        self.surfaces = QListWidget()
        self.surfaces.setFixedHeight(110)
        self.surfaces.setToolTip("Tick the surfaces and DEMs to show. The "
                                 "first one sets the coordinate system.")
        self.surfaces.itemChanged.connect(lambda _: self._colours())
        lay.addWidget(self.surfaces)
        root.addWidget(box)

        box = group("Long section", "an_long")
        form = QFormLayout(box)
        self.step = number(0, 0, 1000, special="Exact")
        self.step.setToolTip("Exact: a level at every triangle edge (TIN) "
                             "or every half pixel (DEM). Or a point every "
                             "so many metres, as well.")
        form.addRow("Sample every", self.step)
        self.interval = number(10, 0.1, 10000)
        self.interval.setToolTip("Chainage step for the table and labels")
        form.addRow("Table every", self.interval)
        form.addRow(button("Long section", self.long_section, True))
        root.addWidget(box)

        box = group("Cross sections", "an_cross")
        form = QFormLayout(box)
        self.every = number(20, 0.1, 10000)
        self.left = number(20, 0.1, 10000)
        self.right = number(20, 0.1, 10000)
        form.addRow("Every", self.every)
        form.addRow("Width left", self.left)
        form.addRow("Width right", self.right)
        form.addRow(button("Cross sections", self.cross_sections, True))
        root.addWidget(box)
        root.addStretch()
        self._options()

    # ------------------------------------------------------------ state
    def reset(self):
        """Another project or design file: forget results."""
        self.used = None
        self._set_drawn(self._saved(), save=False)
        if self.drawn is not None:
            self.mode.setCurrentIndex(self.mode.findData("draw"))

    def refresh(self):
        fill(self.layer, [(v.name(), v.id())
                          for v in core.layers_for("breaklines")])
        ticked = {self.surfaces.item(i).data(Qt.ItemDataRole.UserRole)
                  for i in range(self.surfaces.count())
                  if self.surfaces.item(i).checkState()
                  == Qt.CheckState.Checked}
        refs = [(n, ("surface", n)) for n in self.dock.surface_names()]
        refs += [(v.name(), ("dem", v.id())) for v in core.layers_for("dem")
                 if not v.customProperty("qct_cutfill")]
        self.surfaces.blockSignals(True)
        self.surfaces.clear()
        for label, ref in refs:
            item = QListWidgetItem(label)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setData(Qt.ItemDataRole.UserRole, ref)
            item.setCheckState(Qt.CheckState.Checked if ref in ticked
                               else Qt.CheckState.Unchecked)
            self.surfaces.addItem(item)
        self.surfaces.blockSignals(False)
        self._colours()
        self.setEnabled(bool(self.dock.path))

    def _colours(self):
        self.surfaces.blockSignals(True)    # setIcon fires itemChanged
        k = 0
        for i in range(self.surfaces.count()):
            item = self.surfaces.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                item.setIcon(swatch(profile.COLOURS[k % len(
                    profile.COLOURS)]))
                k += 1
            else:
                item.setIcon(QIcon())
        self.surfaces.blockSignals(False)

    def _refs(self):
        return [self.surfaces.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.surfaces.count())
                if self.surfaces.item(i).checkState()
                == Qt.CheckState.Checked]

    def _options(self):
        """Settings changed: the last run's lines no longer apply."""
        self.used, self.cross_lines = None, []
        draw = self.mode.currentData() == "draw"
        self.draw_row.setVisible(draw)
        self.layer_row.setVisible(not draw)
        self.clear_btn.setEnabled(self.drawn is not None)
        self._show_map()

    # ------------------------------------------------------- alignment
    def draw(self):
        self.dock.draw_line(lambda pts, crs: self._set_drawn((pts, crs)))

    def _set_drawn(self, drawn, save=True):
        self.drawn = drawn
        if save:
            project = QgsProject.instance()
            if drawn is None:
                project.removeEntry(SCOPE, "alignment")
            else:
                project.writeEntry(SCOPE, "alignment", "{}|{}".format(
                    core.crs_text(drawn[1]), QgsGeometry.fromPolylineXY(
                        [QgsPointXY(x, y) for x, y in drawn[0]]).asWkt(4)))
        self._options()

    def _saved(self):
        text = QgsProject.instance().readEntry(SCOPE, "alignment", "")[0]
        if "|" not in text:
            return None
        crs_text, wkt = text.split("|", 1)
        geom = QgsGeometry.fromWkt(wkt)
        crs = QgsCoordinateReferenceSystem(crs_text)
        if geom.isNull() or not crs.isValid():
            return None
        return [(p.x(), p.y()) for p in geom.asPolyline()], crs

    def _from_layer(self):
        layer = self.dock.project_layer(self.layer.currentData())
        if layer is None:
            raise core.TinError("Load a line layer, or draw the alignment.")
        if self.selected.isChecked():
            feats = list(layer.getSelectedFeatures())
            if not feats:
                raise core.TinError("Select the alignment in layer "
                                    "'{}'.".format(layer.name()))
        else:
            feats = list(layer.getFeatures())
            if len(feats) != 1:
                raise core.TinError(
                    "Layer '{}' has {} lines. Select one and tick Selected "
                    "feature.".format(layer.name(), len(feats)))
        geom = QgsGeometry(feats[0].geometry())
        if QgsWkbTypes.isCurvedType(geom.wkbType()):
            geom = QgsGeometry(geom.constGet().segmentize())
        parts = [p for p in (geom.asMultiPolyline() if geom.isMultipart()
                             else [geom.asPolyline()]) if len(p) > 1]
        if not parts:
            raise core.TinError("That feature has no line.")
        best = max(parts, key=lambda p: QgsGeometry.fromPolylineXY(
            p).length())
        return [(p.x(), p.y()) for p in best], layer.crs()

    def alignment(self, crs):
        """The alignment as an (n, 2) array in crs."""
        if self.mode.currentData() == "draw":
            if self.drawn is None:
                raise core.TinError("Draw the alignment first.")
            pts, source = self.drawn
        else:
            pts, source = self._from_layer()
        if source != crs:
            move = QgsCoordinateTransform(source, crs, QgsProject.instance())
            pts = [(q.x(), q.y()) for q in
                   (move.transform(QgsPointXY(x, y)) for x, y in pts)]
        pts = profile.clean_line(pts)
        return pts[::-1] if self.reverse.isChecked() else pts

    def _crs(self, refs):
        kind, key = refs[0]
        if kind == "surface":
            return core.surface_crs(core.load_definition(self.dock.path,
                                                         key))
        return self.dock.project_layer(key).crs()

    # --------------------------------------------------------- results
    def _window(self):
        if self.window is None:
            from ..viewer import SectionWindow
            self.window = SectionWindow(self.dock)
            self.window.hovered.connect(self._hover)
            self.window.section_chosen.connect(self._chosen)
        return self.window

    def _prepare(self, width, progress):
        refs = self._refs()
        if not refs:
            raise core.TinError("Tick at least one surface or DEM.")
        crs = self._crs(refs)
        pts = self.alignment(crs)
        samplers = profile.make_samplers(self.dock.path, refs, crs, pts,
                                         width, progress)
        self.used = (pts, crs)
        self.info.setText("Length {:,.2f} m".format(
            profile.chainages(pts)[-1]))
        return samplers, pts

    def long_section(self):
        def job(progress):
            samplers, pts = self._prepare(0.0, progress)
            res = profile.long_section(samplers, pts, self.step.value(),
                                       self.start.value(), progress)
            res["crs"] = self.used[1]
            self.cross_lines = []
            self._show_map()
            self._window().show_long(res, self.interval.value())
            for s in res["series"]:
                n = sum(len(d) for d, _ in s["parts"])
                self.dock.log("Long section {}: {:,} points{}".format(
                    s["name"], n, "" if s["parts"] else
                    " (not under the alignment)"))
        self.dock.run("Long section", job)

    def cross_sections(self):
        def job(progress):
            width = max(self.left.value(), self.right.value())
            samplers, pts = self._prepare(width, progress)
            res = profile.cross_sections(
                samplers, pts, self.every.value(), self.left.value(),
                self.right.value(), self.step.value(), self.start.value(),
                progress)
            res["pts"], res["crs"] = pts, self.used[1]
            self.cross_lines = [s["line"] for s in res["sections"]]
            self._show_map()
            self._window().show_cross(res)
            self.dock.log("{:,} cross sections".format(
                len(res["sections"])))
        self.dock.run("Cross sections", job)

    # ------------------------------------------------------------- map
    cross_lines = []

    def clear_map(self):
        canvas = self.dock.iface.mapCanvas()
        for band in self.bands:
            canvas.scene().removeItem(band)
        self.bands = []
        if self.marker is not None:
            canvas.scene().removeItem(self.marker)
            self.marker = None

    def _show_map(self):
        """Alignment (purple, with its start marked) and sections."""
        self.clear_map()
        if self.dock.isHidden():
            return
        canvas = self.dock.iface.mapCanvas()
        line = None
        if self.used is not None:
            line = self.used
        elif self.mode.currentData() == "draw" and self.drawn is not None:
            pts = self.drawn[0][::-1] if self.reverse.isChecked() \
                else self.drawn[0]
            line = (np.asarray(pts), self.drawn[1])
        if line is None:
            return
        pts, crs = line
        for sec in self.cross_lines:
            self.bands.append(line_band(canvas, sec, crs, "#9E9E9E", 1))
        self.bands.append(line_band(canvas, pts, crs, "#6A1B9A", 3))
        a = np.asarray(pts[0])
        d = np.asarray(pts[1]) - a
        d = d / max(np.hypot(*d), 1e-9) * canvas.mapUnitsPerPixel() * 12
        self.bands.append(line_band(canvas, [a + (-d[1], d[0]),
                                             a - (-d[1], d[0])], crs,
                                    "#6A1B9A", 3))

    def _point(self, dist_from_start):
        pts, crs = self.used
        ch = profile.chainages(pts)
        p, _ = profile.point_at(pts, ch, dist_from_start)
        move = QgsCoordinateTransform(crs, self.dock.canvas_crs(),
                                      QgsProject.instance())
        return move.transform(QgsPointXY(p[0], p[1]))

    def _hover(self, chainage):
        canvas = self.dock.iface.mapCanvas()
        if chainage is None or self.used is None:
            if self.marker is not None:
                self.marker.hide()
            return
        if self.marker is None:
            self.marker = QgsVertexMarker(canvas)
            self.marker.setColor(QColor("#D32F2F"))
            self.marker.setIconSize(14)
            self.marker.setPenWidth(3)
            self.marker.setIconType(QgsVertexMarker.IconType.ICON_CROSS)
        self.marker.setCenter(self._point(chainage - self.start.value()))
        self.marker.show()

    def _chosen(self, row):
        if self.used is None or not self.cross_lines:
            return
        self._show_map()
        canvas = self.dock.iface.mapCanvas()
        self.bands.append(line_band(canvas, self.cross_lines[row],
                                    self.used[1], "#D32F2F", 3))
