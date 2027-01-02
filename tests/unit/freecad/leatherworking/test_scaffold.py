import importlib
import subprocess
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[4]


class ScaffoldTests(unittest.TestCase):
    def test_core_imports_without_host_modules(self):
        subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                f"import sys, types; "
                f"sys.modules.update(dict.fromkeys("
                f"('FreeCAD', 'FreeCADGui', 'Part', 'Sketcher', "
                f"'PySide', 'PySide2', 'PySide6'))); "
                f"namespace = types.ModuleType('freecad'); "
                f"namespace.__path__ = [{str(ROOT / 'freecad')!r}]; "
                f"sys.modules['freecad'] = namespace; "
                f"import freecad.leatherworking.core",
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
        selected = []
        chosen = []
        created = object()
        source = SimpleNamespace(Document=None, TypeId="Part::Feature", Shape=object())
        pattern_module = ModuleType("freecad.leatherworking.pattern_feature")
        factory_calls = []

        def create_definition(doc, pattern_source, subname=None):
            factory_calls.append((doc, pattern_source, subname))
            return created

        pattern_module.create_pattern_definition = create_definition
        mark_module = ModuleType("freecad.leatherworking.pattern_marks")
        pattern_definition_type = type("PatternDefinition", (), {})
        supported_pattern = pattern_definition_type()

        def find_sketch_parent(sketch):
            if getattr(sketch, "AttachmentSupport", None) is supported_pattern:
                return supported_pattern
            raise ValueError("sketch is not attached to a pattern")

        mark_module.stitch_sketch_parent = find_sketch_parent
        first_use_module = ModuleType("freecad.leatherworking.first_use")

        class ShowTutorialCommand:
            def __init__(self, workbench):
                self.workbench = workbench

            def GetResources(self):
                return {"MenuText": "Show Tutorial"}

        first_use_module.ShowFirstUseGuideCommand = ShowTutorialCommand

        class Workbench:
            def appendMenu(self, title, command_ids):
                menus[title] = command_ids

        app = ModuleType("FreeCAD")
        app.Qt = SimpleNamespace(translate=lambda context, text: text)
        app.Console = SimpleNamespace(PrintMessage=messages.append)
        app.Console.PrintError = messages.append
        app.ActiveDocument = None
        gui = ModuleType("FreeCADGui")
        gui.Workbench = Workbench
        gui.addWorkbench = workbenches.append
        gui.addCommand = commands.__setitem__
        gui.Selection = SimpleNamespace(
            getSelectionEx=lambda: selected,
            clearSelection=selected.clear,
            addSelection=chosen.append,
        )

        with patch.dict(
            sys.modules,
            {
                "FreeCAD": app,
                "FreeCADGui": gui,
                "freecad.leatherworking.pattern_feature": pattern_module,
                "freecad.leatherworking.pattern_marks": mark_module,
                "freecad.leatherworking.first_use": first_use_module,
            },
        ):
            importlib.import_module("freecad.leatherworking.init_gui")
            (workbench,) = workbenches
            self.assertEqual(type(workbench).__name__, classname)
            self.assertEqual(Path(workbench.Icon), icon)
            self.assertTrue(icon.is_file())
            workbench.Initialize()
            menu_ids = menus["Leatherworking"]
            create_id, *middle_ids, command_id = menu_ids
            h2_ids = middle_ids[:-1]
            show_tutorial_id = middle_ids[-1]
            self.assertEqual(
                h2_ids,
                [
                    "Leatherworking_AddStitchRow",
                    "Leatherworking_AddFoldLine",
                    "Leatherworking_AddAlignmentMark",
                    "Leatherworking_EditPatternMark",
                ],
            )
            self.assertEqual(commands[h2_ids[0]].GetResources()["MenuText"], "Add Stitch row")
            self.assertEqual(commands[h2_ids[1]].GetResources()["MenuText"], "Add Fold line")
            self.assertEqual(commands[h2_ids[2]].GetResources()["MenuText"], "Add Alignment mark")
            self.assertEqual(commands[h2_ids[3]].GetResources()["MenuText"], "Edit Pattern Mark")
            self.assertEqual(commands[show_tutorial_id].GetResources()["MenuText"], "Show Tutorial")
            app.ActiveDocument = SimpleNamespace(Name="doc")
            supported_pattern.Document = app.ActiveDocument
            sketch = SimpleNamespace(
                Document=app.ActiveDocument,
                TypeId="Sketcher::SketchObject",
                AttachmentSupport=supported_pattern,
            )
            selected.append(SimpleNamespace(Object=sketch, SubElementNames=[]))
            self.assertTrue(commands[h2_ids[0]].IsActive())
            selected.clear()
            unsupported_sketch = SimpleNamespace(
                Document=app.ActiveDocument,
                TypeId="Sketcher::SketchObject",
                AttachmentSupport=None,
            )
            selected.append(SimpleNamespace(Object=unsupported_sketch, SubElementNames=[]))
            self.assertFalse(commands[h2_ids[0]].IsActive())
            selected.clear()
            create_command = commands[create_id]
            self.assertEqual(create_command.GetResources()["MenuText"], "Create Pattern")
            self.assertFalse(create_command.IsActive())
            app.ActiveDocument = object()
            self.assertFalse(create_command.IsActive())
            source.Document = app.ActiveDocument
            selected.append(SimpleNamespace(Object=source, SubElementNames=[]))
            self.assertTrue(create_command.IsActive())
            create_command.Activated()
            self.assertEqual(factory_calls, [(app.ActiveDocument, source, None)])
            self.assertEqual(chosen, [created])
            selected.append(SimpleNamespace(Object=source, SubElementNames=["Face2"]))
            create_command.Activated()
            self.assertEqual(factory_calls[-1], (app.ActiveDocument, source, "Face2"))

            selected.clear()
            sketch = SimpleNamespace(
                Document=app.ActiveDocument,
                TypeId="Sketcher::SketchObject",
                Shape=object(),
            )
            selected.append(SimpleNamespace(Object=sketch, SubElementNames=["Edge3"]))
            self.assertTrue(create_command.IsActive())
            create_command.Activated()
            self.assertEqual(factory_calls[-1], (app.ActiveDocument, sketch, None))

            app.ActiveDocument = object()
            self.assertFalse(create_command.IsActive())
            calls_before_stale_activation = len(factory_calls)
            create_command.Activated()
            self.assertEqual(len(factory_calls), calls_before_stale_activation)

            command = commands[command_id]
            self.assertEqual(command.GetResources()["MenuText"], "Installation status")
            command.Activated()
            self.assertIn("workbench loaded", "".join(messages))
