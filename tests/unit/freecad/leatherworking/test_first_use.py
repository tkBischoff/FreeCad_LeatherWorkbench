import importlib
import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import patch


class Widget:
    def __init__(self, *args):
        self.visible = False
        self.enabled = None
        self.text = None
        self.toggled = Signal()
        self.clicked = Signal()

    def setWordWrap(self, value):
        pass

    def setText(self, value):
        self.text = value

    def setEnabled(self, value):
        self.enabled = value

    def isEnabled(self):
        return self.enabled

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False


class Signal:
    def connect(self, callback):
        self.callback = callback


class Layout:
    def __init__(self, *args):
        pass

    def addWidget(self, widget):
        pass

    def addStretch(self, stretch):
        pass


class FirstUseTests(unittest.TestCase):
    def setUp(self):
        self.preferences = SimpleNamespace(hidden=False, writes=[])
        self.preferences.GetBool = lambda key, default: self.preferences.hidden

        def set_bool(key, value):
            self.preferences.hidden = value
            self.preferences.writes.append((key, value))

        self.preferences.SetBool = set_bool
        self.app = ModuleType("FreeCAD")
        self.app.ActiveDocument = object()
        self.app.addDocumentObserver = lambda observer: None
        self.app.removeDocumentObserver = lambda observer: None
        self.app.ParamGet = lambda path: self.preferences
        self.gui = ModuleType("FreeCADGui")
        self.gui.Selection = SimpleNamespace(
            addObserver=lambda observer: None,
            removeObserver=lambda observer: None,
        )
        self.gui.runCommand = lambda name: self.commands.append(name)
        self.commands = []
        self.selected = None
        self.gui_module = SimpleNamespace(
            QWidget=Widget,
            QVBoxLayout=Layout,
            QLabel=Widget,
            QPushButton=Widget,
            QCheckBox=Widget,
        )
        self.commands_module = ModuleType("freecad.leatherworking.commands")
        self.commands_module._selected_pattern_source = lambda gui: self.selected
        modules = {
            "FreeCAD": self.app,
            "FreeCADGui": self.gui,
            "PySide": SimpleNamespace(QtGui=self.gui_module),
            "freecad.leatherworking.commands": self.commands_module,
        }
        self.module_patch = patch.dict(sys.modules, modules)
        self.module_patch.start()
        sys.modules.pop("freecad.leatherworking.first_use", None)
        self.first_use = importlib.import_module("freecad.leatherworking.first_use")

    def tearDown(self):
        sys.modules.pop("freecad.leatherworking.first_use", None)
        self.module_patch.stop()

    def test_controller_shows_a_modeless_form_without_using_task_panel(self):
        controller = self.first_use.FirstUseGuideController()

        self.assertTrue(controller._guide.form.visible)
        self.assertEqual(
            controller._guide.message.text,
            "Create a sketch in Sketcher, or select one sketch or planar face in the model.",
        )
        self.assertFalse(controller._guide.create_button.enabled)
        self.assertFalse(hasattr(self.gui, "Control"))

    def test_hide_choice_persists_and_suppresses_guide_after_reopen(self):
        controller = self.first_use.FirstUseGuideController()
        guide = controller._guide
        guide.hide_checkbox.toggled.callback(True)

        self.assertFalse(guide.form.visible)
        self.assertEqual(self.preferences.writes, [("HideFirstUseGuide", True)])

        reopened = self.first_use.FirstUseGuideController()
        self.assertIsNone(reopened._guide)

    def test_create_pattern_revalidates_current_selection_and_runs_command(self):
        controller = self.first_use.FirstUseGuideController()
        guide = controller._guide
        self.selected = object()
        guide.refresh()
        self.assertTrue(guide.create_button.enabled)

        guide._create_pattern()

        self.assertEqual(self.commands, ["Leatherworking_CreatePattern"])
        self.assertFalse(guide.form.visible)

    def test_show_tutorial_command_clears_preference_and_reopens_guide(self):
        controller = self.first_use.FirstUseGuideController()
        old_guide = controller._guide
        old_guide.hide_checkbox.toggled.callback(True)
        workbench = SimpleNamespace(_first_use_controller=controller)
        command = self.first_use.ShowFirstUseGuideCommand(workbench)

        self.assertTrue(command.IsActive())
        self.assertEqual(command.GetResources()["MenuText"], "Show Tutorial")
        command.Activated()

        self.assertFalse(self.preferences.hidden)
        self.assertIsNot(controller._guide, old_guide)
        self.assertTrue(controller._guide.form.visible)


if __name__ == "__main__":
    unittest.main()
