"""Sections PDF: A3 pages with a plan over the map layers, the long section
and the cross sections, all at standard scales, with a title block."""
import math

import numpy as np
from qgis.core import (QgsMapRendererParallelJob, QgsMapSettings,
                       QgsRectangle)
from qgis.PyQt.QtCore import QPointF, QRectF, QSettings, QSize, Qt
from qgis.PyQt.QtGui import (QColor, QFont, QFontMetricsF, QPageLayout,
                             QPageSize, QPainter, QPainterPath, QPdfWriter,
                             QPen, QPolygonF)
from qgis.PyQt.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox,
                                 QDoubleSpinBox, QFormLayout, QGroupBox,
                                 QPushButton, QVBoxLayout)

from . import pdfinfo, profile

PAGE_W, PAGE_H, EDGE = 420.0, 297.0, 10.0   # A3 landscape, mm
UPM = 1600.0 / PAGE_W                       # drawing units per mm
MAP_DPI = 200
KEY = pdfinfo.SCOPE + "/sections_pdf/"


# ------------------------------------------------------------ options
class SectionPdfDialog(QDialog):
    """What goes on the sections PDF and at what scales."""

    def __init__(self, parent, has_long, has_cross):
        super().__init__(parent)
        self.setWindowTitle("Sections PDF")
        s = QSettings()
        root = QVBoxLayout(self)

        def scale_row(form, label, key, tip=""):
            box = pdfinfo.scale_combo(tip)
            i = box.findData(s.value(KEY + key, 0, type=int))
            box.setCurrentIndex(max(i, 0))
            form.addRow(label, box)
            return box

        def exag_row(form, key, default):
            spin = QDoubleSpinBox()
            spin.setRange(1, 50)
            spin.setDecimals(1)
            spin.setPrefix("x ")
            spin.setValue(s.value(KEY + key, default, type=float))
            spin.setToolTip("Vertical scale = horizontal scale / this")
            form.addRow("Vertical exaggeration", spin)
            return spin

        box = QGroupBox("Plan")
        form = QFormLayout(box)
        self.plan = QCheckBox("Plan of the alignment and sections over the "
                              "map layers shown")
        self.plan.setChecked(s.value(KEY + "plan", True, type=bool))
        form.addRow(self.plan)
        self.plan_scale = scale_row(form, "Scale", "plan_scale")
        root.addWidget(box)
        box = QGroupBox("Long section")
        box.setEnabled(has_long)
        form = QFormLayout(box)
        self.long_scale = scale_row(form, "Horizontal scale", "long_scale")
        self.long_exag = exag_row(form, "long_exag", 10.0)
        root.addWidget(box)
        box = QGroupBox("Cross sections (6 per page, all at one scale)")
        box.setEnabled(has_cross)
        form = QFormLayout(box)
        self.cross_scale = scale_row(form, "Horizontal scale", "cross_scale")
        self.cross_exag = exag_row(form, "cross_exag", 2.0)
        root.addWidget(box)
        info = pdfinfo.load_info()
        self.show_info = QCheckBox("Project information (title block)")
        self.show_info.setChecked(bool(info.get("show")))
        edit = QPushButton("Edit project information...")
        edit.clicked.connect(self._edit)
        root.addWidget(self.show_info)
        root.addWidget(edit)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _edit(self):
        dlg = pdfinfo.ProjectInfoDialog(self)
        dlg.show_box.setChecked(self.show_info.isChecked())
        if dlg.exec():
            self.show_info.setChecked(dlg.info["show"])

    def options(self):
        s = QSettings()
        opts = {"plan": self.plan.isChecked(),
                "plan_scale": self.plan_scale.currentData(),
                "long_scale": self.long_scale.currentData(),
                "long_exag": self.long_exag.value(),
                "cross_scale": self.cross_scale.currentData(),
                "cross_exag": self.cross_exag.value()}
        for k, v in opts.items():
            s.setValue(KEY + k, v)
        info = pdfinfo.load_info()
        info["show"] = self.show_info.isChecked()
        pdfinfo.save_info(info)
        return opts


