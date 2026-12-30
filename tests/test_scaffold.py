import importlib
from pathlib import Path
import subprocess
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[1]


class ScaffoldTests(unittest.TestCase):
    def test_core_imports_without_host_modules(self):
        subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                (
                    "import sys; "
                    "sys.modules.update(dict.fromkeys("
                    "('FreeCAD', 'FreeCADGui', 'Part', 'Sketcher', "
                    "'PySide', 'PySide2', 'PySide6'))); "
                    "import freecad.leatherworking.core"
                ),
            ],
            cwd=ROOT,
            check=True,
        )

    def test_entry_point_registers_manifest_workbench_and_visible_command(self):
        namespace = {"metadata": "https://wiki.freecad.org/Package_Metadata"}
        manifest = ElementTree.parse(ROOT / "package.xml")
        entry = manifest.find("metadata:content/metadata:workbench", namespace)
        self.assertIsNotNone(entry)
        classname = entry.findtext("metadata:classname", namespaces=namespace)
        addon_path = ROOT / entry.findtext("metadata:subdirectory", namespaces=namespace)
        icon = addon_path / entry.findtext("metadata:icon", namespaces=namespace)

        workbenches = []
        commands = {}
        menus = {}
        messages = []

        class Workbench:
            def appendMenu(self, title, command_ids):
                menus[title] = command_ids

        app = ModuleType("FreeCAD")
        app.Qt = SimpleNamespace(translate=lambda context, text: text)
        app.Console = SimpleNamespace(PrintMessage=messages.append)
        gui = ModuleType("FreeCADGui")
        gui.Workbench = Workbench
        gui.addWorkbench = workbenches.append
        gui.addCommand = commands.__setitem__

        with patch.dict(sys.modules, {"FreeCAD": app, "FreeCADGui": gui}):
            importlib.import_module("freecad.leatherworking.init_gui")
            (workbench,) = workbenches
            self.assertEqual(type(workbench).__name__, classname)
            self.assertEqual(Path(workbench.Icon), icon)
            self.assertTrue(icon.is_file())
            workbench.Initialize()
            (command_id,) = menus["Leatherworking"]
            command = commands[command_id]
            self.assertEqual(command.GetResources()["MenuText"], "Installation status")
            command.Activated()
            self.assertIn("scaffold loaded", "".join(messages))
