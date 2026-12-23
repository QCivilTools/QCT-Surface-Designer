"""Shared PDF helpers: project information, print scales, title block."""
import json
from datetime import datetime

from qgis.core import QgsProject
from qgis.PyQt.QtCore import QRectF, QSettings, Qt
from qgis.PyQt.QtGui import QColor, QFont, QFontMetricsF, QPen
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog,
                                 QDialogButtonBox, QFormLayout, QLineEdit,
                                 QPlainTextEdit, QVBoxLayout)

SCOPE = "QCTSurfaceDesigner"
SCALES = (50, 100, 200, 250, 500, 1000, 1250, 2000, 2500, 5000, 10000,
          20000, 25000, 50000, 100000)
FIELDS = (("project", "Project"), ("client", "Client"),
          ("job", "Job number"), ("site", "Site / location"),
          ("drawn", "Drawn by"), ("checked", "Checked by"),
          ("revision", "Revision"), ("notes", "Notes"))


# ----------------------------------------------------------- scales
def pick_scale(needed):
    """The smallest standard scale (1:n) at which the content fits."""
    for s in SCALES:
        if s >= needed * 0.999:
            return s
    return int(needed) + 1


def scale_combo(tip=""):
    box = QComboBox()
    box.addItem("Auto (fits the page)", 0)
    for s in SCALES:
        box.addItem("1:{:,}".format(s), s)
    box.setToolTip(tip or "Auto picks the largest standard scale that fits")
    return box


def scale_text(n):
    return "1:{:,}".format(int(round(n)))


# ----------------------------------------------- project information
def load_info():
    """Project information saved in the QGIS project (and 'show' flag)."""
    text = QgsProject.instance().readEntry(SCOPE, "pdf_info", "")[0]
    try:
        info = json.loads(text) if text else {}
    except ValueError:
        info = {}
    if not info.get("drawn"):
        info["drawn"] = QSettings().value(SCOPE + "/pdf_drawn", "", type=str)
    info.setdefault("show", False)
    return info


def save_info(info):
    QgsProject.instance().writeEntry(SCOPE, "pdf_info", json.dumps(info))
    if info.get("drawn"):
        QSettings().setValue(SCOPE + "/pdf_drawn", info["drawn"])


class ProjectInfoDialog(QDialog):
    """Edit the project information printed on the PDFs."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Project information on PDFs")
        self.info = load_info()
        root = QVBoxLayout(self)
        self.show_box = QCheckBox("Show project information on PDFs")
        self.show_box.setChecked(bool(self.info.get("show")))
        root.addWidget(self.show_box)
        form = QFormLayout()
        self.edits = {}
        for key, label in FIELDS:
            if key == "notes":
                edit = QPlainTextEdit(self.info.get(key, ""))
                edit.setMaximumHeight(60)
            else:
                edit = QLineEdit(self.info.get(key, ""))
            self.edits[key] = edit
            form.addRow(label, edit)
        root.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self.resize(420, 0)

    def accept(self):
        for key, edit in self.edits.items():
            self.info[key] = (edit.toPlainText() if key == "notes"
                              else edit.text()).strip()
        self.info["show"] = self.show_box.isChecked()
        save_info(self.info)
        super().accept()


def title_cells(info, title, scale, sheet, design_file):
    """Title block cells as rows of (label, value); empty info is left out.

    The last row always holds the drawing title, scale, date and sheet.
    """
    top = [(label, info.get(key, "")) for key, label in FIELDS
           if key not in ("notes",) and info.get(key)]
    if info.get("notes"):
        top.append(("Notes", " ".join(info["notes"].split())))
    bottom = [("Drawing", title), ("Scale (A3)", scale or "-"),
              ("Date", datetime.now().strftime("%d %b %Y")),
              ("Sheet", sheet), ("Design file", design_file)]
    return top, bottom


def footer_text(design_file):
    return "{}   Design file: {}   QCT Surface Designer".format(
        datetime.now().strftime("%d %b %Y %H:%M"), design_file)


# ------------------------------------------ title block for QPainter
def block_height(info):
    """Height in mm of the title block (0 if it is not shown)."""
    return 24.0 if info.get("show") else 0.0


def draw_title_block(painter, rect, cells, upm):
    """Two rows of labelled boxes; rect in painter units, upm units/mm."""
    top, bottom = cells
    painter.save()
    pen = QPen(QColor(120, 120, 120))
    pen.setWidthF(0.25 * upm)
    painter.setPen(pen)
    painter.setBrush(QColor("white"))
    painter.drawRect(rect)
    small, value = QFont(), QFont()
    small.setPixelSize(max(1, int(round(2.1 * upm))))
    value.setPixelSize(max(1, int(round(2.9 * upm))))
    rows = [r for r in (top, bottom) if r]
    h = rect.height() / len(rows)
    for i, row in enumerate(rows):
        y = rect.top() + i * h
        weights = [3.0 if lb in ("Drawing", "Project", "Notes",
                                 "Design file") else 1.6 for lb, _ in row]
        x = rect.left()
        for (label, text), w in zip(row, weights):
            cw = rect.width() * w / sum(weights)
            box = QRectF(x, y, cw, h)
            painter.setPen(pen)
            painter.drawRect(box)
            inner = box.adjusted(1.2 * upm, 0.8 * upm, -1.2 * upm, 0)
            painter.setPen(QColor(90, 90, 90))
            painter.setFont(small)
            painter.drawText(inner, Qt.AlignmentFlag.AlignLeft
                             | Qt.AlignmentFlag.AlignTop, label)
            painter.setPen(QColor(20, 20, 20))
            painter.setFont(value)
            fm = QFontMetricsF(value)
            shown = fm.elidedText(str(text), Qt.TextElideMode.ElideRight,
                                  inner.width())
            painter.drawText(inner.adjusted(0, 0, 0, -0.8 * upm),
                             Qt.AlignmentFlag.AlignLeft
                             | Qt.AlignmentFlag.AlignBottom, shown)
            x += cw
    painter.restore()