# --------------------------------------------------------------- plan
def _font(mm, bold=False):
    f = QFont()
    f.setPixelSize(max(1, int(round(mm * UPM))))
    f.setBold(bold)
    return f


def plan_extent(pts, lines, w_mm, h_mm, scale, geographic):
    """(extent, scale) for a plan area of w_mm x h_mm."""
    xy = [np.asarray(pts)] + [np.asarray(ln) for ln in lines]
    xy = np.vstack(xy)
    lo, hi = xy.min(axis=0), xy.max(axis=0)
    span = np.maximum(hi - lo, 1.0 if not geographic else 1e-5)
    mid = (lo + hi) / 2
    if geographic:          # no metric scale: just fit
        k = max(span[0] / w_mm, span[1] / h_mm) * 1.12
        half = np.array([w_mm, h_mm]) * k / 2
        return QgsRectangle(*(mid - half), *(mid + half)), 0
    if not scale:
        scale = pdfinfo.pick_scale(
            max(span[0] / w_mm, span[1] / h_mm) * 1.12 * 1000.0)
    half = np.array([w_mm, h_mm]) * scale / 1000.0 / 2
    return QgsRectangle(*(mid - half), *(mid + half)), scale


def draw_plan(painter, rect, layers, crs, pts, lines, chainages, start,
              scale):
    """Map image, alignment, section lines, chainages, north arrow and
    scale bar. Returns the scale used (0 for a geographic CRS)."""
    w_mm, h_mm = rect.width() / UPM, rect.height() / UPM
    geographic = crs.isGeographic()
    extent, scale = plan_extent(pts, lines, w_mm, h_mm, scale, geographic)
    settings = QgsMapSettings()
    settings.setDestinationCrs(crs)
    settings.setLayers(layers)
    settings.setOutputDpi(MAP_DPI)
    settings.setOutputSize(QSize(int(w_mm / 25.4 * MAP_DPI),
                                 int(h_mm / 25.4 * MAP_DPI)))
    settings.setExtent(extent)
    settings.setBackgroundColor(QColor("white"))
    if layers:
        job = QgsMapRendererParallelJob(settings)
        job.start()
        job.waitForFinished()
        painter.drawImage(rect, job.renderedImage())
    ext = settings.visibleExtent()

    def at(x, y):
        return QPointF(rect.left() + (x - ext.xMinimum()) / ext.width()
                       * rect.width(),
                       rect.top() + (ext.yMaximum() - y) / ext.height()
                       * rect.height())

    painter.save()
    painter.setClipRect(rect)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    halo = QPen(QColor(255, 255, 255, 220), 1.4 * UPM)
    small = _font(2.4)
    fm = QFontMetricsF(small)
    painter.setFont(small)
    for k, line in enumerate(lines):
        a, b = at(*line[0]), at(*line[1])
        painter.setPen(halo)
        painter.drawLine(a, b)
        painter.setPen(QPen(QColor("#424242"), 0.25 * UPM))
        painter.drawLine(a, b)
        _halo_text(painter, a, profile.chainage_text(chainages[k]), fm)
    path = QPainterPath(at(*pts[0]))
    for x, y in pts[1:]:
        path.lineTo(at(x, y))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(halo)
    painter.drawPath(path)
    painter.setPen(QPen(QColor("#6A1B9A"), 0.6 * UPM))
    painter.drawPath(path)
    # chainage ticks along the alignment
    ch = profile.chainages(np.asarray(pts))
    length = ch[-1]
    if length > 0 and not geographic and not lines:  # sections label it
        step = _tick_step(length, rect.width() / UPM, scale)
        d = math.ceil(start / step) * step - start
        while d <= length + 1e-9:
            p, v = profile.point_at(np.asarray(pts), ch, d)
            n = np.array([-v[1], v[0]]) * 1.5 * scale / 1000.0
            q0, q1 = at(*(p + n)), at(*(p - n))
            painter.setPen(QPen(QColor("#6A1B9A"), 0.3 * UPM))
            painter.drawLine(q0, q1)
            _halo_text(painter, at(*(p + n * 1.6)),
                       profile.chainage_text(d + start), fm)
            d += step
    painter.setClipping(False)
    painter.setPen(QPen(QColor(90, 90, 90), 0.3 * UPM))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRect(rect)
    _north(painter, QPointF(rect.right() - 8 * UPM, rect.top() + 4 * UPM))
    if scale:
        _scale_bar(painter, QPointF(rect.left() + 5 * UPM,
                                    rect.bottom() - 5 * UPM), scale, w_mm)
    painter.restore()
    return scale


