"""Earthworks tab: cut and fill between two surfaces."""
import os
import re

from qgis.PyQt.QtWidgets import (QCheckBox, QFormLayout,
                                 QHBoxLayout, QLabel, QVBoxLayout, QWidget)

from .. import core
from .ranges import RangeTable
from .widgets import button, combo, fill, group, number


class EarthworksTab(QWidget):
    def __init__(self, dock):
        super().__init__()
        self.dock = dock
        self.result = None
        self.drawn = None       # (geometry, crs)
        self.depth_layer = ""   # id of the latest depth map
        root = QVBoxLayout(self)
        box = group("Compare", "compare")
        form = QFormLayout(box)
        self.base, self.design = combo(), combo()
        form.addRow("Existing", self.base)
        form.addRow("Design", self.design)
        self.mode = combo()
        fill(self.mode, [("Whole overlap", "all"), ("From layer", "layer"),
                         ("Draw on map", "draw")])
        self.mode.currentIndexChanged.connect(lambda _: self._options())
        form.addRow("Boundary", self.mode)
        self.layer_row = QWidget()
        lay = QVBoxLayout(self.layer_row)
        lay.setContentsMargins(0, 0, 0, 0)
        self.area = combo()
        self.area.setToolTip("Polygon layers in the project")
        self.selected = QCheckBox("Selected features only")
        lay.addWidget(self.area)
        lay.addWidget(self.selected)
        form.addRow(self.layer_row)
        self.draw_row = QWidget()
        lay = QVBoxLayout(self.draw_row)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(button("Draw", self.draw_area,
                             tip="Left click: corner. Right click: finish. "
                                 "Backspace: undo. Esc: cancel."))
        self.clear_btn = button("Clear", self.clear_area)
        row.addWidget(self.clear_btn)
        lay.addLayout(row)
        self.drawn_label = QLabel()
        lay.addWidget(self.drawn_label)
        form.addRow(self.draw_row)
        self.cell = number(0.5, 0.05, 100)
        self.cell.setToolTip("Smaller cells are more accurate but slower")
        form.addRow("Cell size", self.cell)
        self.depth = QCheckBox("Add cut/fill depth map")
        self.depth.setChecked(True)
        form.addRow(self.depth)
        form.addRow(button("Calculate earthworks", self.calculate, True))
        root.addWidget(box)
        box = group("Result (solid volumes)", "result")
        lay = QVBoxLayout(box)
        self.text = QLabel("No result yet.")
        self.text.setWordWrap(True)
        lay.addWidget(self.text)
        self.save_btn = button("Save CSV", self.save_csv)
        self.save_btn.setEnabled(False)
        lay.addWidget(self.save_btn)
        root.addWidget(box)
        box = group("Depth ranges (cut -, fill +)", "ranges")
        lay = QVBoxLayout(box)
        self.ranges = RangeTable()
        self.ranges.changed.connect(self._restyle)
        lay.addWidget(self.ranges)
        root.addWidget(box)
        root.addStretch()
        self._options()

    def _options(self):
        mode = self.mode.currentData()
        self.layer_row.setVisible(mode == "layer")
        self.draw_row.setVisible(mode == "draw")
        self.clear_btn.setEnabled(self.drawn is not None)
        self.drawn_label.setText(
            "Drawn: {:,.1f} m²".format(self.drawn[0].area())
            if self.drawn else "Nothing drawn yet.")
        self.dock.show_outlines()

    def reset(self):
        """Start again when another design file or project opens."""
        self.result = None
        self.depth_layer = ""
        self.ranges.load()
        self.drawn = self.dock.saved_area()
        if self.drawn is not None:
            self.mode.setCurrentIndex(self.mode.findData("draw"))
        self._options()
        self.text.setText("No result yet.")
        self.save_btn.setEnabled(False)

    def refresh(self):
        names = self.dock.surface_names()
        items = [("Surface: " + n, ("surface", n)) for n in names]
        items += [("DEM: " + v.name(), ("dem", v.id()))
                  for v in core.layers_for("dem")
                  if not v.customProperty("qct_cutfill")]
        fresh = self.design.count() == 0
        fill(self.base, items)
        fill(self.design, items)
        if fresh and len(items) > 1:
            self.design.setCurrentIndex(1)
        fill(self.area, [
            (v.name(), v.id()) for v in core.layers_for("outer")
            if not v.source().endswith(" TIN")])
        self.setEnabled(bool(self.dock.path))

    def draw_area(self):
        crs = self.dock.canvas_crs()

        def done(geom):
            self._set_area((geom, crs))

        self.dock.draw_polygon(crs, done, "area")

    def clear_area(self):
        self._set_area(None)

    def _set_area(self, drawn):
        self.drawn = drawn
        self.dock.save_area(drawn)
        self._options()

    def _polygons(self, crs):
        """(boundary polygons or None, description for the report)."""
        mode = self.mode.currentData()
        if mode == "draw":
            if self.drawn is None:
                raise core.TinError("Draw the boundary first.")
            return core.polygon_rings(
                self.dock.to_crs(*self.drawn, crs)), "Drawn on map"
        if mode == "layer":
            layer = self.dock.project_layer(self.area.currentData())
            if layer is None:
                raise core.TinError("Load a polygon layer for the boundary, "
                                    "or draw it on the map.")
            only = self.selected.isChecked()
            return (core.layer_polygons(layer, crs, only),
                    layer.name() + (" (selected features)" if only else ""))
        return None, "Whole overlap"

    def calculate(self):
        self.dock.run("Earthworks", self._calculate)

    def _calculate(self, progress):
        if self.base.currentIndex() < 0 or (
                self.base.currentData() == self.design.currentData()):
            raise core.TinError("Choose two different surfaces.")
        self.result = None
        self.save_btn.setEnabled(False)
        self.text.setText("No result yet.")
        base = core.Model(self.dock.path, tuple(self.base.currentData()))
        design = core.Model(self.dock.path, tuple(self.design.currentData()))
        for m in (base, design):
            if m.outdated:
                self.dock.log("WARNING: {} has changed since it was last "
                              "built.".format(m.name))
        polygons, area_name = self._polygons(base.crs)
        out = self._depth_path(base, design) if self.depth.isChecked() else ""
        res, (depth, weight) = core.earthworks(
            base, design, self.cell.value(), polygons, out, progress)
        self.ranges.set_grid((depth, weight, self.cell.value()))
        res["area_name"] = area_name
        self.result = res
        self.text.setText("<table>" + "".join(
            "<tr><td>{}&nbsp;&nbsp;</td><td align='right'><b>{:,.{}f}</b> "
            "{}</td></tr>".format(lb, v, 2 if u == "m" else 1, u)
            for lb, v, u in core.earthworks_rows(res)) + "</table>")
        self.save_btn.setEnabled(True)
        self.dock.log("{} to {}: cut {:,.1f} m³, fill {:,.1f} m³".format(
            base.name, design.name, res["cut_volume"], res["fill_volume"]))
        if res.get("missing_area", 0) > 0.01 * res["total_area"]:
            self.dock.log("WARNING: {:,.0f} m² of the area has no data on "
                          "one of the surfaces and is not counted.".format(
                              res["missing_area"]))
        if out:
            self.depth_layer = self.dock.show_depth(
                out, res, self.ranges.ranges)

    def _restyle(self):
        """Ranges changed: restyle the latest depth map if it is open."""
        self.dock.style_depth(self.depth_layer, self.ranges.ranges)

    def _depth_path(self, base, design):
        """A new file each time, as Windows locks rasters in use."""
        stem = re.sub(r"[^\w.-]+", "_", "{}_cutfill_{}_{}".format(
            os.path.splitext(self.dock.path)[0].replace("\\", "/")
            .rsplit("/", 1)[-1], base.name, design.name))
        folder, n = os.path.dirname(self.dock.path), 1
        while True:
            path = os.path.join(folder, "{}_{}.tif".format(stem, n))
            if not os.path.exists(path):
                return path
            n += 1

    def save_csv(self):
        out = self.dock.ask_save("Save earthworks", "earthworks.csv",
                                 "CSV (*.csv)")
        if out:
            self.dock.run("Save CSV", lambda _: (
                core.export_earthworks_csv(self.result, out,
                                           self.ranges.rows()),
                self.dock.log("Saved " + out)))
