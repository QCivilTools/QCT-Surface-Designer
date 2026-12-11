"""Main dock panel. Holds the open design file and runs the tabs."""
import configparser
from datetime import datetime
import os
import sqlite3
import traceback

from qgis.core import (Qgis, QgsColorRampShader,
                       QgsCoordinateReferenceSystem,
                       QgsCoordinateTransform, QgsFeature, QgsFillSymbol,
                       QgsGeometry,
                       QgsLineSymbol,
                       QgsMarkerSymbol, QgsMeshDatasetIndex, QgsMeshLayer,
                       QgsMessageLog,
                       QgsProject,
                       QgsRasterLayer, QgsRasterShader,
                       QgsRendererCategory, QgsCategorizedSymbolRenderer,
                       QgsSingleBandPseudoColorRenderer,
                       QgsSingleSymbolRenderer, QgsStyle, QgsVectorLayer)
from qgis.PyQt.QtCore import QSettings, Qt, QTimer
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (QApplication, QDockWidget,
                                 QFileDialog, QHBoxLayout,
                                 QInputDialog, QLabel, QMessageBox,
                                 QPlainTextEdit, QProgressBar, QScrollArea,
                                 QSplitter, QTabWidget, QTextBrowser,
                                 QVBoxLayout, QWidget)

from . import core, help_text
from .maptool import LineTool, PickTool, PolygonTool, outline
from .tabs.earthworks_tab import EarthworksTab
from .tabs.analysis_tab import AnalysisTab
from .tabs.exchange_tab import ExchangeTab
from .tabs.features_tab import FeaturesTab
from .tabs.planned_tab import PlannedTab
from .tabs.surface_tab import SurfaceTab
from .tabs.widgets import button, combo, fill, group

TITLE = "QCT Surface Designer"
SCOPE = "QCTSurfaceDesigner"
WIDE = 640          # panel width at which Help and Log move beside the tools


def plugin_version():
    meta = configparser.ConfigParser(interpolation=None)
    meta.read(os.path.join(os.path.dirname(__file__), "metadata.txt"),
              encoding="utf-8")
    return meta.get("general", "version")


