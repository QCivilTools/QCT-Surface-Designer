"""Depth range table for the Earthworks tab (like Civil 3D analysis)."""
import json

from qgis.core import QgsProject, QgsStyle
from qgis.gui import QgsColorRampButton
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QBrush, QColor
from qgis.PyQt.QtWidgets import (QAbstractItemView, QColorDialog, QFormLayout,
                                 QHBoxLayout, QHeaderView, QLabel, QSpinBox,
                                 QTableWidget, QTableWidgetItem, QVBoxLayout,
                                 QWidget)

from .. import geometry_tin as engine
from .widgets import button, combo, fill, number

SCOPE = "QCTSurfaceDesigner"
COLS = ("From m", "To m", "", "Area m²", "Vol m³")
LOW, HIGH, COLOUR, AREA, VOLUME = range(5)


def kind(low, high):
    if high <= 0:
        return "Cut"
    return "Fill" if low >= 0 else "Both"


def default_ramp():
    ramp = QgsStyle.defaultStyle().colorRamp("RdBu")
    if ramp is None:            # style without ColorBrewer ramps
        from qgis.core import QgsGradientColorRamp
        ramp = QgsGradientColorRamp(QColor("#b2182b"), QColor("#2166ac"))
    return ramp


def ramp_colours(ramp, ranges, use="whole"):
    """Colours for the ranges from the ramp.

    whole: every range in depth order spreads over the whole ramp, deepest
           cut at the start, highest fill at the end.
    split: cut ranges spread over the first half (deepest cut at the
           start), fill ranges over the second half (highest fill at the
           end), each spread over its whole half.
    """
    order = sorted(range(len(ranges)), key=lambda i: ranges[i][0])
    out = [None] * len(ranges)
    if use != "split":
        n = len(order) - 1
        for k, i in enumerate(order):
            out[i] = ramp.color(k / n if n else 1.0).name()
        return out
    cut = [i for i in order if ranges[i][1] <= 0]
    full = [i for i in order if ranges[i][0] >= 0]
    both = [i for i in order if i not in cut and i not in full]
    for group_, t0, t1 in ((cut, 0.0, 0.45), (full, 0.55, 1.0)):
        n = len(group_) - 1
        for k, i in enumerate(group_):
            if n:
                t = t0 + (t1 - t0) * k / n
            else:               # a single range: the end of its half
                t = t1 if t0 > 0 else t0
            out[i] = ramp.color(t).name()
    for i in both:
        out[i] = ramp.color(0.5).name()
    return out


