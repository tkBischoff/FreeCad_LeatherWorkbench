"""Contextual first-use guidance for the Leatherworking workbench."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui

from .commands import _selected_pattern_source


class ShowFirstUseGuideCommand:
    """Reopen the first-use guide from the workbench menu."""

    def __init__(self, workbench):
        self._workbench = workbench

    def GetResources(self):
        return {"MenuText": "Show Tutorial", "ToolTip": "Show the pattern creation tutorial"}

    def IsActive(self):
        return True

    def Activated(self):
        controller = getattr(self._workbench, "_first_use_controller", None)
        if controller is None:
            controller = FirstUseGuideController()
            self._workbench._first_use_controller = controller
        controller.show()


class FirstUseGuideController:
    """Show nonblocking first-use guidance for the active document."""

    _PREFERENCES = "User parameter:BaseApp/Preferences/Mod/Leatherworking"
    _HIDE_KEY = "HideFirstUseGuide"

    def __init__(self):
        self._guide = None
        App.addDocumentObserver(self)
        self._show_if_document_is_open()

    def slotCreatedDocument(self, *args):
        self._show_if_document_is_open()

    def slotActivateDocument(self, *args):
        self._show_if_document_is_open()

    def show(self):
        App.ParamGet(self._PREFERENCES).SetBool(self._HIDE_KEY, False)
        if App.ActiveDocument is None:
            return
        if self._guide is None or self._guide._closed:
            self._guide = FirstPatternGuide()
        else:
            self._guide.refresh()
        self._guide.form.show()

    def _show_if_document_is_open(self):
        if (
            self._guide is not None
            or App.ActiveDocument is None
            or App.ParamGet(self._PREFERENCES).GetBool(self._HIDE_KEY, False)
        ):
            return
        self._guide = FirstPatternGuide()
        self._guide.form.show()


class FirstPatternGuide:
    """Keep selection guidance in a modeless window beside the Tasks panel."""

    def __init__(self):
        self.form = QtGui.QWidget()
        layout = QtGui.QVBoxLayout(self.form)
        self.heading = QtGui.QLabel("Create your first pattern")
        self.message = QtGui.QLabel()
        self.message.setWordWrap(True)
        self.create_button = QtGui.QPushButton("Create Pattern")
        self.create_button.clicked.connect(self._create_pattern)
        self.hide_checkbox = QtGui.QCheckBox("Hide this tutorial")
        self.hide_checkbox.toggled.connect(self._hide_tutorial)
        layout.addWidget(self.heading)
        layout.addWidget(self.message)
        layout.addWidget(self.create_button)
        layout.addWidget(self.hide_checkbox)
        layout.addStretch(1)
        self._closed = False
        Gui.Selection.addObserver(self)
        App.addDocumentObserver(self)
        self.refresh()

    def refresh(self, *args):
        if self._closed:
            return
        if App.ActiveDocument is None:
            self.message.setText(
                "Open or create a document, then create a sketch or select planar geometry."
            )
            self.create_button.setEnabled(False)
        elif _selected_pattern_source(Gui) is None:
            self.message.setText(
                "Create a sketch in Sketcher, or select one sketch or planar face in the model."
            )
            self.create_button.setEnabled(False)
        else:
            self.message.setText("A pattern source is selected in the active document.")
            self.create_button.setEnabled(True)

    def addSelection(self, *args):
        self.refresh()

    def removeSelection(self, *args):
        self.refresh()

    def clearSelection(self, *args):
        self.refresh()

    def setSelection(self, *args):
        self.refresh()

    def slotActivateDocument(self, *args):
        self.refresh()

    def slotCreatedDocument(self, *args):
        self.refresh()

    def slotDeletedDocument(self, *args):
        self.refresh()

    def _create_pattern(self):
        if not self.create_button.isEnabled() or _selected_pattern_source(Gui) is None:
            self.refresh()
            return
        self._detach()
        self.form.hide()
        Gui.runCommand("Leatherworking_CreatePattern")

    def _hide_tutorial(self, checked):
        if not checked:
            return
        preferences = App.ParamGet(FirstUseGuideController._PREFERENCES)
        preferences.SetBool(FirstUseGuideController._HIDE_KEY, True)
        self.form.hide()
        self._detach()

    def _detach(self):
        if self._closed:
            return
        self._closed = True
        try:
            Gui.Selection.removeObserver(self)
        except Exception:
            pass
        try:
            App.removeDocumentObserver(self)
        except Exception:
            pass