class SurfaceDesignerDock(QDockWidget):
    def __init__(self, iface):
        super().__init__(TITLE, iface.mainWindow())
        self.setObjectName("QCTSurfaceDesignerDock")
        self.iface = iface
        self.path = ""              # open design file
        self.surface = ""           # active surface name
        self.definition = None
        self.busy = False
        self.tool = None
        self.bands = []             # outlines kept on the map
        self.ready = False
        self._build_ui()
        self.ready = True
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.refresh)
        project = QgsProject.instance()
        project.layersAdded.connect(self._layers_changed)
        project.layersRemoved.connect(self._layers_changed)
        project.readProject.connect(self._project_changed)
        project.cleared.connect(self._project_changed)
        iface.mapCanvas().destinationCrsChanged.connect(self.show_outlines)
        self._project_changed()

    def _build_ui(self):
        body = QWidget()
        root = QVBoxLayout(body)
        box = group("Design file", "file")
        row = QHBoxLayout(box)
        self.file_label = QLabel()
        self.file_label.setMinimumWidth(10)
        row.addWidget(self.file_label, 1)
        row.addWidget(button("New file", self.new_file, tip="New design file"))
        row.addWidget(button("Open", self.open_file,
                             tip="Open a design file"))
        self.float_btn = button("Float", self.toggle_float,
                                tip="Use the panel as its own window, or "
                                    "dock it again")
        row.addWidget(self.float_btn)
        root.addWidget(box)
        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideNone)
        self.surface_tab = SurfaceTab(self)
        self.earthworks_tab = EarthworksTab(self)
        self.exchange_tab = ExchangeTab(self)
        self.analysis_tab = AnalysisTab(self)
        self.features_tab = FeaturesTab(self)
        # the Definition tab's own surface: choose, add, delete
        box = group("Surface", "surface")
        row = QHBoxLayout(box)
        self.surfaces = combo()
        self.surfaces.currentIndexChanged.connect(
            lambda _: self.set_surface(self.surfaces.currentData() or ""))
        row.addWidget(self.surfaces, 1)
        self.new_btn = button("New", self.new_surface, tip="New surface")
        self.del_btn = button("Delete", self.delete_surface,
                              tip="Delete this surface")
        row.addWidget(self.new_btn)
        row.addWidget(self.del_btn)
        self.surface_tab.layout().insertWidget(0, box)
        self.all_tabs = [
            (self.surface_tab, "Definition"),
            (self.analysis_tab, "Analysis"),
            (self.features_tab, "Feature Lines"),
            (PlannedTab("grading"), "Grading"),
            (self.earthworks_tab, "Earthworks"),
            (PlannedTab("edits"), "Edits"),
            (self.exchange_tab, "Exchange")]
        for tab, name in self.all_tabs:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(tab)
            self.tabs.addTab(scroll, name)
        root.addWidget(self.tabs, 1)
        self.progress = QProgressBar()
        self.progress.setValue(0)
        root.addWidget(self.progress)
        self.last = QLabel()
        self.last.setToolTip("Latest message. The full list is in the Log "
                             "tab.")
        self.last.setMinimumWidth(10)
        root.addWidget(self.last)
        row = QHBoxLayout()
        row.addWidget(QLabel("Version " + plugin_version()), 1)
        self.help_btn = button("Hide help and log", self.toggle_help)
        row.addWidget(self.help_btn)
        root.addLayout(row)
        self.body = body
        body.setMinimumWidth(320)
        # right side: Help and Log
        self.help = QTextBrowser()
        self.help.setOpenExternalLinks(True)
        log_page = QWidget()
        lay = QVBoxLayout(log_page)
        lay.setContentsMargins(0, 0, 0, 0)
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumBlockCount(5000)
        lay.addWidget(self.log_box)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button("Clear", self.log_box.clear))
        row.addWidget(button("Save log", self.save_log))
        lay.addLayout(row)
        self.side = QTabWidget()
        self.side.addTab(self.help, "Help")
        self.side.addTab(log_page, "Log")
        self.side.setMinimumWidth(200)
        self.side.setMinimumHeight(160)
        self.side.setVisible(
            QSettings().value(SCOPE + "/help", "yes") != "no")
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.addWidget(body)
        self.split.addWidget(self.side)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setChildrenCollapsible(False)
        self.setWidget(self.split)
        self.tabs.currentChanged.connect(self._help_page)
        self._help_page()
        self.topLevelChanged.connect(self._floated)
        self.help_btn.setText("Hide help and log" if not self.side.isHidden()
                              else "Show help and log")

    def shutdown(self):
        """Disconnect from QGIS before the plugin is unloaded."""
        project = QgsProject.instance()
        project.layersAdded.disconnect(self._layers_changed)
        project.layersRemoved.disconnect(self._layers_changed)
        project.readProject.disconnect(self._project_changed)
        project.cleared.disconnect(self._project_changed)
        self.timer.stop()
        self.save_place()
        if self.tool is not None:
            self.tool.remove()
            self.tool = None
        canvas = self.iface.mapCanvas()
        canvas.destinationCrsChanged.disconnect(self.show_outlines)
        for band in self.bands:
            canvas.scene().removeItem(band)
        self.bands = []
        self.analysis_tab.clear_map()
        self.features_tab.clear_map()
        if self.analysis_tab.window is not None:
            self.analysis_tab.window.close()
        if self.features_tab.editor is not None:
            self.features_tab.editor.history = []
            self.features_tab.editor.close()
        self.ready = False

    # ------------------------------------------------- messages and jobs
    def log(self, text):
        """Add a line to the Log tab and the QGIS Log Messages panel."""
        self.log_box.appendPlainText(
            "{}  {}".format(datetime.now().strftime("%H:%M:%S"), text))
        self.log_box.verticalScrollBar().setValue(
            self.log_box.verticalScrollBar().maximum())
        self.last.setText(text)
        self.last.setStyleSheet("color:#b45309;" if text.startswith(
            "WARNING") else "")
        QgsMessageLog.logMessage(text, TITLE, Qgis.MessageLevel.Info)

    def warn(self, text):
        self.log(text)
        self.last.setStyleSheet("color:#c62828;")
        if not self.side.isHidden():
            self.side.setCurrentIndex(1)
        self.iface.messageBar().pushMessage(
            TITLE, text, Qgis.MessageLevel.Warning, 8)

    def _tick(self, value, text):
        self.progress.setValue(int(value))
        self.progress.setFormat(text + " %p%")
        QApplication.processEvents()

    def run(self, title, job):
        """Run job(progress) with the panel locked and errors shown."""
        if self.busy:
            return
        self.busy = True
        self.body.setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._tick(0, title)
            job(self._tick)
        except (core.TinError, OSError, sqlite3.Error) as e:
            self.warn("{}: {}".format(title, e))
        except MemoryError:
            self.warn(title + ": not enough memory. Use a smaller area, "
                      "fewer points or larger cells.")
        except Exception as e:  # noqa: BLE001 - keep QGIS usable, log it
            QgsMessageLog.logMessage(traceback.format_exc(), TITLE,
                                     Qgis.MessageLevel.Critical)
            self.warn("{} failed: {}. Details are in the QGIS Log "
                      "Messages panel.".format(title, e))
        finally:
            QApplication.restoreOverrideCursor()
            self.body.setEnabled(True)
            self.busy = False
            self.progress.setValue(0)
            self.progress.setFormat("%p%")
            self.refresh()

    # --------------------------------------------- project / design file
    def _layers_changed(self, *_):
        self.timer.start(200)

    def _project_changed(self, *_):
        path, _ok = QgsProject.instance().readEntry(SCOPE, "design_file", "")
        if path:
            path = QgsProject.instance().readPath(path)
            if not core.is_design_file(path):
                self.log("Design file not found: " + path)
                path = ""
        self._use_file(path)

    def _use_file(self, path):
        self.path = path
        self.surface, self.definition = "", None
        self.earthworks_tab.reset()
        self.analysis_tab.reset()
        self.file_label.setText(os.path.basename(path) or "No design file")
        self.file_label.setToolTip(path)
        names = self.surface_names()
        fill(self.surfaces, [(n, n) for n in names])
        self.set_surface(self.surfaces.currentData() or "")

    def _remember(self, path):
        project = QgsProject.instance()
        project.writeEntry(SCOPE, "design_file", project.writePath(path))
        self._use_file(path)

    def new_file(self):
        path = self.ask_save("New design file", "design.gpkg",
                             "GeoPackage (*.gpkg)", confirm=False)
        if not path:
            return

        def job(_):
            core.create_design_file(path)
            self._remember(path)
            self.log("Design file: " + path)
        self.run("New design file", job)

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open design file", self._folder(), "GeoPackage (*.gpkg)")
        if not path:
            return
        if core.is_design_file(path):
            self._remember(path)
        else:
            self.warn("That GeoPackage has no QCT surfaces. Use New file "
                      "to add surfaces to it.")

    def surface_names(self):
        return core.surface_names(self.path) if self.path else []

    def set_surface(self, name):
        self.surface = name
        self.definition = (core.load_definition(self.path, name)
                           if name else None)
        self.refresh()

    def save_definition(self):
        core.save_definition(self.path, self.surface, self.definition)

    def new_surface(self):
        crs = QgsProject.instance().crs()
        if not crs.isValid() or crs.isGeographic():
            self.warn("Set the project to a metre coordinate system such "
                      "as NZTM2000 (EPSG:2193) first.")
            return
        name, ok = QInputDialog.getText(self, "New surface", "Surface name")
        name = name.strip()
        if not ok or not name:
            return
        if not all(c.isalnum() or c in " _-." for c in name):
            self.warn("Use letters, numbers, spaces, _ - and . only.")
            return
        if name.lower() in [n.lower() for n in self.surface_names()]:
            self.warn("There is already a surface called " + name)
            return
        self.add_surface(name, crs)

    def add_surface(self, name, crs):
        core.save_definition(self.path, name, core.new_definition(crs))
        fill(self.surfaces, [(n, n) for n in self.surface_names()])
        self.surfaces.setCurrentIndex(self.surfaces.findData(name))
        self.set_surface(name)

    def delete_surface(self):
        yes = QMessageBox.StandardButton.Yes
        if QMessageBox.question(
                self, "Delete surface",
                "Delete surface '{}'? Its contour layer and TIN mesh "
                "file are kept.".format(self.surface),
                yes | QMessageBox.StandardButton.No) != yes:
            return
        core.delete_surface(self.path, self.surface)
        fill(self.surfaces, [(n, n) for n in self.surface_names()])
        self.set_surface(self.surfaces.currentData() or "")

    def refresh(self):
        if self.busy:
            return
        self.new_btn.setEnabled(bool(self.path))
        self.del_btn.setEnabled(bool(self.surface))
        for tab, _ in self.all_tabs:
            tab.refresh()
        self.show_outlines()

    # ---------------------------------------------------- helpers for tabs
    def project_layer(self, layer_id):
        return QgsProject.instance().mapLayer(layer_id) if layer_id else None

    def canvas_crs(self):
        return self.iface.mapCanvas().mapSettings().destinationCrs()

    def to_crs(self, geom, source, target):
        geom = QgsGeometry(geom)
        if source != target:
            geom.transform(QgsCoordinateTransform(
                source, target, QgsProject.instance()))
        return geom

    def draw_polygon(self, crs, done, kind):
        """Let the user draw a polygon; done(geometry in crs) follows."""
        canvas = self.iface.mapCanvas()
        if self.tool is not None:
            self.tool.remove()
        before = canvas.mapTool()
        self.tool = tool = PolygonTool(canvas, kind)
        source = self.canvas_crs()

        tool.drawn.connect(
            lambda geom: done(self.to_crs(geom, source, crs)))
        tool.failed.connect(self.warn)
        canvas.setMapTool(tool)
        if before is not None:
            tool.stopped.connect(lambda: QTimer.singleShot(
                0, lambda: self._restore(before)))
        self.log("Left click: corner. Right click: finish. Backspace: "
                 "undo. Esc: cancel.")

    def use_tool(self, tool, message):
        """Make tool the map tool; the previous one comes back after."""
        canvas = self.iface.mapCanvas()
        if self.tool is not None:
            self.tool.remove()
        before = canvas.mapTool()
        self.tool = tool
        canvas.setMapTool(tool)
        if before is not None and before is not tool:
            tool.stopped.connect(lambda: QTimer.singleShot(
                0, lambda: self._restore(before)))
        self.log(message)

    def draw_line(self, done, colour="#6A1B9A"):
        """Let the user draw a polyline; done(points, crs) follows."""
        tool = LineTool(self.iface.mapCanvas(), colour)
        crs = self.canvas_crs()
        tool.drawn.connect(lambda pts: done(pts, crs))
        self.use_tool(tool, "Left click: point. Right click or Enter: "
                            "finish. Backspace: undo. Esc: cancel.")

    def pick(self, picked, undo, message=None):
        """Pick points on the map; picked(point, crs) per click."""
        tool = PickTool(self.iface.mapCanvas())
        crs = self.canvas_crs()
        tool.picked.connect(lambda p: picked(p, crs))
        tool.undo.connect(undo)
        self.use_tool(tool, message or "Left click a TIN edge to pick its "
                      "string. Right click: undo. Esc: stop.")
        return tool

    def _restore(self, tool):
        canvas = self.iface.mapCanvas()
        if canvas.mapTool() is None:
            try:
                canvas.setMapTool(tool)
            except RuntimeError:    # that tool has since been deleted
                self.iface.actionPan().trigger()

    def _folder(self):
        if self.path:
            return os.path.dirname(self.path)
        return QgsProject.instance().homePath() or QSettings().value(
            SCOPE + "/folder", "")

    def ask_save(self, title, name, kind, confirm=True):
        args = [self, title, os.path.join(self._folder(), name), kind]
        if confirm:
            path, _ = QFileDialog.getSaveFileName(*args)
        else:
            path, _ = QFileDialog.getSaveFileName(
                *args, "", QFileDialog.Option.DontConfirmOverwrite)
        if path:
            ext = kind.split("*")[1].rstrip(")")
            if not path.lower().endswith(ext):
                path += ext
            QSettings().setValue(SCOPE + "/folder", os.path.dirname(path))
        return path

    def in_project(self, path):
        return any(core.same_source(v, path)
                   for v in QgsProject.instance().mapLayers().values())

    def _add(self, layer, style=None):
        """Add to the plugin's group, rasters below vector layers."""
        project = QgsProject.instance()
        tree = project.layerTreeRoot()
        group = tree.findGroup(TITLE) or tree.insertGroup(0, TITLE)
        project.addMapLayer(layer, False)
        group.insertLayer(0 if isinstance(layer, QgsVectorLayer) else -1,
                          layer)
        if style:
            style(layer)
            layer.triggerRepaint()

    def show_layer(self, name, what):
        """Add a design file layer to the map if it is not there yet."""
        table = "{} {}".format(name, what) if name else what
        uri = core.layer_uri(self.path, table)
        if not self.in_project(uri):
            self._add(QgsVectorLayer(uri, table, "ogr"), STYLES[what])

    def show_mesh(self, name, path, stem, crs, stats):
        """Show a surface's TIN as a mesh layer, replacing the old one."""
        project = QgsProject.instance()
        key = "{}|{}".format(self.path, name)
        for layer in list(project.mapLayers().values()):
            if layer.customProperty("qct_mesh") == key:
                project.removeMapLayer(layer.id())
        layer = QgsMeshLayer(path, "{} TIN".format(name), "mdal")
        if not layer.isValid():
            raise core.TinError("QGIS cannot open the mesh file " + path)
        layer.setCrs(crs)
        layer.setCustomProperty("qct_mesh", key)
        self._add(layer, lambda lyr: style_mesh(lyr, stats))
        for old in core.old_meshes(self.path, stem, path):
            try:
                os.remove(old)
            except OSError:     # still open somewhere; removed next time
                pass

    def add_raster(self, path):
        layer = QgsRasterLayer(
            path, os.path.splitext(os.path.basename(path))[0])
        self._add(layer)

    def show_depth(self, path, res, ranges):
        """Add a cut/fill depth map; returns its layer id."""
        layer = QgsRasterLayer(path, "Cut/fill {} to {}".format(
            res["base"], res["design"]))
        layer.setCustomProperty("qct_cutfill", True)
        self._add(layer, lambda lyr: depth_renderer(lyr, ranges))
        return layer.id()

    def style_depth(self, layer_id, ranges):
        layer = self.project_layer(layer_id)
        if layer is None:
            return
        depth_renderer(layer, ranges)
        layer.triggerRepaint()
        view = getattr(self.iface, "layerTreeView", None)
        if view is not None and view() is not None:
            view().refreshLayerSymbology(layer.id())

    # ------------------------------------------------ drawn outlines
    def saved_area(self):
        """The earthworks boundary kept in the project, or None."""
        project = QgsProject.instance()
        wkt = project.readEntry(SCOPE, "area_wkt", "")[0]
        crs = QgsCoordinateReferenceSystem(
            project.readEntry(SCOPE, "area_crs", "")[0])
        geom = QgsGeometry.fromWkt(wkt) if wkt else QgsGeometry()
        return (geom, crs) if crs.isValid() and not geom.isNull() else None

    def save_area(self, drawn):
        project = QgsProject.instance()
        if drawn is None:
            project.removeEntry(SCOPE, "area_wkt")
            project.removeEntry(SCOPE, "area_crs")
            return
        project.writeEntry(SCOPE, "area_wkt", drawn[0].asWkt(4))
        project.writeEntry(SCOPE, "area_crs",
                           core.crs_text(drawn[1]))

    def show_outlines(self):
        """Draw the kept boundaries: active surface and earthworks."""
        if not self.ready:
            return
        canvas = self.iface.mapCanvas()
        for band in self.bands:
            canvas.scene().removeItem(band)
        self.bands = []
        if self.isHidden():
            return
        if self.definition is not None:
            crs = core.surface_crs(self.definition)
            self.bands += [
                outline(canvas, QgsGeometry.fromWkt(s["wkt"]), crs,
                        s["kind"])
                for s in self.definition["sources"] if "wkt" in s]
        ew = self.earthworks_tab
        if ew.drawn is not None and ew.mode.currentData() == "draw":
            self.bands.append(outline(canvas, *ew.drawn, "area"))

    def _tab_maps(self):
        """Lines the Analysis and Feature Lines tabs keep on the map."""
        if self.ready:
            self.analysis_tab._show_map()
            self.features_tab._show()

    def showEvent(self, event):
        super().showEvent(event)
        self.show_outlines()
        self._tab_maps()

    def hideEvent(self, event):
        self.save_place()
        super().hideEvent(event)
        self.show_outlines()
        self._tab_maps()

    # ---------------------------------------------------------- help
    def _help_page(self, *_):
        self.help.setHtml(help_text.page(self.tabs.currentIndex(),
                                         plugin_version()))

    def toggle_help(self):
        show = self.side.isHidden()
        QSettings().setValue(SCOPE + "/help", "yes" if show else "no")
        self.side.setVisible(show)
        self.help_btn.setText("Hide help and log" if show
                              else "Show help and log")

    def save_log(self):
        out = self.ask_save("Save log", "surface_designer_log.txt",
                            "Text (*.txt)")
        if out:
            with open(out, "w", encoding="utf-8") as f:
                f.write(self.log_box.toPlainText() + "\n")
            self.log("Saved log to " + out)

    # ------------------------------------------------- window layout
    def resizeEvent(self, event):
        """Help and Log sit beside the tools when there is room, else
        below them."""
        super().resizeEvent(event)
        wide = self.width() >= WIDE
        want = (Qt.Orientation.Horizontal if wide
                else Qt.Orientation.Vertical)
        if self.split.orientation() != want:
            self.split.setOrientation(want)
            if wide:
                self.split.setSizes([360, max(self.width() - 360, 200)])
            else:
                self.split.setSizes([max(self.height() - 220, 300), 220])

    def toggle_float(self):
        self.setFloating(not self.isFloating())

    def _floated(self, floating):
        """A floating panel behaves like a normal window that can be
        maximised; docking it again restores the docked look."""
        self.float_btn.setText("Dock" if floating else "Float")
        if floating:
            self.setWindowFlags(
                Qt.WindowType.Window
                | Qt.WindowType.CustomizeWindowHint
                | Qt.WindowType.WindowTitleHint
                | Qt.WindowType.WindowMinMaxButtonsHint
                | Qt.WindowType.WindowCloseButtonHint)
            self.show()

    def restore_place(self):
        """Put the panel back where it was last time."""
        settings = QSettings()
        if settings.value(SCOPE + "/floating", "no") == "yes":
            self.setFloating(True)
            geometry = settings.value(SCOPE + "/geometry")
            if geometry:
                self.restoreGeometry(geometry)
            else:
                self.resize(1000, 760)
        else:
            width = int(settings.value(SCOPE + "/width", 700))
            self.iface.mainWindow().resizeDocks(
                [self], [width], Qt.Orientation.Horizontal)

    def save_place(self):
        settings = QSettings()
        settings.setValue(SCOPE + "/floating",
                          "yes" if self.isFloating() else "no")
        if self.isFloating():
            settings.setValue(SCOPE + "/geometry", self.saveGeometry())
        else:
            settings.setValue(SCOPE + "/width", self.width())

    def to_crs_box(self, box, source, target):
        if source == target:
            return box
        return QgsCoordinateTransform(
            source, target, QgsProject.instance()).transformBoundingBox(box)

    def boundary_layer(self, geom, crs):
        """The drawn earthworks boundary as a layer, for printing."""
        project = QgsProject.instance()
        for layer in list(project.mapLayers().values()):
            if layer.customProperty("qct_boundary"):
                project.removeMapLayer(layer.id())
        layer = QgsVectorLayer("Polygon", "Earthworks boundary", "memory")
        layer.setCrs(crs)
        feat = QgsFeature()
        feat.setGeometry(geom)
        layer.dataProvider().addFeatures([feat])
        layer.updateExtents()
        layer.setCustomProperty("qct_boundary", True)
        self._add(layer, _style_outline)
        return layer

    def view_box(self, crs):
        """The map view as a rectangle in crs."""
        canvas = self.iface.mapCanvas()
        box = canvas.extent()
        source = canvas.mapSettings().destinationCrs()
        if source != crs:
            box = QgsCoordinateTransform(
                source, crs, QgsProject.instance()).transformBoundingBox(box)
        return box


