import FreeCAD as App


class InstallationStatusCommand:
    def GetResources(self):
        return {
            "MenuText": App.Qt.translate("Leatherworking", "Installation status"),
            "ToolTip": App.Qt.translate(
                "Leatherworking", "Report whether the workbench scaffold is loaded"
            ),
        }

    def Activated(self):
        App.Console.PrintMessage(
            App.Qt.translate(
                "Leatherworking",
                "Leatherworking scaffold loaded. Pattern tools are not implemented yet.",
            )
            + "\n"
        )
