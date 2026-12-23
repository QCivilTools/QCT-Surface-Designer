"""Section viewer: its own resizable window with plots and a table."""
import math

import numpy as np
from qgis.PyQt.QtCore import QPointF, QRectF, Qt, pyqtSignal
from qgis.PyQt.QtGui import (QColor, QFont, QFontMetricsF, QImage, QPainter,
                             QPainterPath, QPen)
from qgis.PyQt.QtWidgets import (QCheckBox, QDialog, QDoubleSpinBox,
                                 QHBoxLayout, QHeaderView, QLabel,
                                 QListWidget, QSplitter, QTableWidget,
                                 QTableWidgetItem, QTabWidget, QVBoxLayout,
                                 QWidget)

from . import profile
from .tabs.widgets import button

MARGIN = (64, 18, 18, 42)       # left, top, right, bottom in pixels


def nice_step(span, target=8):
    raw = span / max(target, 1)
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


class Plot(QWidget):
    """A section plot: levels against chainage or offset."""

    hovered = pyqtSignal(object)        # x value or None

    def __init__(self):
        super().__init__()
        self.series, self.title, self.xlabel = [], "", ""
        self.equal = False
        self.centre = False
        self.chainage = False
        self.view = [0.0, 1.0, 0.0, 1.0]    # drawn before any data too
        self.fixed = None   # (h scale, v scale, units per mm) for printing
        self.hover = None
        self.drag = None
        self.setMouseTracking(True)
        self.setMinimumSize(320, 220)

    def set_data(self, series, title, xlabel, centre=False, chainage=False):
        self.series, self.title, self.xlabel = series, title, xlabel
        self.centre, self.chainage = centre, chainage
        self.fit()

    def extent(self):
        d = [p for s in self.series for p, _ in s["parts"]]
        z = [q for s in self.series for _, q in s["parts"]]
        if not d:
            return 0.0, 1.0, 0.0, 1.0
        d, z = np.concatenate(d), np.concatenate(z)
        x0, x1 = float(d.min()), float(d.max())
        y0, y1 = float(z.min()), float(z.max())
        pad = max((y1 - y0) * 0.1, 0.5)
        return x0, max(x1, x0 + 1e-3), y0 - pad, y1 + pad

    def fit(self):
        self.view = list(self.extent())
        self.update()

    def set_equal(self, on):
        self.equal = on
        self.fit()

    # --------------------------------------------------------- drawing
    def _frame(self, rect, scale=1.0):
        m = [v * scale for v in MARGIN]
        return QRectF(rect.left() + m[0], rect.top() + m[1],
                      rect.width() - m[0] - m[2],
                      rect.height() - m[1] - m[3])

    def _view(self, frame):
        x0, x1, y0, y1 = self.view
        if self.fixed:          # print scales: metres per page millimetre
            h, v, upm = self.fixed
            e = self.extent()
            span = frame.width() / upm * h / 1000.0
            x0 = (e[0] + e[1] - span) / 2 if self.centre else e[0]
            x1 = x0 + span
            mid = (e[2] + e[3]) / 2
            half = frame.height() / upm * v / 1000.0 / 2
            return x0, x1, mid - half, mid + half
        if self.equal:          # 1:1 scale, centred on the levels
            per = (x1 - x0) / max(frame.width(), 1)
            mid = (y0 + y1) / 2
            half = per * frame.height() / 2
            y0, y1 = mid - half, mid + half
        return x0, x1, y0, y1

    def paint(self, painter, rect, scale=1.0):
        if not self.series:
            painter.fillRect(rect, QColor("white"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter,
                             "No section yet")
            return
        frame = self._frame(rect, scale)
        x0, x1, y0, y1 = self._view(frame)
        sx = frame.width() / (x1 - x0)
        sy = frame.height() / max(y1 - y0, 1e-9)

        def at(x, y):
            return QPointF(frame.left() + (x - x0) * sx,
                           frame.bottom() - (y - y0) * sy)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(rect, QColor("white"))
        font = QFont(painter.font())
        font.setPixelSize(max(1, int(round(11 * scale))))
        painter.setFont(font)
        fm = QFontMetricsF(font)
        lh = fm.height() + 2 * scale        # one text line
        grid = QPen(QColor(225, 225, 225))
        grid.setCosmetic(True)
        dark = QPen(QColor(90, 90, 90))
        dark.setCosmetic(True)
        step = nice_step(x1 - x0)
        v = math.ceil(x0 / step) * step
        while v <= x1:
            p = at(v, y0)
            painter.setPen(grid)
            painter.drawLine(QPointF(p.x(), frame.top()), p)
            painter.setPen(dark)
            text = (profile.chainage_text(v) if self.chainage
                    else "{:g}".format(round(v, 6)))
            painter.drawText(QRectF(p.x() - 60 * scale, frame.bottom()
                                    + 3 * scale, 120 * scale, lh),
                             Qt.AlignmentFlag.AlignHCenter, text)
            v += step
        step = nice_step(y1 - y0, 6)
        v = math.ceil(y0 / step) * step
        while v <= y1:
            p = at(x0, v)
            painter.setPen(grid)
            painter.drawLine(p, QPointF(frame.right(), p.y()))
            painter.setPen(dark)
            painter.drawText(QRectF(rect.left(), p.y() - lh / 2,
                                    frame.left() - rect.left() - 6 * scale,
                                    lh), Qt.AlignmentFlag.AlignRight
                             | Qt.AlignmentFlag.AlignVCenter,
                             "{:g}".format(round(v, 6)))
            v += step
        painter.setPen(dark)
        painter.drawRect(frame)
        painter.drawText(QRectF(frame.left(), frame.bottom() + 3 * scale
                                + lh, frame.width(), lh),
                         Qt.AlignmentFlag.AlignHCenter, self.xlabel)
        if self.centre and x0 < 0 < x1:
            cl = QPen(QColor(120, 120, 120), 1, Qt.PenStyle.DashLine)
            cl.setCosmetic(True)
            painter.setPen(cl)
            painter.drawLine(at(0, y0), at(0, y1))
        painter.setClipRect(frame)
        for s in self.series:
            pen = QPen(QColor(s["colour"]), 2 * scale)
            painter.setPen(pen)
            for d, z in s["parts"]:
                path = QPainterPath(at(d[0], z[0]))
                for a, b in zip(d[1:].tolist(), z[1:].tolist()):
                    path.lineTo(at(a, b))
                painter.drawPath(path)
        painter.setClipping(False)
        # legend (sized to the longest name) and title
        names = [s["name"] for s in self.series]
        text_w = min(max(fm.horizontalAdvance(n) for n in names),
                     frame.width() * 0.45)
        sw = 22 * scale                     # line sample
        box = QRectF(frame.right() - text_w - sw - 14 * scale,
                     frame.top() + 4 * scale, text_w + sw + 10 * scale,
                     lh * len(names) + 4 * scale)
        painter.setPen(QPen(QColor(200, 200, 200), 0))
        painter.setBrush(QColor(255, 255, 255, 235))
        painter.drawRect(box)
        y = box.top() + 2 * scale
        for s in self.series:
            painter.setPen(QPen(QColor(s["colour"]), 3 * scale))
            painter.drawLine(QPointF(box.left() + 4 * scale, y + lh / 2),
                             QPointF(box.left() + sw, y + lh / 2))
            painter.setPen(dark)
            painter.drawText(QRectF(box.left() + sw + 4 * scale, y, text_w,
                                    lh), Qt.AlignmentFlag.AlignLeft
                             | Qt.AlignmentFlag.AlignVCenter,
                             fm.elidedText(s["name"],
                                           Qt.TextElideMode.ElideRight,
                                           text_w))
            y += lh
        if self.title:
            bold = QFont(font)
            bold.setBold(True)
            painter.setFont(bold)
            painter.drawText(QRectF(frame.left() + 6 * scale,
                                    frame.top() + 3 * scale,
                                    box.left() - frame.left() - 10 * scale,
                                    lh), Qt.AlignmentFlag.AlignLeft
                             | Qt.AlignmentFlag.AlignVCenter, self.title)
            painter.setFont(font)
        if self.hover is not None and x0 <= self.hover <= x1:
            painter.setPen(dark)
            top = at(self.hover, y1)
            painter.drawLine(top, at(self.hover, y0))
            label = [profile.chainage_text(self.hover) if self.chainage
                     else "Offset {:.2f}".format(self.hover)]
            for s in self.series:
                z = profile.level_at(s["parts"], self.hover)
                label.append("{}: {}".format(
                    s["name"], "-" if z is None else "{:.3f}".format(z)))
                if z is not None:
                    painter.setBrush(QColor(s["colour"]))
                    painter.drawEllipse(at(self.hover, z), 3, 3)
            box = QRectF(top.x() + 8, frame.top() + 22, 170,
                         15 * len(label) + 6)
            if box.right() > frame.right():
                box.moveRight(top.x() - 8)
            painter.setBrush(QColor(255, 255, 255, 230))
            painter.drawRect(box)
            for i, t in enumerate(label):
                painter.drawText(QRectF(box.left() + 5, box.top() + 3
                                        + 15 * i, 165, 15),
                                 Qt.AlignmentFlag.AlignLeft, t)
        painter.restore()

    def paintEvent(self, _event):
        painter = QPainter(self)
        self.paint(painter, QRectF(self.rect()))
        painter.end()

    # ------------------------------------------------------------ mouse
    def _x_at(self, pos):
        frame = self._frame(QRectF(self.rect()))
        x0, x1 = self.view[:2]
        return x0 + (pos.x() - frame.left()) / frame.width() * (x1 - x0)

    def mouseMoveEvent(self, event):
        if not self.series:
            return
        pos = event.pos()
        if self.drag is not None:
            frame = self._frame(QRectF(self.rect()))
            x0, x1, y0, y1 = self._view(frame)
            dx = (pos.x() - self.drag.x()) / frame.width() * (x1 - x0)
            dy = (pos.y() - self.drag.y()) / frame.height() * (y1 - y0)
            v = self.view
            self.view = [v[0] - dx, v[1] - dx, v[2] + dy, v[3] + dy]
            self.drag = pos
        x = self._x_at(pos)
        self.hover = x if self.view[0] <= x <= self.view[1] else None
        self.hovered.emit(self.hover)
        self.update()

    def leaveEvent(self, _event):
        self.hover = None
        self.hovered.emit(None)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag = event.pos()

    def mouseReleaseEvent(self, _event):
        self.drag = None

    def mouseDoubleClickEvent(self, _event):
        self.fit()

    def wheelEvent(self, event):
        if not self.series:
            return
        f = 0.8 if event.angleDelta().y() > 0 else 1.25
        frame = self._frame(QRectF(self.rect()))
        pos = event.position() if hasattr(event, "position") else event.pos()
        x0, x1, y0, y1 = self.view
        cx = x0 + (pos.x() - frame.left()) / frame.width() * (x1 - x0)
        cy = y1 - (pos.y() - frame.top()) / frame.height() * (y1 - y0)
        only_x = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        self.view = [cx + (x0 - cx) * f, cx + (x1 - cx) * f,
                     y0 if only_x else cy + (y0 - cy) * f,
                     y1 if only_x else cy + (y1 - cy) * f]
        self.update()


class SectionWindow(QDialog):
    """Long section, cross sections and table, with exports."""

    hovered = pyqtSignal(object)        # chainage on the long section
    section_chosen = pyqtSignal(int)

    def __init__(self, dock):
        super().__init__(dock.iface.mainWindow())
        self.dock = dock
        self.long = self.cross = None
        self.setWindowTitle("Sections - QCT Surface Designer")
        self.setWindowFlags(Qt.WindowType.Window
                            | Qt.WindowType.WindowMinMaxButtonsHint
                            | Qt.WindowType.WindowCloseButtonHint)
        self.resize(1100, 650)
        root = QVBoxLayout(self)
        row = QHBoxLayout()
        for text, slot, tip in (
                ("Fit", self.fit, "Double click a plot does the same"),
                ("Save CSV", self.save_csv, ""),
                ("Save image", self.save_image, "PNG of the plot shown"),
                ("Save PDF", self.save_pdf,
                 "A3 pages at standard scales: plan over the map layers, "
                 "long section and cross sections, with optional project "
                 "information"),
                ("Save DXF", self.save_dxf,
                 "Lines in metres, levels times the vertical scale")):
            row.addWidget(button(text, slot, tip=tip))
        row.addStretch()
        row.addWidget(QLabel("Vertical scale (DXF) x"))
        self.exaggeration = QDoubleSpinBox()
        self.exaggeration.setRange(1, 50)
        self.exaggeration.setValue(10)
        row.addWidget(self.exaggeration)
        root.addLayout(row)
        self.tabs = QTabWidget()
        self.long_plot = Plot()
        self.long_plot.hovered.connect(self.hovered)
        self.tabs.addTab(self.long_plot, "Long section")
        page = QSplitter(Qt.Orientation.Horizontal)
        self.list = QListWidget()
        self.list.setMaximumWidth(150)
        self.list.currentRowChanged.connect(self._show_section)
        page.addWidget(self.list)
        right = QWidget()
        lay = QVBoxLayout(right)
        lay.setContentsMargins(0, 0, 0, 0)
        self.equal = QCheckBox("1:1 scale")
        self.equal.toggled.connect(lambda on: self.cross_plot.set_equal(on))
        lay.addWidget(self.equal)
        self.cross_plot = Plot()
        lay.addWidget(self.cross_plot, 1)
        page.addWidget(right)
        page.setStretchFactor(0, 0)
        page.setStretchFactor(1, 1)
        page.setSizes([150, 900])
        self.tabs.addTab(page, "Cross sections")
        tab = QWidget()
        lay = QVBoxLayout(tab)
        row = QHBoxLayout()
        row.addWidget(QLabel("Chainage every"))
        self.interval = QDoubleSpinBox()
        self.interval.setRange(0.1, 10000)
        self.interval.setValue(10)
        self.interval.setSuffix(" m")
        self.interval.valueChanged.connect(lambda _: self._fill_table())
        row.addWidget(self.interval)
        row.addStretch()
        lay.addLayout(row)
        self.table = QTableWidget()
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(self.table)
        self.tabs.addTab(tab, "Table")
        root.addWidget(self.tabs, 1)

    # -------------------------------------------------------- results
    def show_long(self, result, interval):
        self.long = result
        self.interval.setValue(interval)
        self.long_plot.set_data(result["series"], "Long section",
                                "Chainage", chainage=True)
        self._fill_table()
        self.tabs.setCurrentIndex(0)
        self._raise()

    def show_cross(self, result):
        self.cross = result
        self.list.blockSignals(True)
        self.list.clear()
        for sec in result["sections"]:
            self.list.addItem(profile.chainage_text(sec["ch"]))
        self.list.blockSignals(False)
        self.list.setCurrentRow(0)
        self._show_section(0)
        self.tabs.setCurrentIndex(1)
        self._raise()

    def _raise(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def _show_section(self, row):
        if self.cross is None or not 0 <= row < len(self.cross["sections"]):
            return
        sec = self.cross["sections"][row]
        self.cross_plot.set_data(
            sec["series"], "Cross section " + profile.chainage_text(
                sec["ch"]), "Offset (m), left negative", centre=True)
        self.section_chosen.emit(row)

    def _fill_table(self):
        if self.long is None:
            return
        rows = profile.table(self.long, self.interval.value())
        names = [s["name"] for s in self.long["series"]]
        self.table.setColumnCount(3 + len(names))
        self.table.setHorizontalHeaderLabels(
            ["Chainage", "Easting", "Northing"] + names)
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            cells = [profile.chainage_text(row[0]), "{:.3f}".format(row[1]),
                     "{:.3f}".format(row[2])] + [
                "" if v is None else "{:.3f}".format(v) for v in row[3:]]
            for j, text in enumerate(cells):
                self.table.setItem(i, j, QTableWidgetItem(text))

    def fit(self):
        self.long_plot.fit()
        self.cross_plot.fit()

    # -------------------------------------------------------- exports
    def _current(self):
        """(result, plot) for the tab shown."""
        if self.tabs.currentIndex() == 1 and self.cross is not None:
            return self.cross, self.cross_plot
        if self.long is not None:
            return self.long, self.long_plot
        return self.cross, self.cross_plot

    def save_csv(self):
        result, _ = self._current()
        if result is None:
            return
        out = self.dock.ask_save("Save sections", "sections.csv",
                                 "CSV (*.csv)")
        if not out:
            return

        def job(_):
            if result["kind"] == "long":
                profile.save_long_csv(result, self.interval.value(), out)
            else:
                profile.save_cross_csv(result, out)
            self.dock.log("Saved " + out)
        self.dock.run("Save CSV", job)

    def save_image(self):
        _, plot = self._current()
        out = self.dock.ask_save("Save image", "section.png", "PNG (*.png)")
        if not out:
            return
        image = QImage(2400, 1300, QImage.Format.Format_ARGB32)
        image.fill(QColor("white"))
        painter = QPainter(image)
        painter.scale(2, 2)
        hover, plot.hover = plot.hover, None     # no cursor line in files
        plot.paint(painter, QRectF(0, 0, 1200, 650))
        plot.hover = hover
        painter.end()
        image.save(out)
        self.dock.log("Saved " + out)

    def save_pdf(self):
        if self.long is None and self.cross is None:
            return
        from .sections_pdf import SectionPdfDialog
        dlg = SectionPdfDialog(self, self.long is not None,
                               self.cross is not None)
        if not dlg.exec():
            return
        opts = dlg.options()
        out = self.dock.ask_save("Save PDF", "sections.pdf", "PDF (*.pdf)")
        if not out:
            return
        self.dock.run("Save PDF", lambda _: self._pdf(out, opts))

    def _pdf(self, out, opts):
        import os

        from . import pdfinfo
        from .sections_pdf import SectionsPdf
        layers = self.dock.iface.mapCanvas().layers()
        writer = SectionsPdf(self.long, self.cross, Plot, layers, opts,
                             pdfinfo.load_info(),
                             os.path.basename(self.dock.path or ""))
        for text in writer.write(out):
            self.dock.warn(text)
        self.dock.log("Saved " + out)

    def save_dxf(self):
        result, _ = self._current()
        if result is None:
            return
        out = self.dock.ask_save("Save DXF", "sections.dxf", "DXF (*.dxf)")
        if not out:
            return

        def job(_):
            profile.save_dxf(result, out, self.exaggeration.value(),
                             self.interval.value())
            self.dock.log("Saved " + out)
        self.dock.run("Save DXF", job)