def depth_renderer(layer, ranges):
    """One colour per depth range; depths outside every range are clear."""
    item = QgsColorRampShader.ColorRampItem
    clear = QColor(0, 0, 0, 0)
    items, last = [], None
    for low, high, colour in sorted(ranges):
        if last is None or low > last + 1e-9:
            items.append(item(low - 1e-6, clear, ""))
        items.append(item(high, QColor(colour), "{} {:.2f} to {:.2f} m".format(
            "Cut" if high <= 0 else "Fill" if low >= 0 else "Cut/fill",
            abs(high) if high <= 0 else low, abs(low) if high <= 0 else high)))
        last = high
    ramp = QgsColorRampShader()
    ramp.setColorRampType(QgsColorRampShader.Type.Discrete)
    ramp.setColorRampItemList(items)
    ramp.setClip(True)
    shader = QgsRasterShader()
    shader.setRasterShaderFunction(ramp)
    rend = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader)
    if ranges:
        rend.setClassificationMin(min(r[0] for r in ranges))
        rend.setClassificationMax(max(r[1] for r in ranges))
    layer.setRenderer(rend)


def style_mesh(layer, stats):
    """Coloured by level, with triangle edges for smaller surfaces."""
    settings = layer.rendererSettings()
    frame = settings.nativeMeshSettings()
    frame.setEnabled(stats["triangles"] <= core.MESH_EDGES)
    frame.setColor(QColor(90, 90, 90))
    frame.setLineWidth(0.1)
    settings.setNativeMeshSettings(frame)
    group = -1
    for index in layer.datasetGroupsIndexes():
        meta = layer.datasetGroupMetadata(QgsMeshDatasetIndex(index, 0))
        if meta.isScalar() and group < 0:
            group = index
    if group >= 0:
        low, high = stats["z_min"], stats["z_max"]
        high = max(high, low + 0.01)
        # blue low, red high, from the same ramp on every QGIS version
        ramp = QgsStyle.defaultStyle().colorRamp("Spectral")
        if ramp is None:
            from qgis.core import QgsGradientColorRamp
            ramp = QgsGradientColorRamp(QColor("#d7191c"), QColor("#2b83ba"))
        ramp.invert()
        item = QgsColorRampShader.ColorRampItem
        shader = QgsColorRampShader(low, high)
        # QGIS 4 needs the source ramp when the range is set
        shader.setSourceColorRamp(ramp.clone())
        shader.setColorRampType(QgsColorRampShader.Type.Interpolated)
        shader.setColorRampItemList([
            item(low + (high - low) * k / 5, ramp.color(k / 5),
                 "{:.2f}".format(low + (high - low) * k / 5))
            for k in range(6)])
        scalar = settings.scalarSettings(group)
        scalar.setColorRampShader(shader)
        scalar.setClassificationMinimumMaximum(low, high)
        scalar.setOpacity(0.8)
        settings.setScalarSettings(group, scalar)
        settings.setActiveScalarDatasetGroup(group)
    layer.setRendererSettings(settings)


