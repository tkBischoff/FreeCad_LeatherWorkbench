import FreeCAD as App


class InstallationStatusCommand:
    def GetResources(self):
        return {
            "MenuText": App.Qt.translate("Leatherworking", "Installation status"),
            "ToolTip": App.Qt.translate(
                "Leatherworking", "Report whether the Leatherworking workbench is loaded"
            ),
        }

    def Activated(self):
        App.Console.PrintMessage(
            App.Qt.translate(
                "Leatherworking",
                "Leatherworking workbench loaded. Pattern creation is available; other tools remain in development.",
            )
            + "\n"
        )


class CreatePatternCommand:
    def GetResources(self):
        return {
            "MenuText": App.Qt.translate("Leatherworking", "Create Pattern"),
            "ToolTip": App.Qt.translate(
                "Leatherworking", "Create a local XY pattern definition from planar geometry"
            ),
        }

    def IsActive(self):
        import FreeCADGui as Gui

        return App.ActiveDocument is not None and len(Gui.Selection.getSelectionEx()) == 1

    def Activated(self):
        import FreeCADGui as Gui

        doc = App.ActiveDocument
        selection = Gui.Selection.getSelectionEx()
        if doc is None:
            App.Console.PrintError("Create Pattern requires an open document.\n")
            return
        if len(selection) != 1:
            App.Console.PrintError("Select one sketch or planar geometry object.\n")
            return

        selected = selection[0]
        source = selected.Object
        subnames = tuple(selected.SubElementNames)
        if len(subnames) > 1:
            App.Console.PrintError("Select one sketch, planar object, or planar face.\n")
            return
        subname = subnames[0] if subnames else None
        try:
            from .pattern_feature import create_pattern_definition

            piece = create_pattern_definition(doc, source, subname)
        except Exception as exc:
            App.Console.PrintError(f"Create Pattern failed: {exc}\n")
            return

        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(piece)
