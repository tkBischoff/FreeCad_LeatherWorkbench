---
name: freecadcmd-testing
description: Run and verify FreeCAD document and geometry operations from scripted macros with FreeCADCmd, including repeatable profiles, assertions, logs, and clear GUI acceptance boundaries.
---

# Test FreeCAD operations with FreeCADCmd

Use this skill when an operation needs the real FreeCAD application, document model, or geometry kernel, but does not need interactive GUI behavior. `FreeCADCmd` runs a macro in FreeCAD's embedded Python and is suitable for checking recompute, shape properties, document transactions, save/reopen, and other scripted host operations.

## Set the acceptance oracle first

Before writing a macro, record:

- the document and geometry setup, with dimensions and units;
- the operation to run;
- expected values or errors, including numerical tolerances;
- what to inspect before and after recompute, save/reopen, or undo;
- which checks need the GUI and therefore remain open.

Use real FreeCAD objects and `Part` geometry for kernel behavior. A mock may check add-on wiring, but cannot establish shape validity, topology, persistence, or kernel results.

## Locate and identify the target host

Use the executable for the intended build. Common names are `FreeCADCmd` and `freecadcmd`; on Windows the executable may be `FreeCADCmd.exe`. Check the actual version before interpreting results:

```sh
FreeCADCmd -v
```

Pass a `.FCMacro` file as an input document:

```sh
FreeCADCmd /absolute/path/to/check.FCMacro
```

FreeCAD's startup options support `--user-cfg` and `--system-cfg`. For isolated checks, point these at temporary configuration files so the run does not depend on a developer profile. Use `--log-file /absolute/path/to/freecad.log` when a persistent startup log is useful. Confirm these options with the installed build's `FreeCADCmd --help` because launchers and packaging can vary.

## Make each macro a check, not a demo

Keep the setup small and deterministic. Create a fresh document, use explicitly named objects, recompute at the point the operation requires it, and assert observable results. For geometry, check values such as wire count, area, volume, bounding box, validity, or distance with declared tolerances. For persistence, save to a temporary `.FCStd`, close the document, reopen it, recompute, and check the same properties again.

Example macro structure:

```python
import FreeCAD as App

doc = App.newDocument("FreeCADCmdCheck")
try:
    box = doc.addObject("Part::Box", "Box")
    box.Length = 10
    box.Width = 20
    box.Height = 3
    doc.recompute()

    expected_volume = 600.0
    actual_volume = box.Shape.Volume
    assert box.Shape.isValid(), "box shape is invalid"
    assert abs(actual_volume - expected_volume) <= 0.001, (
        f"volume {actual_volume} mm^3, expected {expected_volume} mm^3"
    )
    print(f"PASS volume_mm3={actual_volume:.6f}")
finally:
    App.closeDocument(doc.Name)
```

For project operations, import the add-on through the target installation's module path and call the same host adapter used by the command. Do not copy its implementation into the macro. Keep test output explicit: print a `PASS` line only after all assertions for that case pass, and include units in numerical output.

## Capture failures reliably

Run the command from a shell or automation runner and preserve both stdout and stderr. Treat a Python traceback, missing expected `PASS` marker, or failed assertion as a failed operation even if the launcher returns an unexpected status. The macro should raise on failed checks; do not catch and suppress exceptions. Record the FreeCAD version, command, macro path, profile/configuration paths, log path, and complete result in the task handoff.

For repeated runs, use a unique temporary directory for the macro's saved documents, logs, and configuration. Remove only that run's temporary files after collecting the result. Avoid opening a developer's real project file for destructive operations.

## Keep command-line and GUI evidence distinct

`FreeCADCmd` can verify scripted document and kernel operations. It cannot establish command enablement, selection behavior, viewport appearance, Tasks panel behavior, Qt dialogs, menu registration, interactive cancellation, or print legibility. Use the GUI for those checks and leave the corresponding acceptance gate open until a person runs them in the target host.

When FreeCAD is unavailable, state that the host operation was not run. Ordinary-Python tests may still cover pure logic and command wiring, but do not describe them as FreeCAD kernel or document acceptance.
