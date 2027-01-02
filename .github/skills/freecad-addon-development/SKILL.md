---
name: freecad-addon-development
description: Build, review, install, and test FreeCAD Python workbenches and add-ons. Use for GUI commands, macros, scripted parametric features, Part or Sketcher geometry, file import/export handlers, task panels, preferences, and Addon Manager packaging or discovery issues.
---

# Develop a FreeCAD extension

Start with the user action and expected result, not a workbench template. Identify the target FreeCAD release, OS, whether the GUI is available, and whether the result must survive saving and reopening a document. Inspect the existing add-on before choosing a layout. The release examples below target **26.3**, not every FreeCAD build.

## Choose the smallest integration

| User need | Start here |
|---|---|
| Repeat an operation on demand | A `.FCMacro` launched from the Macros dialog; no startup registration needed. |
| Add a button to an existing workbench | A GUI command and a workbench manipulator; do not create a new workbench just to host the button. |
| Provide a family of related interactive tools | A workbench with namespaced command IDs, menus and optionally toolbars. |
| Keep editable, recomputable design data | A scripted document object; the workbench is only one possible UI for creating it. |
| Open, insert or export a file format | App-level file type registration and a handler module; keep it usable without the GUI if the format permits. |
| Configure behavior or distribute a look | A preference page for user-editable settings; a preference pack for distributable settings or themes. |
| Distribute dependencies or CAM resources | Check the [content type guide](https://www.freecad.org/dev/academy/topics/types/); a bundle or data-only extension need not register any workbench. Verify the consuming workbench supports the content type in the target release. |

See the [API field guide](references/api-guide.md) for entry points, official examples, and checks for each path. For an unfamiliar API, find a call site in the **target release**, check its Python signature and lifecycle, then exercise the smallest observable behavior in that host. Do not assume an API on `main`, in another workbench, or in a stub is available.

## Build one vertical slice

1. Record an oracle before implementation or tests: setup, user action, expected value/error (with units and tolerance), and where it can be checked. Example: with an empty document, create a 10 x 20 x 3 mm solid; expect volume 600 mm³ within 0.001 mm³ after recompute **and after reopening** (FreeCAD). With no document, expect the command disabled (GUI).
2. For a new Python add-on, use the [official template](https://github.com/FreeCAD/Addon-Template) or its [modern layout](https://www.freecad.org/dev/academy/topics/layout/): root `package.xml`, then `freecad/<unique_package>/__init__.py`. Leave the shared `freecad` directory without an `__init__.py`. Use optional `init.py` for application registration and `init_gui.py` for GUI registration. Do not add duplicate legacy entry points; do not migrate a working legacy add-on just to add a command.
3. Keep package initialization cheap and independent of the GUI. Put CAD operations in host adapters; keep host-independent calculations importable by ordinary Python. Put document state in typed properties, not widgets or module globals. Resolve icons and UI files from the installed package, not the working directory. Match filename case on Linux.
4. Implement one real operation. For a workbench, register the workbench at GUI startup; register its commands and attach them to menus/toolbars in `Initialize()` on first activation. Use `IsActive()` for document or selection prerequisites and revalidate inputs on execution. Keep command IDs stable and distinct from translated labels.

## Make new document objects visible

For every new `Part::FeaturePython` type that should appear in the model tree and viewport, initialize its view provider when creating the object. After assigning the model proxy and shape, set `obj.ViewObject.Proxy = 0` to request FreeCAD's standard Part view provider, then apply the intended line/point colors, widths, draw style and visibility. If the object needs custom tree or display behavior, attach a real view-provider proxy instead of the standard one.

Make the view setup survive document restore. Reinitialize it from the document-object restore callback when needed, and keep the view-provider class at an importable stable module path. Guard view-provider access in code that can also run under `FreeCADCmd`, where `ViewObject` may be unavailable.

Verify a visible object in the real GUI: after creation, its tree entry is enabled, its visibility checkbox toggles the expected shape, and its styling remains legible. Save and reopen the document and repeat those checks. A valid `Shape` alone does not prove that the view provider was initialized.

**Example: a read-only command that reports the active document's object count.** This is the GUI entry module only; it assumes the modern package above. In the workbench manifest entry, use `CountWorkbench` for `classname` and the actual package directory for `subdirectory`. Supply a packaged icon when distributing.

```python
import FreeCAD as App
import FreeCADGui as Gui


class CountObjects:
    def GetResources(self):
        return {"MenuText": "Count objects", "ToolTip": "Report the document object count"}

    def IsActive(self):
        return App.ActiveDocument is not None

    def Activated(self):
        doc = App.ActiveDocument
        if doc is None:
            App.Console.PrintError("Open a document before counting objects.\n")
            return
        App.Console.PrintMessage(f"{len(doc.Objects)} objects\n")


class CountWorkbench(Gui.Workbench):
    MenuText = "Document tools"
    ToolTip = "Inspect the active document"

    def Initialize(self):
        Gui.addCommand("DocTools_CountObjects", CountObjects())
        self.appendMenu(self.MenuText, ["DocTools_CountObjects"])


Gui.addWorkbench(CountWorkbench())
```

## Install, verify, and hand off

- **Local:** test independent calculations and explicit errors. Check manifest class, case-sensitive paths and packaged resources. Doubles can verify Python wiring, not discovery, topology, persistence, Qt rendering, or print scale.
- **Host:** for a namespaced add-on, obtain `App.getUserAppDataDir()` from the target FreeCAD console, close FreeCAD, and put the entire add-on directly under its `Mod` directory in a test profile. Restart normally; do not import the module by hand. For the example: select **Document tools**, verify **Count objects** is disabled with no document, create an empty document, run it and expect `0 objects` in Report view. Switch workbenches twice; expect one menu entry. For a macro, use the user macro directory and Macros dialog instead.
- **If discovery fails:** capture the startup log/Report view first. Check for a nested extraction directory, disabled add-on, incompatible manifest constraints, mismatched case, and imports that require unavailable dependencies. Distinguish failure to list a workbench (startup) from failure to populate its menu (first activation).
- **Release:** validate the [manifest](https://www.freecad.org/dev/academy/topics/manifest/) for the chosen content type, include real maintainer and license information, package resources, and try installing the actual distribution in a clean profile. Indexing is a [separate publishing step](https://www.freecad.org/dev/academy/guides/indexed/), not a prerequisite for a local install.
- Report the files changed, APIs and release consulted, tests actually run, host build/OS and remaining checks. If FreeCAD is unavailable, give the exact host acceptance procedure and mark it **unverified**. Never infer Windows/Linux compatibility solely from a successful Python import.
