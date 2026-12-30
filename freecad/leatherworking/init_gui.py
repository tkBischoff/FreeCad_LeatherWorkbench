from pathlib import Path

import FreeCAD as App
import FreeCADGui as Gui

from .commands import InstallationStatusCommand


class LeatherworkingWorkbench(Gui.Workbench):
    MenuText = App.Qt.translate("Leatherworking", "Leatherworking")
    ToolTip = App.Qt.translate(
        "Leatherworking", "Leatherworking pattern design and assembly"
    )
    Icon = str(Path(__file__).parent / "resources" / "icons" / "leatherworking.svg")

    def Initialize(self):
        command = "Leatherworking_InstallationStatus"
        Gui.addCommand(command, InstallationStatusCommand())
        self.appendMenu(self.MenuText, [command])


Gui.addWorkbench(LeatherworkingWorkbench())
