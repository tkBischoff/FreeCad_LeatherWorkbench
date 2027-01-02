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
            "Leatherworking workbench loaded. Pattern and manufacturing-mark commands are "
            "available; assembly and print tools remain in development.",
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
            App.Console.PrintError("Select one sketch or planar geometry in the active document.\n")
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


def _selected_pattern_mark_target(gui):
    """Return a selected pattern definition and optional single edge subelement."""
    selection = gui.Selection.getSelectionEx()
    if len(selection) != 1:
        return None
    selected = selection[0]
    obj = selected.Object
    if getattr(obj, "Proxy", None).__class__.__name__ != "PatternDefinition":
        return None
    if getattr(obj, "Document", None) is not App.ActiveDocument:
        return None
    subnames = tuple(selected.SubElementNames)
    if len(subnames) > 1 or (subnames and not subnames[0].startswith("Edge")):
        return None
    return obj, subnames[0] if subnames else None


class AddPatternMarkCommand:
    """Add a stitch row, fold line, or alignment cross to a pattern."""

    def __init__(self, kind):
        self.kind = kind

    def GetResources(self):
        return {
            "MenuText": f"Add {self.kind}",
            "ToolTip": f"Add an editable {self.kind.lower()} to the selected pattern",
        }

    def IsActive(self):
        import FreeCADGui as Gui

        if self.kind == "Stitch row":
            return _selected_stitch_sketch_target(Gui) is not None
        target = _selected_pattern_mark_target(Gui)
        if target is None:
            return False
        _parent, subname = target
        return self.kind == "Alignment mark" or subname is not None

    def Activated(self):
        import FreeCADGui as Gui
        from PySide import QtGui

        if self.kind == "Stitch row":
            target = _selected_stitch_sketch_target(Gui)
            if target is None:
                App.Console.PrintError(
                    "Select one sketch attached to a Leatherworking pattern face.\n"
                )
                return
            parent, sketch = target
            source = sketch
        else:
            target = _selected_pattern_mark_target(Gui)
            if target is None:
                App.Console.PrintError("Select one pattern, and select one edge for a fold line.\n")
                return
            parent, subname = target
            source = (parent, [subname]) if subname else None
        mark_id, accepted = QtGui.QInputDialog.getText(None, "Add Pattern Mark", "Mark ID")
        if not accepted:
            return
        if not mark_id.strip():
            App.Console.PrintError("Pattern mark ID must not be blank.\n")
            return
        values = {}
        questions = {
            "Stitch row": (
                ("Pitch", "Pitch (mm)", 4.0),
                ("StartInset", "Start inset (mm)", 0.0),
                ("EndInset", "End inset (mm)", 0.0),
                ("HoleDiameter", "Cut-hole diameter; 0 for punch dots (mm)", 0.0),
            ),
            "Alignment mark": (
                ("X", "X (mm)", 0.0),
                ("Y", "Y (mm)", 0.0),
                ("HalfSize", "Half arm length (mm)", 1.0),
            ),
            "Fold line": (),
        }[self.kind]
        for prop, label, default in questions:
            value, ok = QtGui.QInputDialog.getDouble(
                None, self.kind, label, default, -10000, 10000, 3
            )
            if not ok:
                return
            values[prop] = value
        try:
            from .pattern_marks import create_pattern_mark

            create_pattern_mark(
                App.ActiveDocument, parent, mark_id.strip(), self.kind, source, **values
            )
        except Exception as exc:
            App.Console.PrintError(f"Add pattern mark failed: {exc}\n")


class EditPatternMarkCommand:
    """Edit an existing mark's ID-scoped settings in one document transaction."""

    def GetResources(self):
        return {
            "MenuText": "Edit Pattern Mark",
            "ToolTip": "Edit the selected stitch, fold, or alignment mark",
        }

    def IsActive(self):
        import FreeCADGui as Gui

        return _selected_pattern_mark_edit_target(Gui) is not None

    def Activated(self):
        import FreeCADGui as Gui
        from PySide import QtGui

        if not self.IsActive():
            return
        mark, replacement = _selected_pattern_mark_edit_target(Gui)
        properties = {
            "Stitch row": (
                ("Pitch", "Pitch (mm)"),
                ("StartInset", "Start inset (mm)"),
                ("EndInset", "End inset (mm)"),
                ("HoleDiameter", "Cut-hole diameter; 0 for punch dots (mm)"),
            ),
            "Fold line": (),
            "Alignment mark": (
                ("X", "X (mm)"),
                ("Y", "Y (mm)"),
                ("HalfSize", "Half arm length (mm)"),
            ),
        }[mark.Kind]
        if mark.Kind == "Fold line" and replacement is None:
            App.Console.PrintError("Select the fold mark and its replacement pattern edge.\n")
            return
        values = {}
        for prop, label in properties:
            value, ok = QtGui.QInputDialog.getDouble(
                None, "Edit Pattern Mark", label, float(getattr(mark, prop)), -10000, 10000, 3
            )
            if not ok:
                return
            values[prop] = value
        try:
            from .pattern_marks import edit_pattern_mark

            if mark.Kind == "Stitch row":
                source = replacement
            else:
                source = (replacement[0], [replacement[1]]) if replacement is not None else None
            edit_pattern_mark(App.ActiveDocument, mark, source, **values)
        except Exception as exc:
            App.Console.PrintError(f"Edit pattern mark failed: {exc}\n")


def _selected_pattern_mark_edit_target(gui):
    """Return one mark and an optional selected replacement edge."""
    selections = gui.Selection.getSelectionEx()
    marks = [
        item
        for item in selections
        if getattr(item.Object, "Proxy", None).__class__.__name__ == "PatternMark"
    ]
    if len(marks) != 1:
        return None
    mark = marks[0].Object
    if getattr(mark, "Document", None) is not App.ActiveDocument:
        return None
    extras = [item for item in selections if item != marks[0]]
    replacement = None
    if extras:
        if len(extras) != 1:
            return None
        item = extras[0]
        if mark.Kind == "Stitch row":
            if tuple(item.SubElementNames):
                return None
            sketch_target = _stitch_sketch_target(item.Object)
            if sketch_target is None or sketch_target[0] != mark.Parent:
                return None
            replacement = item.Object
        elif mark.Kind == "Fold line":
            parent = item.Object
            subnames = tuple(item.SubElementNames)
            if (
                getattr(parent, "Proxy", None).__class__.__name__ != "PatternDefinition"
                or getattr(parent, "Document", None) is not App.ActiveDocument
                or getattr(mark, "Parent", None) != parent
                or len(subnames) != 1
                or not subnames[0].startswith("Edge")
            ):
                return None
            replacement = parent, subnames[0]
        else:
            return None
    return mark, replacement


def _stitch_sketch_target(sketch):
    if getattr(sketch, "TypeId", "") != "Sketcher::SketchObject":
        return None
    if getattr(sketch, "Document", None) is not App.ActiveDocument:
        return None
    try:
        from .pattern_marks import stitch_sketch_parent

        parent = stitch_sketch_parent(sketch)
    except (ImportError, ValueError):
        return None
    if getattr(parent, "Document", None) is not App.ActiveDocument:
        return None
    return parent, sketch


def _selected_stitch_sketch_target(gui):
    selection = gui.Selection.getSelectionEx()
    if len(selection) != 1 or tuple(selection[0].SubElementNames):
        return None
    return _stitch_sketch_target(selection[0].Object)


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
            source_doc is not doc and (not source_doc_name or source_doc_name != active_doc_name)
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
