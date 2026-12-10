"""Plugin lifecycle: menu action and dock panel."""
import os

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction

from .qct_menu_helper import (get_or_create_qct_menu,
                              remove_action_from_qct_menu)


class SurfaceDesignerPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dock = None

    def initGui(self):
        icon = QIcon(os.path.join(os.path.dirname(__file__), "icon.png"))
        self.action = QAction(icon, "Surface Designer",
                              self.iface.mainWindow())
        self.action.triggered.connect(self.run)
        get_or_create_qct_menu(self.iface).addAction(self.action)
        self.iface.addPluginToVectorMenu("QCivilTools", self.action)

    def unload(self):
        if self.dock is not None:
            self.dock.shutdown()
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None
        remove_action_from_qct_menu(self.iface, self.action)
        self.iface.removePluginVectorMenu("QCivilTools", self.action)
        self.action.deleteLater()

    def run(self):
        if self.dock is None:
            from .dialog import SurfaceDesignerDock
            self.dock = SurfaceDesignerDock(self.iface)
            self.iface.addDockWidget(
                Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
            self.dock.restore_place()
        self.dock.show()
        self.dock.raise_()