def _tick_step(length, w_mm, scale):
    """Chainage label spacing about 25 mm apart on paper."""
    raw = 25.0 * scale / 1000.0
    for m in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000,
              5000, 10000):
        if m >= raw:
            return float(m)
    return float(10 ** math.ceil(math.log10(raw)))


def _halo_text(painter, at, text, fm):
    path = QPainterPath()
    path.addText(at + QPointF(0.8 * UPM, -0.8 * UPM), painter.font(), text)
    painter.setPen(QPen(QColor(255, 255, 255, 230), 0.8 * UPM))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(path)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(30, 30, 30))
    painter.drawPath(path)


def _north(painter, top):
    s = UPM
    left = QPolygonF([top, top + QPointF(-3 * s, 9 * s),
                      top + QPointF(0, 7 * s)])
    right = QPolygonF([top, top + QPointF(3 * s, 9 * s),
                       top + QPointF(0, 7 * s)])
    painter.setPen(QPen(QColor(30, 30, 30), 0.25 * s))
    painter.setBrush(QColor(30, 30, 30))
    painter.drawPolygon(left)
    painter.setBrush(QColor("white"))
    painter.drawPolygon(right)
    painter.setFont(_font(3.2, True))
    painter.drawText(QRectF(top.x() - 4 * s, top.y() + 9 * s, 8 * s, 5 * s),
                     Qt.AlignmentFlag.AlignHCenter, "N")


def _scale_bar(painter, base, scale, w_mm):
    """Four segments of a round length, labelled, on a white panel."""
    target = min(60.0, w_mm / 3) * scale / 1000.0 / 4
    seg = target
    for m in (0.1, 0.2, 0.5, 1, 2, 2.5, 5, 10, 20, 25, 50, 100, 200, 250,
              500, 1000, 2000, 5000):
        if m >= target * 0.7:
            seg = m
            break
    seg_mm = seg * 1000.0 / scale
    s = UPM
    font = _font(2.4)
    fm = QFontMetricsF(font)
    painter.setFont(font)
    width = 4 * seg_mm * s
    panel = QRectF(base.x() - 2 * s, base.y() - 7.5 * s,
                   width + 4 * s + fm.horizontalAdvance(" 0000 m"),
                   10 * s)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(255, 255, 255, 230))
    painter.drawRect(panel)
    painter.setPen(QPen(QColor(30, 30, 30), 0.2 * s))
    for i in range(4):
        painter.setBrush(QColor(30, 30, 30) if i % 2 == 0
                         else QColor("white"))
        painter.drawRect(QRectF(base.x() + i * seg_mm * s, base.y() - 1.5 * s,
                                seg_mm * s, 1.5 * s))
    for i in range(5):
        text = "{:g}".format(round(i * seg, 6)) + (" m" if i == 4 else "")
        x = base.x() + i * seg_mm * s
        tw = fm.horizontalAdvance(text)
        painter.drawText(QRectF(x - (0 if i == 4 else tw / 2),
                                base.y() - 6.5 * s, tw + 2 * s, 4 * s),
                         Qt.AlignmentFlag.AlignLeft, text)


