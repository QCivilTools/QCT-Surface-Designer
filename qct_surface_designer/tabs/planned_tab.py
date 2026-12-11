"""A tab whose tools are still to come: shows what it will hold."""
from qgis.PyQt.QtWidgets import QLabel, QVBoxLayout, QWidget

PLANNED = {
    "grading": ("Grading", [
        "Pads, flat or on a grade",
        "Grade from a feature line to a surface, a level, a distance or a "
        "relative height, with cut and fill slopes",
        "Preview before applying",
        "Balance cut and fill by raising or lowering a pad"]),
    "edits": ("Surface edits", [
        "Paste one surface onto another",
        "Simplify a surface within a level error",
        "Difference surface between two surfaces",
        "Swap triangle edges and delete triangles"]),
}


class PlannedTab(QWidget):
    def __init__(self, key):
        super().__init__()
        title, items = PLANNED[key]
        text = QLabel("<h3>{}</h3><p>These tools are coming in a later "
                      "version:</p><ul>{}</ul>".format(
                          title, "".join("<li>{}</li>".format(i)
                                         for i in items)))
        text.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.addWidget(text)
        lay.addStretch()

    def refresh(self):
        pass
