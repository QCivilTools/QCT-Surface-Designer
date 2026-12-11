"""Surface tab: sources, build and contours."""
from qgis.PyQt.QtCore import QSignalBlocker
from qgis.PyQt.QtWidgets import (QFormLayout, QHBoxLayout, QLabel,
                                 QListWidget, QSpinBox, QVBoxLayout, QWidget)

from .. import core
from .. import geometry_tin as engine
from .widgets import button, combo, fill, group, number


class SurfaceTab(QWidget):
    def __init__(self, dock):
        super().__init__()
        self.dock = dock
        root = QVBoxLayout(self)

        box = group("Add data", "add")
        form = QFormLayout(box)
        self.kind = combo()
        fill(self.kind, [(v, k) for k, v in core.KINDS.items()])
        self.kind.currentIndexChanged.connect(lambda _: self.refresh())
        self.layer = combo()
        self.layer.currentIndexChanged.connect(lambda _: self._options())
        self.level = combo()
        self.spacing = number(0, 0, 10, special="Exact (every pixel)")
        self.spacing.setSingleStep(0.01)
        self.spacing.setToolTip(
            "Exact uses every DEM pixel. For a large DEM, set how far the "
            "surface may be from it, for example 0.05 m.")
        form.addRow("Type", self.kind)
        form.addRow("Layer", self.layer)
        self.level_label = QLabel("Level from")
        form.addRow(self.level_label, self.level)
        self.spacing_label = QLabel("Max level error")
        form.addRow(self.spacing_label, self.spacing)
        row = QHBoxLayout()
        row.addWidget(button("Add from layer", self.add))
        self.draw = button("Draw on map", self.draw_boundary,
                           tip="Left click: corner. Right click: finish. "
                               "Esc: cancel.")
        row.addWidget(self.draw)
        form.addRow(row)
        root.addWidget(box)

        box = group("Surface data", "data")
        lay = QVBoxLayout(box)
        self.sources = QListWidget()
        self.sources.setFixedHeight(96)
        self.sources.setToolTip("Where breaklines disagree, the one higher "
                                "in this list is used.")
        lay.addWidget(self.sources)
        row = QHBoxLayout()
        row.addWidget(button("Move up", self.move_up))
        row.addWidget(button("Remove", self.remove))
        lay.addLayout(row)
        form = QFormLayout()
        self.max_edge = number(0, 0, 100000, special="No limit")
        self.max_edge.setToolTip("Longer triangles are removed")
        self.max_edge.valueChanged.connect(lambda _: self._settings())
        self.tol_z = number(0.02, 0.001, 10, 3)
        self.tol_z.setToolTip("Breaklines that meet within this height "
                              "difference are joined. Larger differences "
                              "are reported.")
        self.tol_z.valueChanged.connect(lambda _: self._settings())
        form.addRow("Max triangle length", self.max_edge)
        form.addRow("Level tolerance", self.tol_z)
        lay.addLayout(form)
        self.build_btn = button("Build surface", self.build, True)
        lay.addWidget(self.build_btn)
        self.state = QLabel()
        self.state.setWordWrap(True)
        lay.addWidget(self.state)
        root.addWidget(box)

        box = group("Contours", "contours")
        form = QFormLayout(box)
        self.interval = number(0.5, 0.01, 1000)
        self.major = QSpinBox()
        self.major.setRange(1, 100)
        self.major.setValue(5)
        form.addRow("Interval", self.interval)
        form.addRow("Major every", self.major)
        form.addRow(button("Generate contours", self.contours))
        root.addWidget(box)
        root.addStretch()
        self.refresh()

    # ------------------------------------------------------------ display
    def refresh(self):
        """Update layer choices and the source list."""
        kind = self.kind.currentData()
        fill(self.layer, [(v.name(), v.id()) for v in core.layers_for(kind)])
        self.draw.setVisible(kind in ("outer", "hide"))
        self._options()
        definition = self.dock.definition
        # the Surface group (choose / New) stays usable with no surface
        lay = self.layout()
        for i in range(lay.count()):
            w = lay.itemAt(i).widget()
            if w is not None and w.objectName() != "qct_sd_surface":
                w.setEnabled(definition is not None)
        row = self.sources.currentRow()
        self.sources.clear()
        if definition is None:
            self.state.setText("")
            return
        for s in definition["sources"]:
            text = "{}: {}".format(core.KINDS[s["kind"]], s["name"])
            if s["kind"] == "dem":
                tol = s.get("tolerance", 0)
                text += (" (within {:g} m)".format(tol) if tol
                         else " (exact)")
            elif s.get("z_field"):
                text += " ({})".format(s["z_field"])
            self.sources.addItem(text)
        self.sources.setCurrentRow(min(row, self.sources.count() - 1))
        for box, key in ((self.max_edge, "max_edge"), (self.tol_z, "tol_z")):
            with QSignalBlocker(box):
                box.setValue(definition[key])
        self._state()

    def _state(self):
        old = self.dock.definition["outdated"]
        self.state.setText("Not built, or changed since the last build."
                           if old else "Up to date.")
        self.state.setStyleSheet(
            "color:#b45309;" if old else "color:#2e7d32;")

    def _options(self):
        kind = self.kind.currentData()
        levels = kind in ("points", "breaklines")
        for w in (self.level, self.level_label):
            w.setVisible(levels)
        for w in (self.spacing, self.spacing_label):
            w.setVisible(kind == "dem")
        layer = self.dock.project_layer(self.layer.currentData())
        self.level.clear()
        if levels and layer is not None:
            fill(self.level, core.z_choices(layer))

    # ------------------------------------------------------------ sources
    def _changed(self):
        self.dock.definition["outdated"] = True
        self.dock.save_definition()
        self.refresh()

    def add(self):
        layer = self.dock.project_layer(self.layer.currentData())
        if layer is None:
            self.dock.warn("Load a suitable layer in QGIS first.")
            return
        kind = self.kind.currentData()
        field = core.GEOMETRY_Z
        if kind in ("points", "breaklines"):
            if not self.level.count():
                self.dock.warn("This layer is 2D and has no number field "
                               "for the level.")
                return
            field = self.level.currentData()
        self.dock.definition["sources"].append(core.make_source(
            kind, layer, field, self.spacing.value()))
        self.spacing.setValue(0)
        self._changed()

    def draw_boundary(self):
        kind, name = self.kind.currentData(), self.dock.surface

        def done(geom):
            if self.dock.surface != name:
                self.dock.warn("The active surface changed, so the boundary "
                               "was not added.")
                return
            self.dock.definition["sources"].append(
                core.make_drawn_source(kind, geom))
            self._changed()

        self.dock.draw_polygon(
            core.surface_crs(self.dock.definition), done, kind)

    def remove(self):
        row = self.sources.currentRow()
        if row >= 0:
            del self.dock.definition["sources"][row]
            self._changed()

    def move_up(self):
        row = self.sources.currentRow()
        if row > 0:
            src = self.dock.definition["sources"]
            src[row - 1], src[row] = src[row], src[row - 1]
            self._changed()
            self.sources.setCurrentRow(row - 1)

    def _settings(self):
        self.dock.definition["max_edge"] = self.max_edge.value()
        self.dock.definition["tol_z"] = self.tol_z.value()
        self.dock.definition["outdated"] = True
        self.dock.save_definition()
        self._state()

    # ------------------------------------------------------------ actions
    def build(self):
        self.dock.run("Build surface", self._build)

    def _build(self, progress):
        path, name = self.dock.path, self.dock.surface
        res = core.build_surface(path, name, self.dock.definition, progress)
        crs = core.surface_crs(self.dock.definition)
        st, rep, log = res["stats"], res["report"], self.dock.log
        log("{}: {:,} triangles, levels {:.2f} to {:.2f} m, plan area "
            "{:,.0f} m², surface area {:,.0f} m²".format(
                name, st["triangles"], st["z_min"], st["z_max"],
                st["area_2d"], st["area_3d"]))
        for key, text in (
                ("skipped_faces", "faces skipped (not triangles, or no "
                                  "level)"),
                ("flat", "triangles with no plan area skipped"),
                ("skipped", "points or lines skipped (no level)"),
                ("repeated", "repeated points ignored"),
                ("on_breakline", "points on a breakline ignored (the "
                                 "breakline level is used)")):
            if rep.get(key):
                log("{:,} {}".format(rep[key], text))
        if rep.get("overlaps"):
            log("WARNING: the TIN has triangles on top of each other "
                "({:,} edges). Levels there may be wrong.".format(
                    rep["overlaps"]))
        chk = rep.get("dem_check")
        if chk:
            log("Checked against {:,} DEM pixels: largest difference "
                "{:.3f} m, RMS {:.3f} m, average {:+.3f} m".format(
                    chk["pixels"], chk["max"], chk["rms"], chk["mean"]))
            if chk["max"] > rep["dem_tol"] + 0.001:
                log("WARNING: parts of the surface are further from the DEM "
                    "than you asked. Use a smaller boundary.")
        if rep.get("not_honoured", 0) > 0:
            log("WARNING: {:.2f} m of breakline could not be used as "
                "triangle edges".format(rep["not_honoured"]))
        if res["conflicts"] or core.has_layer(path, name, "conflicts"):
            core.write_layer(path, name, "conflicts", crs,
                             core.conflict_features(res["conflicts"]))
            self.dock.show_layer(name, "conflicts")
        if res["conflicts"]:
            log("WARNING: {:,} places where levels disagree. See the "
                "'{} conflicts' layer.".format(len(res["conflicts"]), name))
        out, stem = core.mesh_path(path, name)
        core.write_mesh(out, res["xyz"], res["tri"], progress)
        self.dock.show_mesh(name, out, stem, crs, st)
        if st["triangles"] > core.MESH_EDGES:
            log("Triangle edges are hidden on the '{} TIN' layer because "
                "there are {:,} triangles. Turn them on in the layer's "
                "Symbology (Mesh) if needed.".format(name, st["triangles"]))
        if core.has_layer(path, name, "contours"):
            log("Contours are from the previous build. Generate them "
                "again.")
        self._state()

    def contours(self):
        self.dock.run("Contours", self._contours)

    def _contours(self, progress):
        path, name = self.dock.path, self.dock.surface
        if self.dock.definition["outdated"]:
            self.dock.log("WARNING: the surface has changed since it was "
                          "last built.")
        step = self.interval.value()
        xyz, tri = core.load_mesh(path, name)
        lines = engine.contours(xyz, tri, step, progress)
        core.write_layer(
            path, name, "contours", core.surface_crs(self.dock.definition),
            core.contour_features(lines, step, self.major.value()), progress)
        self.dock.show_layer(name, "contours")
        self.dock.log("{}: {:,} contours at {:g} m".format(
            name, len(lines), step))
