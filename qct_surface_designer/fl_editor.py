"""Feature line editor: levels and grades of one line, like an
elevation editor. Its own resizable window."""
import numpy as np
from qgis.core import QgsCoordinateTransform, QgsPointXY, QgsProject
from qgis.gui import QgsVertexMarker
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout,
                                 QHeaderView, QLabel, QSplitter,
                                 QTableWidget, QTableWidgetItem, QVBoxLayout)

from . import fledit
from .tabs.widgets import button, number
from .viewer import Plot

COLS = ("Vertex", "Chainage", "Level", "Grade ahead %", "Length ahead")
LEVEL, GRADE = 2, 3


class FeatureLineEditor(QDialog):
    """Edits the levels of one feature line; Save writes it back."""

    saved = pyqtSignal()

    def __init__(self, dock, tab):
        super().__init__(dock.iface.mainWindow())
        self.dock, self.tab = dock, tab
        self.fid = None
        self.crs = None
        self.pts = []
        self.history = []
        self.markers = []
        self.setWindowTitle("Feature line editor - QCT Surface Designer")
        self.setWindowFlags(Qt.WindowType.Window
                            | Qt.WindowType.WindowMinMaxButtonsHint
                            | Qt.WindowType.WindowCloseButtonHint)
        self.resize(900, 640)
        root = QVBoxLayout(self)
        self.title = QLabel()
        root.addWidget(self.title)
        split = QSplitter(Qt.Orientation.Vertical)
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch)
        self.table.setToolTip("Double click a level or a grade to change "
                              "it. Select rows for the tools below; with "
                              "none selected they work on every vertex.")
        self.table.itemChanged.connect(self._edited)
        self.table.itemSelectionChanged.connect(self._mark)
        split.addWidget(self.table)
        self.plot = Plot()
        split.addWidget(self.plot)
        split.setSizes([320, 260])
        root.addWidget(split, 1)

        row = QHBoxLayout()
        self.dz = number(0.1, -1000, 1000, 3)
        row.addWidget(self.dz)
        row.addWidget(button("Raise / lower", self.raise_lower,
                             tip="Add this to the levels (negative "
                                 "lowers)"))
        self.level = number(0, -10000, 100000, 3)
        row.addWidget(self.level)
        row.addWidget(button("Set level", self.set_level))
        row.addWidget(button("Grade between", self.grade_between,
                             tip="Straight grade from the first to the "
                                 "last selected vertex"))
        row.addWidget(button("From surface", self.from_surface,
                             tip="Levels from the surface chosen in the "
                                 "Feature Lines tab"))
        row.addStretch()
        root.addLayout(row)
        row = QHBoxLayout()
        self.spacing = number(5, 0.1, 10000)
        row.addWidget(self.spacing)
        row.addWidget(button("Insert points", self.densify,
                             tip="A vertex every so many metres, on the "
                                 "grade between existing vertices"))
        self.tolerance = number(0.005, 0, 10, 3)
        row.addWidget(self.tolerance)
        row.addWidget(button("Weed points", self.weed,
                             tip="Remove vertices on a straight line and "
                                 "on grade within this height"))
        row.addWidget(button("Reverse", self.reverse))
        row.addWidget(button("Undo", self.undo))
        row.addStretch()
        row.addWidget(button("Save to layer", self.save, True))
        row.addWidget(button("Close", self.close))
        root.addLayout(row)

    # ------------------------------------------------------------ data
    def open_line(self, fid, pts, crs, name):
        self.fid, self.crs = fid, crs
        self.pts = [tuple(p) for p in pts]
        self.history = []
        self.name = name or "Feature line"
        self._show()
        self.show()
        self.raise_()
        self.activateWindow()

    def _rows(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return rows or list(range(len(self.pts)))

    def _change(self, pts):
        self.history.append(self.pts)
        self.pts = pts
        self._show()

    def _show(self):
        self.title.setText("<b>{}</b> (feature {}), {} vertices{}".format(
            self.name, self.fid, len(self.pts),
            ", not saved" if self.history else ""))
        ch = fledit.chainages(self.pts)
        gr = fledit.grades(self.pts)
        keep = self._rows() if self.table.selectedIndexes() else []
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.pts))
        for i, (x, y, z) in enumerate(self.pts):
            ahead = ch[i + 1] - ch[i] if i + 1 < len(ch) else None
            cells = [str(i + 1), "{:.3f}".format(ch[i]), "{:.3f}".format(z),
                     "" if gr[i] is None else "{:.2f}".format(gr[i]),
                     "" if ahead is None else "{:.3f}".format(ahead)]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                      | Qt.AlignmentFlag.AlignVCenter)
                if c not in (LEVEL, GRADE) or (c == GRADE and ahead is None):
                    item.setFlags(Qt.ItemFlag.ItemIsEnabled
                                  | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(i, c, item)
        self.table.blockSignals(False)
        for r in keep:
            if r < len(self.pts):
                self.table.selectRow(r)
        self.plot.set_data([{
            "name": "Feature line", "colour": "#BF360C",
            "parts": [(np.array(ch), np.array([p[2] for p in self.pts]))]}],
            "Profile", "Distance along the line (m)")
        self._mark()

    def _edited(self, item):
        try:
            value = float(item.text().replace(",", "."))
        except ValueError:
            self._show()
            return
        if item.column() == LEVEL:
            self._change(fledit.set_level(self.pts, {item.row()}, value))
        elif item.column() == GRADE:
            self._change(fledit.set_grade_ahead(self.pts, item.row(), value))

    # ----------------------------------------------------------- tools
    def raise_lower(self):
        self._change(fledit.raise_lower(self.pts, set(self._rows()),
                                        self.dz.value()))

    def set_level(self):
        self._change(fledit.set_level(self.pts, set(self._rows()),
                                      self.level.value()))

    def grade_between(self):
        rows = self._rows()
        if len(rows) < 3:
            self.dock.warn("Select at least three vertices: the first and "
                           "last keep their levels.")
            return
        self._change(fledit.grade_between(self.pts, rows[0], rows[-1]))

    def from_surface(self):
        def job(progress):
            index, _ = self.tab._topology(progress, False)
            pts, missed = fledit.from_surface(self.pts, set(self._rows()),
                                              index)
            self._change(pts)
            if missed:
                self.dock.log("{} vertices are off the surface and kept "
                              "their levels.".format(missed))
        self.dock.run("From surface", job)

    def densify(self):
        self._change(fledit.densify(self.pts, self.spacing.value()))

    def weed(self):
        before = len(self.pts)
        self._change(fledit.weed(self.pts, self.tolerance.value()))
        self.dock.log("Weed: {} of {} vertices removed.".format(
            before - len(self.pts), before))

    def reverse(self):
        self._change(list(reversed(self.pts)))

    def undo(self):
        if self.history:
            self.pts = self.history.pop()
            self._show()

    def save(self):
        def job(_):
            self.tab.save_line(self.fid, self.pts)
            self.history = []
            self.saved.emit()
        self.dock.run("Save feature line", job)

    # ------------------------------------------------------------- map
    def _clear_marks(self):
        canvas = self.dock.iface.mapCanvas()
        for m in self.markers:
            canvas.scene().removeItem(m)
        self.markers = []

    def _mark(self):
        """Selected vertices (or all) as markers on the map."""
        self._clear_marks()
        if not self.pts or self.crs is None:
            return
        canvas = self.dock.iface.mapCanvas()
        move = QgsCoordinateTransform(self.crs, self.dock.canvas_crs(),
                                      QgsProject.instance())
        chosen = {i.row() for i in self.table.selectedIndexes()}
        for i, (x, y, _) in enumerate(self.pts):
            m = QgsVertexMarker(canvas)
            m.setCenter(move.transform(QgsPointXY(x, y)))
            on = i in chosen
            m.setColor(QColor("#D32F2F" if on else "#BF360C"))
            m.setIconSize(12 if on else 7)
            m.setPenWidth(3 if on else 1)
            m.setIconType(QgsVertexMarker.IconType.ICON_BOX)
            self.markers.append(m)

    def closeEvent(self, event):
        if self.history:
            from qgis.PyQt.QtWidgets import QMessageBox
            yes = QMessageBox.StandardButton.Yes
            if QMessageBox.question(
                    self, "Feature line editor",
                    "Close without saving the changes?",
                    yes | QMessageBox.StandardButton.No) != yes:
                event.ignore()
                return
        self.history = []
        self._clear_marks()
        super().closeEvent(event)
