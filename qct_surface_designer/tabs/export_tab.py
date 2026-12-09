"""Export tab: the active surface as GeoTIFF or CSV points."""
from qgis.PyQt.QtWidgets import QFormLayout, QGroupBox, QVBoxLayout, QWidget

from .. import core
from .widgets import button, number


class ExportTab(QWidget):
    def __init__(self, dock):
        super().__init__()
        self.dock = dock
        self.pixel = None
        root = QVBoxLayout(self)
        box = QGroupBox("Raster surface from TIN (GeoTIFF)")
        form = QFormLayout(box)
        self.cell = number(0.5, 0.05, 100)
        form.addRow("Cell size", self.cell)
        form.addRow(button("Export GeoTIFF", self.geotiff))
        root.addWidget(box)
        box = QGroupBox("TIN points (point, E, N, Z, code)")
        lay = QVBoxLayout(box)
        lay.addWidget(button("Export CSV", self.points))
        root.addWidget(box)
        root.addStretch()

    def refresh(self):
        definition = self.dock.definition
        self.setEnabled(definition is not None)
        # suggest the DEM's own pixel size for a surface made from one
        pixel = (self.dock.surface, (definition or {}).get("pixel"))
        if pixel != self.pixel:
            self.pixel = pixel
            self.cell.setValue(pixel[1] or 0.5)

    def _warn(self):
        if self.dock.definition["outdated"]:
            self.dock.log("WARNING: the surface has changed since it was "
                          "last built.")

    def geotiff(self):
        name = self.dock.surface
        out = self.dock.ask_save("Export GeoTIFF", name + ".tif",
                                 "GeoTIFF (*.tif)")
        if not out:
            return
        if self.dock.in_project(out):
            self.dock.warn("That file is open in the project. Remove the "
                           "layer first or choose another name.")
            return

        def job(progress):
            self._warn()
            w, h = core.export_geotiff(self.dock.path, name,
                                       self.cell.value(), out, progress)
            self.dock.add_raster(out)
            self.dock.log("Saved {} ({:,} x {:,} cells)".format(out, w, h))
        self.dock.run("Export GeoTIFF", job)

    def points(self):
        name = self.dock.surface
        out = self.dock.ask_save("Export points", name + ".csv",
                                 "CSV (*.csv)")
        if not out:
            return

        def job(_):
            self._warn()
            n = core.export_points_csv(self.dock.path, name, out)
            self.dock.log("Saved {:,} points to {}".format(n, out))
        self.dock.run("Export points", job)