class RangeTable(QWidget):
    """Ranges of cut/fill depth with colour, area and volume."""

    changed = pyqtSignal()          # ranges or colours edited

    def __init__(self):
        super().__init__()
        self.ranges = []            # [[from, to, "#rrggbb"], ...]
        self.grid = None            # (depth, weight, cell)
        self.stats = []
        self.outside = 0.0
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        self.method = combo()
        fill(self.method, [("Equal interval", "interval"),
                           ("Number of ranges", "count")])
        self.method.currentIndexChanged.connect(lambda _: self._options())
        form.addRow("Ranges by", self.method)
        self.interval = number(0.5, 0.01, 100)
        self.count = QSpinBox()
        self.count.setRange(1, 20)
        self.count.setValue(4)
        self.count.setSuffix(" in cut and fill")
        self.value_label = QLabel("Interval")
        row = QHBoxLayout()
        row.addWidget(self.interval)
        row.addWidget(self.count)
        form.addRow(self.value_label, row)
        self.ramp = QgsColorRampButton()
        self.ramp.setColorRamp(default_ramp())
        self.ramp.setToolTip("Colour ramp for the ranges")
        self.ramp.colorRampChanged.connect(self.recolour)
        self.use = combo()
        fill(self.use, [("Whole ramp, deepest cut to highest fill", "whole"),
                        ("Cut in first half, fill in second half", "split")])
        self.use.setToolTip("Whole ramp uses every colour of the ramp. "
                            "Split keeps cut and fill apart, e.g. red cut "
                            "and blue fill with a red-blue ramp.")
        use = QgsProject.instance().readEntry(SCOPE, "ramp_use", "whole")[0]
        self.use.setCurrentIndex(max(self.use.findData(use), 0))
        self.use.currentIndexChanged.connect(lambda _: self.recolour())
        row = QHBoxLayout()
        row.addWidget(self.ramp, 1)
        row.addWidget(self.use, 1)
        form.addRow("Colours", row)
        root.addLayout(form)
        row = QHBoxLayout()
        row.addWidget(button("Create ranges", self.create,
                             tip="Replace the table with new ranges"))
        row.addWidget(button("Add", self.add_row))
        row.addWidget(button("Remove", self.remove_row))
        root.addLayout(row)
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(COLOUR, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(COLOUR, 26)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setMinimumHeight(170)
        self.table.setToolTip("Double click From or To to edit. Click a "
                              "colour to change it.")
        self.table.itemChanged.connect(self._edited)
        self.table.cellClicked.connect(self._clicked)
        root.addWidget(self.table)
        self.total = QLabel()
        self.total.setWordWrap(True)
        root.addWidget(self.total)
        self._options()
        self.load()

    def _options(self):
        by_count = self.method.currentData() == "count"
        self.interval.setVisible(not by_count)
        self.count.setVisible(by_count)
        self.value_label.setText("Ranges" if by_count else "Interval")

    # ------------------------------------------------------- ranges
    def create(self):
        """New ranges over the depths of the last result (or ±1 m)."""
        low, high = -1.0, 1.0
        if self.grid is not None:
            d = self.grid[0]
            d = d[(self.grid[1] > 0) & (d == d)]
            if d.size:
                low, high = float(d.min()), float(d.max())
        by_count = self.method.currentData() == "count"
        value = self.count.value() if by_count else self.interval.value()
        ranges = engine.make_ranges(low, high, self.method.currentData(),
                                    value)
        colours = ramp_colours(self.ramp.colorRamp(), ranges,
                               self.use.currentData())
        self.ranges = [[a, b, c] for (a, b), c in zip(ranges, colours)]
        self.update_table()
        self.changed.emit()

    def recolour(self):
        QgsProject.instance().writeEntry(SCOPE, "ramp_use",
                                         self.use.currentData())
        cols = ramp_colours(self.ramp.colorRamp(),
                            [tuple(r[:2]) for r in self.ranges],
                            self.use.currentData())
        for r, c in zip(self.ranges, cols):
            r[2] = c
        self.update_table()
        self.changed.emit()

    def add_row(self):
        if self.ranges:
            low, high, colour = self.ranges[-1]
            step = high - low
            self.ranges.append([high, round(high + step, 6), colour])
        else:
            self.ranges.append([0.0, 0.5, "#2166ac"])
        self.update_table()
        self.changed.emit()

    def remove_row(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()},
                      reverse=True)
        for r in rows:
            del self.ranges[r]
        if rows:
            self.update_table()
            self.changed.emit()

    def _edited(self, item):
        col = item.column()
        if col not in (LOW, HIGH):
            return
        row = item.row()
        try:
            value = float(item.text().replace(",", "."))
        except ValueError:
            self.update_table()
            return
        self.ranges[row][col - LOW] = round(value, 6)
        low, high = self.ranges[row][:2]
        if low > high:
            self.ranges[row][:2] = [high, low]
        self.ranges.sort(key=lambda r: (r[0], r[1]))
        self.update_table()
        self.changed.emit()

    def _clicked(self, row, col):
        if col != COLOUR:
            return
        colour = QColorDialog.getColor(QColor(self.ranges[row][2]), self,
                                       "Range colour")
        if colour.isValid():
            self.ranges[row][2] = colour.name()
            self.update_table()
            self.changed.emit()

    # ------------------------------------------------------ results
    def set_grid(self, grid):
        """New depths from Calculate; ranges are made if there are none."""
        self.grid = grid
        if self.ranges:
            self.update_table()
        else:
            self.create()

    def rows(self):
        """[(type, from, to, area, volume)] for the CSV."""
        return [(kind(a, b), a, b) + tuple(s)
                for (a, b, _), s in zip(self.ranges, self.stats)]

    def update_table(self):
        self.stats, self.outside = [], 0.0
        if self.grid is not None:
            self.stats, self.outside = engine.range_stats(
                *self.grid[:2], self.grid[2],
                [tuple(r[:2]) for r in self.ranges])
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.ranges))
        fixed = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        for i, (low, high, colour) in enumerate(self.ranges):
            stat = self.stats[i] if self.stats else None
            cells = ["{:.3f}".format(low),
                     "{:.3f}".format(high), "",
                     "{:,.1f}".format(stat[0]) if stat else "",
                     "{:,.1f}".format(stat[1]) if stat else ""]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c not in (LOW, HIGH):
                    item.setFlags(fixed)
                if c != COLOUR:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight
                        | Qt.AlignmentFlag.AlignVCenter)
                if c == COLOUR:
                    item.setBackground(QBrush(QColor(colour)))
                item.setToolTip("{} {:.3f} to {:.3f} m".format(
                    kind(low, high), low, high))
                self.table.setItem(i, c, item)
        self.table.blockSignals(False)
        self._totals()
        self.save()

    def _totals(self):
        if not self.stats:
            self.total.setText("Calculate earthworks to fill in area and "
                               "volume.")
            return
        cut = sum(s[1] for r, s in zip(self.ranges, self.stats)
                  if r[1] <= 0)
        full = sum(s[1] for r, s in zip(self.ranges, self.stats)
                   if r[0] >= 0)
        text = "In the ranges: cut {:,.1f} m³, fill {:,.1f} m³.".format(
            cut, full)
        if self.outside > 0.005:
            text += (" <span style='color:#b45309'>{:,.1f} m² is outside "
                     "every range.</span>".format(self.outside))
        self.total.setText(text)

    # ------------------------------------------------- kept in project
    def save(self):
        QgsProject.instance().writeEntry(SCOPE, "depth_ranges",
                                         json.dumps(self.ranges))

    def load(self):
        text = QgsProject.instance().readEntry(SCOPE, "depth_ranges", "")[0]
        try:
            ranges = json.loads(text) if text else []
            self.ranges = [[float(a), float(b), str(c)] for a, b, c in ranges]
        except (ValueError, TypeError):
            self.ranges = []
        self.grid = None
        self.update_table()
