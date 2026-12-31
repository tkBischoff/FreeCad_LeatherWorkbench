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
        message = App.Qt.translate(
            "Leatherworking",
            "Leatherworking workbench loaded. Pattern creation is available; other tools remain in development.",
        )
        if App.ActiveDocument is None:
            message += " Open or create a document, then select a sketch or planar geometry."
        App.Console.PrintMessage(message + "\n")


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

        return _selected_pattern_source(Gui) is not None

    def Activated(self):
        import FreeCADGui as Gui

        selected_source = _selected_pattern_source(Gui)
        if selected_source is None:
            App.Console.PrintError(
                "Select one sketch or planar geometry in the active document.\n"
            )
            return

        doc, source, subname = selected_source
        try:
            from .pattern_feature import create_pattern_definition

            piece = create_pattern_definition(doc, source, subname)
        except Exception as exc:
            App.Console.PrintError(f"Create Pattern failed: {exc}\n")
            return

        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(piece)


def _selected_pattern_source(gui):
    """Return the one current-document source accepted by Create Pattern."""
    doc = App.ActiveDocument
    if doc is None:
        return None
    try:
        selection = gui.Selection.getSelectionEx()
        if len(selection) != 1:
            return None
        selected = selection[0]
        source = selected.Object
        source_doc = getattr(source, "Document", None)
        source_doc_name = getattr(source_doc, "Name", None)
        active_doc_name = getattr(doc, "Name", None)
        if source_doc is None or (
            source_doc is not doc
            and (not source_doc_name or source_doc_name != active_doc_name)
        ):
            return None
        subnames = tuple(selected.SubElementNames)
        if len(subnames) > 1:
            return None
        subname = subnames[0] if subnames else None
        type_id = getattr(source, "TypeId", "")
        if type_id == "Sketcher::SketchObject":
            # Viewport picks on a sketch commonly arrive as EdgeN selections.
            # The pattern source is the complete sketch, not that one edge.
            return doc, source, None
        if not hasattr(source, "Shape"):
            return None
        if subname is not None and not subname.startswith("Face"):
            return None
        return doc, source, subname
    except Exception:
        return None
