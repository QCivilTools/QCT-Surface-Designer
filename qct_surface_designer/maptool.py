"""Polygon drawing tool and the outlines kept on the map."""
from qgis.core import QgsGeometry, QgsPointXY, QgsWkbTypes
from qgis.gui import QgsMapTool, QgsRubberBand
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor

TYPES = QgsWkbTypes.GeometryType
COLOURS = {"outer": "#1565C0", "hide": "#D32F2F", "area": "#EF6C00"}


def outline(canvas, geom, crs, kind):
    """Show a drawn polygon on the map; returns the rubber band."""
    band = QgsRubberBand(canvas, TYPES.PolygonGeometry)
    colour = QColor(COLOURS[kind])
    band.setStrokeColor(colour)
    colour.setAlpha(30)
    band.setFillColor(colour)
    band.setWidth(3)
    band.setToGeometry(geom, crs)
    return band


class PolygonTool(QgsMapTool):
    """Left click adds a corner, right click finishes, Esc cancels.

    Follows the project's snapping settings.
    """

    drawn = pyqtSignal(object)      # QgsGeometry in map coordinates
    failed = pyqtSignal(str)
    stopped = pyqtSignal()

    def __init__(self, canvas, kind):
        super().__init__(canvas)
        self.points = []
        colour = QColor(COLOURS[kind])
        self.fill = QgsRubberBand(canvas, TYPES.PolygonGeometry)
        self.line = QgsRubberBand(canvas, TYPES.LineGeometry)
        self.dots = QgsRubberBand(canvas, TYPES.PointGeometry)
        self.line.setStrokeColor(colour)
        self.line.setWidth(3)
        self.dots.setColor(colour)
        self.dots.setIconSize(9)
        pale = QColor(colour)
        pale.setAlpha(50)
        self.fill.setFillColor(pale)
        self.fill.setStrokeColor(pale)

    def activate(self):
        super().activate()
        self.canvas().setCursor(Qt.CursorShape.CrossCursor)

    def _show(self, extra=None):
        """Draw the corners so far, plus the line to the cursor."""
        path = self.points + ([extra] if extra else [])
        self.fill.reset(TYPES.PolygonGeometry)
        self.line.reset(TYPES.LineGeometry)
        self.dots.reset(TYPES.PointGeometry)
        for p in path:
            self.line.addPoint(p)
            if len(path) > 2:
                self.fill.addPoint(p)
        for p in self.points:
            self.dots.addPoint(p)

    def canvasMoveEvent(self, event):
        if self.points:
            self._show(QgsPointXY(event.snapPoint()))

    def canvasReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.points.append(QgsPointXY(event.snapPoint()))
            self._show()
        elif event.button() == Qt.MouseButton.RightButton:
            points = self.points
            if len(points) < 3:
                self.failed.emit("Draw at least 3 corners, then right "
                                 "click.")
                return
            geom = QgsGeometry.fromPolygonXY([points + points[:1]])
            if not geom.isGeosValid():
                self.failed.emit("The outline crosses itself. Press "
                                 "Backspace to undo corners, or Esc to "
                                 "start again.")
                return
            self.canvas().unsetMapTool(self)
            self.drawn.emit(geom)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.canvas().unsetMapTool(self)
        elif event.key() == Qt.Key.Key_Backspace and self.points:
            self.points.pop()
            self._show()
            event.ignore()      # stops QGIS deleting a selected feature

    def deactivate(self):
        self.points = []
        self._show()
        super().deactivate()
        self.stopped.emit()

    def remove(self):
        self.canvas().unsetMapTool(self)
        for band in (self.fill, self.line, self.dots):
            self.canvas().scene().removeItem(band)