# -------------------------------------------------------------- pages
class SectionsPdf:
    """Writes the sections PDF; warnings are collected in .warnings."""

    def __init__(self, long_res, cross_res, plot_cls, layers, opts, info,
                 design_file):
        self.long, self.cross = long_res, cross_res
        self.plot_cls = plot_cls
        self.layers = layers
        self.opts = opts
        self.info = info
        self.design_file = design_file
        self.warnings = []

    # page frame: header, content area, title block or footer
    def _content(self):
        block = pdfinfo.block_height(self.info)
        bottom = PAGE_H - EDGE - (block + 3 if block else 6)
        return QRectF(EDGE * UPM, (EDGE + 9) * UPM, (PAGE_W - 2 * EDGE) * UPM,
                      (bottom - EDGE - 9) * UPM)

    def _frame_page(self, painter, title, scale_text, sheet):
        painter.setPen(QColor("#1565C0"))
        painter.setFont(_font(5.0, True))
        painter.drawText(QRectF(EDGE * UPM, EDGE * UPM,
                                (PAGE_W - 2 * EDGE) * UPM, 8 * UPM),
                         Qt.AlignmentFlag.AlignLeft
                         | Qt.AlignmentFlag.AlignVCenter, title)
        painter.setPen(QColor(60, 60, 60))
        painter.setFont(_font(3.2))
        painter.drawText(QRectF(EDGE * UPM, EDGE * UPM,
                                (PAGE_W - 2 * EDGE) * UPM, 8 * UPM),
                         Qt.AlignmentFlag.AlignRight
                         | Qt.AlignmentFlag.AlignVCenter, scale_text)
        block = pdfinfo.block_height(self.info)
        if block:
            rect = QRectF(EDGE * UPM, (PAGE_H - EDGE - block) * UPM,
                          (PAGE_W - 2 * EDGE) * UPM, block * UPM)
            pdfinfo.draw_title_block(
                painter, rect, pdfinfo.title_cells(
                    self.info, title, scale_text, sheet, self.design_file),
                UPM)
        else:
            painter.setFont(_font(2.4))
            painter.setPen(QColor(110, 110, 110))
            painter.drawText(QRectF(EDGE * UPM, (PAGE_H - EDGE - 4) * UPM,
                                    (PAGE_W - 2 * EDGE) * UPM, 4 * UPM),
                             Qt.AlignmentFlag.AlignLeft,
                             pdfinfo.footer_text(self.design_file))
            painter.drawText(QRectF(EDGE * UPM, (PAGE_H - EDGE - 4) * UPM,
                                    (PAGE_W - 2 * EDGE) * UPM, 4 * UPM),
                             Qt.AlignmentFlag.AlignRight, "Sheet " + sheet)

    def _alignment(self):
        res = self.long or self.cross
        return res.get("pts"), res.get("crs")

    def _plot_frame_mm(self, rect):
        plot = self.plot_cls()
        frame = plot._frame(rect)
        return frame.width() / UPM, frame.height() / UPM

    def _long_scales(self, rect):
        plot = self.plot_cls()
        plot.set_data(self.long["series"], "", "")
        x0, x1, y0, y1 = plot.extent()
        w, h = self._plot_frame_mm(rect)
        e = self.opts["long_exag"]
        need_h = (x1 - x0) / w * 1000.0
        need_v = (y1 - y0) / h * 1000.0
        hs = self.opts["long_scale"]
        if not hs:
            hs = pdfinfo.pick_scale(max(need_h, need_v * e))
        elif hs < need_h * 0.999 or hs / e < need_v * 0.999:
            self.warnings.append(
                "The long section does not fit at 1:{:,} with x{:g}; use "
                "Auto or a smaller scale.".format(hs, e))
        return hs, hs / e

    def _cross_scales(self, cell):
        plot = self.plot_cls()
        need_h = need_v = 0.0
        w, h = self._plot_frame_mm(cell)
        for sec in self.cross["sections"]:
            plot.set_data(sec["series"], "", "", centre=True)
            x0, x1, y0, y1 = plot.extent()
            width = self.cross["left"] + self.cross["right"]
            need_h = max(need_h, max(width, x1 - x0) / w * 1000.0)
            need_v = max(need_v, (y1 - y0) / h * 1000.0)
        e = self.opts["cross_exag"]
        hs = self.opts["cross_scale"]
        if not hs:
            hs = pdfinfo.pick_scale(max(need_h, need_v * e))
        elif hs < need_h * 0.999 or hs / e < need_v * 0.999:
            self.warnings.append(
                "Some cross sections do not fit at 1:{:,} with x{:g}; use "
                "Auto or a smaller scale.".format(hs, e))
        return hs, hs / e

    def write(self, out):
        pdf = QPdfWriter(out)
        pdf.setPageSize(QPageSize(QPageSize.PageSizeId.A3))
        pdf.setPageOrientation(QPageLayout.Orientation.Landscape)
        pdf.setResolution(300)
        pdf.setTitle("Sections")
        painter = QPainter(pdf)
        k = pdf.width() / 1600.0
        painter.scale(k, k)
        content = self._content()
        pts, crs = self._alignment()
        plan = self.opts["plan"] and pts is not None and crs is not None
        lines = [s["line"] for s in self.cross["sections"]] \
            if self.cross else []
        chs = [s["ch"] for s in self.cross["sections"]] if self.cross else []
        start = (self.long or {}).get("start")
        if start is None:
            start = chs[0] if chs else 0.0
        n_cross = (math.ceil(len(self.cross["sections"]) / 6)
                   if self.cross else 0)
        first_pages = 1 if (self.long or plan) else 0
        total = first_pages + n_cross
        sheet = 0
        if first_pages:
            sheet += 1
            parts = []
            title = "Long section" if self.long else "Plan"
            if plan:
                plan_rect = (QRectF(content.left(), content.top(),
                                    content.width(), content.height() * 0.42)
                             if self.long else content)
                ps = draw_plan(painter, plan_rect, self.layers, crs,
                               np.asarray(pts), lines, chs, start,
                               self.opts["plan_scale"])
                parts.append("Plan " + (pdfinfo.scale_text(ps) if ps
                                        else "not to scale"))
                title = "Plan and long section" if self.long else "Plan"
            if self.long:
                rect = (QRectF(content.left(),
                               content.top() + content.height() * 0.42
                               + 4 * UPM, content.width(),
                               content.height() * 0.58 - 4 * UPM)
                        if plan else content)
                hs, vs = self._long_scales(rect)
                plot = self.plot_cls()
                plot.set_data(self.long["series"],
                              "Long section  H {}  V {}".format(
                                  pdfinfo.scale_text(hs),
                                  pdfinfo.scale_text(vs)),
                              "Chainage (m)", chainage=True)
                plot.fixed = (hs, vs, UPM)
                plot.paint(painter, rect)
                parts.append("Long H {} V {}".format(
                    pdfinfo.scale_text(hs), pdfinfo.scale_text(vs)))
            self._frame_page(painter, title, "   ".join(parts),
                             "{} of {}".format(sheet, total))
        if self.cross:
            secs = self.cross["sections"]
            cw, chh = content.width() / 3, content.height() / 2
            cell0 = QRectF(0, 0, cw - 3 * UPM, chh - 3 * UPM)
            hs, vs = self._cross_scales(cell0)
            text = "Cross sections H {}  V {}".format(
                pdfinfo.scale_text(hs), pdfinfo.scale_text(vs))
            plot = self.plot_cls()
            for k0 in range(0, len(secs), 6):
                if sheet:
                    pdf.newPage()
                sheet += 1
                for j, sec in enumerate(secs[k0:k0 + 6]):
                    cell = QRectF(content.left() + (j % 3) * cw,
                                  content.top() + (j // 3) * chh,
                                  cw - 3 * UPM, chh - 3 * UPM)
                    plot.set_data(sec["series"], "CH " +
                                  profile.chainage_text(sec["ch"]),
                                  "Offset (m), left negative", centre=True)
                    plot.fixed = (hs, vs, UPM)
                    plot.paint(painter, cell)
                self._frame_page(painter, "Cross sections", text,
                                 "{} of {}".format(sheet, total))
        painter.end()
        return self.warnings
