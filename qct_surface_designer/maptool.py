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


class LineTool(QgsMapTool):
    """Draws a polyline: left click adds a point, right click or Enter
    finishes, Backspace undoes, Esc cancels. Follows snapping."""

    drawn = pyqtSignal(object)      # [(x, y), ...] in map coordinates
    stopped = pyqtSignal()

    def __init__(self, canvas, colour="#6A1B9A"):
        super().__init__(canvas)
        self.points = []
        self.line = QgsRubberBand(canvas, TYPES.LineGeometry)
        self.line.setStrokeColor(QColor(colour))
        self.line.setWidth(3)
        self.dots = QgsRubberBand(canvas, TYPES.PointGeometry)
        self.dots.setColor(QColor(colour))
        self.dots.setIconSize(9)

    def activate(self):
        super().activate()
        self.canvas().setCursor(Qt.CursorShape.CrossCursor)

    def _show(self, extra=None):
        self.line.reset(TYPES.LineGeometry)
        self.dots.reset(TYPES.PointGeometry)
        for p in self.points + ([extra] if extra else []):
            self.line.addPoint(p)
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
            self._finish()

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._finish()
        elif key == Qt.Key.Key_Escape:
            self.canvas().unsetMapTool(self)
        elif key == Qt.Key.Key_Backspace and self.points:
            self.points.pop()
            self._show()
            event.ignore()

    def _finish(self):
        pts = [(p.x(), p.y()) for p in self.points]
        if len(pts) < 2:
            return
        self.canvas().unsetMapTool(self)
        self.drawn.emit(pts)

    def deactivate(self):
        self.points = []
        self._show()
        super().deactivate()
        self.stopped.emit()

    def remove(self):
        self.canvas().unsetMapTool(self)
        for band in (self.line, self.dots):
            self.canvas().scene().removeItem(band)


class PickTool(QgsMapTool):
    """Left click picks; right click or Backspace undoes; Esc stops."""

    picked = pyqtSignal(object)     # QgsPointXY in map coordinates
    undo = pyqtSignal()
    stopped = pyqtSignal()

    def activate(self):
        super().activate()
        self.canvas().setCursor(Qt.CursorShape.PointingHandCursor)

    def canvasReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.picked.emit(self.toMapCoordinates(event.pos()))
        elif event.button() == Qt.MouseButton.RightButton:
            self.undo.emit()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Backspace:
            self.undo.emit()
            event.ignore()
        elif event.key() == Qt.Key.Key_Escape:
            self.canvas().unsetMapTool(self)

    def deactivate(self):
        super().deactivate()
        self.stopped.emit()

    def remove(self):
        self.canvas().unsetMapTool(self)


def line_band(canvas, xy, crs, colour, width=2, dash=False):
    """Show a polyline (in crs) on the map; returns the rubber band."""
    from qgis.core import QgsGeometry
    band = QgsRubberBand(canvas, TYPES.LineGeometry)
    band.setStrokeColor(QColor(colour))
    band.setWidth(width)
    if dash:
        band.setLineStyle(Qt.PenStyle.DashLine)
    band.setToGeometry(QgsGeometry.fromPolylineXY(
        [QgsPointXY(float(x), float(y)) for x, y in xy]), crs)
    return band
