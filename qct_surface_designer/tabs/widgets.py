"""Small shared widget helpers."""
from qgis.gui import QgsCollapsibleGroupBox
from qgis.PyQt.QtWidgets import (QComboBox, QDoubleSpinBox, QPushButton,
                                 QSizePolicy)

PRIMARY = ("QPushButton{background:#1565C0;color:white;border-radius:3px;"
           "padding:6px;font-weight:bold;}"
           "QPushButton:disabled{background:#9db4cc;}")


def combo():
    """A combo box that does not force the panel to be wide."""
    box = QComboBox()
    box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    box.setMinimumWidth(120)
    return box


def fill(box, items):
    """Refill a combo with (label, data), keeping the selection."""
    keep = box.currentData()
    box.blockSignals(True)
    box.clear()
    for label, data in items:
        box.addItem(label, data)
    for i in range(box.count()):
        if box.itemData(i) == keep:
            box.setCurrentIndex(i)
            break
    box.blockSignals(False)


def number(value, low, high, decimals=2, suffix=" m", special=""):
    box = QDoubleSpinBox()
    box.setDecimals(decimals)
    box.setRange(low, high)
    box.setValue(value)
    box.setSuffix(suffix)
    box.setSpecialValueText(special)
    return box


def button(text, slot, primary=False, tip=""):
    b = QPushButton(text)
    if primary:
        b.setStyleSheet(PRIMARY)
    b.setToolTip(tip)
    b.clicked.connect(lambda _=False: slot())
    return b


def group(title, key):
    """A group box that folds up to its title; the state is remembered."""
    box = QgsCollapsibleGroupBox(title)
    box.setObjectName("qct_sd_" + key)
    box.setSaveCollapsedState(True)
    return box


def surface_picker(dock):
    """A combo of the design file's surfaces."""
    box = combo()
    box.setToolTip("Surfaces in the design file")
    return box


def fill_surfaces(box, dock):
    fill(box, [(n, n) for n in dock.surface_names()])
