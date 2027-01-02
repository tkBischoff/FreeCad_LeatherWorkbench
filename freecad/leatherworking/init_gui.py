from pathlib import Path

import FreeCAD as App
import FreeCADGui as Gui

from .commands import (
    AddPatternMarkCommand,
    CreatePatternCommand,
    EditPatternMarkCommand,
    InstallationStatusCommand,
)


class LeatherworkingWorkbench(Gui.Workbench):
    MenuText = App.Qt.translate("Leatherworking", "Leatherworking")
    ToolTip = App.Qt.translate("Leatherworking", "Leatherworking pattern design and assembly")
    Icon = str(Path(__file__).parent / "resources" / "icons" / "leatherworking.svg")

    def Initialize(self):
        from .first_use import ShowFirstUseGuideCommand

        command = "Leatherworking_InstallationStatus"
        create_pattern = "Leatherworking_CreatePattern"
        show_tutorial = "Leatherworking_ShowTutorial"
        add_stitches = "Leatherworking_AddStitchRow"
        add_fold = "Leatherworking_AddFoldLine"
        add_alignment = "Leatherworking_AddAlignmentMark"
        edit_mark = "Leatherworking_EditPatternMark"
        Gui.addCommand(command, InstallationStatusCommand())
        Gui.addCommand(create_pattern, CreatePatternCommand())
        Gui.addCommand(add_stitches, AddPatternMarkCommand("Stitch row"))
        Gui.addCommand(add_fold, AddPatternMarkCommand("Fold line"))
        Gui.addCommand(add_alignment, AddPatternMarkCommand("Alignment mark"))
        Gui.addCommand(edit_mark, EditPatternMarkCommand())
        Gui.addCommand(show_tutorial, ShowFirstUseGuideCommand(self))
        self.appendMenu(
            self.MenuText,
            [
                create_pattern,
                add_stitches,
                add_fold,
                add_alignment,
                edit_mark,
                show_tutorial,
                command,
            ],
        )

    def Activated(self):
        if getattr(self, "_first_use_controller", None) is None:
            from .first_use import FirstUseGuideController

            self._first_use_controller = FirstUseGuideController()


Gui.addWorkbench(LeatherworkingWorkbench())
