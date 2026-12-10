"""Exchange tab: a surface as other layers and files."""
from qgis.PyQt.QtWidgets import QCheckBox, QFormLayout, QVBoxLayout, QWidget

from .. import core
from .widgets import button, fill_surfaces, group, number, surface_picker


class ExchangeTab(QWidget):
    def __init__(self, dock):
        super().__init__()
        self.dock = dock
        self.pixel = None
        root = QVBoxLayout(self)
        box = group("Surface", "ex_surface")
        form = QFormLayout(box)
        self.surface = surface_picker(dock)
        self.surface.currentIndexChanged.connect(lambda _: self._pixel())
        form.addRow("Surface", self.surface)
        self.view = QCheckBox("Only in the current map view")
        self.view.setToolTip("For large surfaces: convert just the triangles "
                             "and points you can see")
        form.addRow(self.view)
        root.addWidget(box)

        box = group("Convert to layers", "ex_layers")
        lay = QVBoxLayout(box)
        lay.addWidget(button(
            "Triangles (3D polygons)", lambda: self.layer("triangles"),
            tip="Each triangle with corner levels, average level, slope %, "
                "aspect and area"))
        lay.addWidget(button("Points (3D)", lambda: self.layer("points"),
                             tip="Every triangle corner as a 3D point"))
        lay.addWidget(button("Outline (polygon)", lambda: self.layer(
            "outline"), tip="The outer edge of the surface, with holes"))
        root.addWidget(box)

        box = group("Raster surface (GeoTIFF)", "ex_tif")
        form = QFormLayout(box)
        self.cell = number(0.5, 0.05, 100)
        form.addRow("Cell size", self.cell)
        form.addRow(button("Export GeoTIFF", self.geotiff))
        root.addWidget(box)

        box = group("Points file (point, E, N, Z, code)", "ex_csv")
        lay = QVBoxLayout(box)
        lay.addWidget(button("Export CSV", self.points))
        root.addWidget(box)
        root.addStretch()

    def refresh(self):
        fill_surfaces(self.surface, self.dock)
        self.setEnabled(self.surface.count() > 0)
        self._pixel()

    def _pixel(self):
        """Suggest the DEM's own pixel size for a surface made from one."""
        name = self.surface.currentData()
        if not name or name == (self.pixel or ("",))[0]:
            return
        pixel = core.load_definition(self.dock.path, name).get("pixel")
        self.pixel = (name, pixel)
        self.cell.setValue(pixel or 0.5)

    def _name(self):
        name = self.surface.currentData()
        if not name:
            raise core.TinError("Choose a surface.")
        if core.load_definition(self.dock.path, name)["outdated"]:
            self.dock.log("WARNING: {} has changed since it was last "
                          "built.".format(name))
        return name

    def layer(self, what):
        def job(progress):
            name = self._name()
            xyz, tri = core.load_mesh(self.dock.path, name)
            box = None
            if self.view.isChecked() and what != "outline":
                box = self.dock.view_box(core.surface_crs(
                    core.load_definition(self.dock.path, name)))
            xyz, tri = core.in_box(xyz, tri, box)
            if not len(tri):
                raise core.TinError("No part of {} is in the map "
                                    "view.".format(name))
            rows = {"triangles": lambda: core.tin_features(xyz, tri),
                    "points": lambda: core.point_features(xyz),
                    "outline": lambda: core.outline_features(xyz, tri)}
            crs = core.surface_crs(core.load_definition(self.dock.path, name))
            core.write_layer(self.dock.path, name, what, crs, rows[what](),
                             progress)
            self.dock.show_layer(name, what)
            count = {"triangles": len(tri), "points": len(xyz),
                     "outline": 1}[what]
            self.dock.log("{}: '{} {}' layer written{}".format(
                name, name, what, "" if what == "outline" else
                " ({:,} {})".format(count, what)))
        self.dock.run("Convert", job)

    def geotiff(self):
        name = self.surface.currentData()
        if not name:
            return
        out = self.dock.ask_save("Export GeoTIFF", name + ".tif",
                                 "GeoTIFF (*.tif)")
        if not out:
            return
        if self.dock.in_project(out):
            self.dock.warn("That file is open in the project. Remove the "
                           "layer first or choose another name.")
            return

        def job(progress):
            self._name()
            w, h = core.export_geotiff(self.dock.path, name,
                                       self.cell.value(), out, progress)
            self.dock.add_raster(out)
            self.dock.log("Saved {} ({:,} x {:,} cells)".format(out, w, h))
        self.dock.run("Export GeoTIFF", job)

    def points(self):
        name = self.surface.currentData()
        if not name:
            return
        out = self.dock.ask_save("Export points", name + ".csv",
                                 "CSV (*.csv)")
        if not out:
            return

        def job(_):
            self._name()
            n = core.export_points_csv(self.dock.path, name, out)
            self.dock.log("Saved {:,} points to {}".format(n, out))
        self.dock.run("Export points", job)