def _style_contours(layer):
    layer.setRenderer(QgsCategorizedSymbolRenderer("type", [
        QgsRendererCategory(v, QgsLineSymbol.createSimple(
            {"color": "121,85,72", "width": w}), v)
        for v, w in (("Major", "0.4"), ("Minor", "0.15"))]))


def _style_conflicts(layer):
    layer.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple({
        "name": "cross2", "color": "red", "outline_color": "red",
        "size": "3"})))


def _style_triangles(layer):
    layer.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple({
        "style": "no", "outline_color": "120,144,156",
        "outline_width": "0.1"})))


def _style_points(layer):
    layer.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple({
        "name": "circle", "color": "33,33,33", "outline_style": "no",
        "size": "0.8"})))


def _style_outline(layer):
    layer.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple({
        "style": "no", "outline_color": "21,101,192",
        "outline_width": "0.6"})))


def _style_feature_lines(layer):
    layer.setRenderer(QgsSingleSymbolRenderer(QgsLineSymbol.createSimple({
        "color": "191,54,12", "width": "0.8"})))


STYLES = {"feature lines": _style_feature_lines,
          "contours": _style_contours, "conflicts": _style_conflicts,
          "triangles": _style_triangles, "points": _style_points,
          "outline": _style_outline}
