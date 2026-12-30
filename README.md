# Leatherworking workbench for FreeCAD

The Python core is implemented and tested locally; the FreeCAD add-on is still a development scaffold, not yet a pattern editor. The first target is FreeCAD 26.3 on Windows. The layout and entry points follow the [FreeCAD Addon Academy](https://www.freecad.org/dev/academy/topics/layout/) and the [26.3 GUI loader](https://github.com/FreeCAD/FreeCAD/blob/26.3/src/Gui/FreeCADGuiInit.py). The [real FreeCAD loader smoke test](./docs/TASKS.md#h0-test-oracle-real-freecad-loader-smoke-test) remains open.

## Develop without FreeCAD

Run from the project root using regular Python; no installation or third-party packages are needed:

```powershell
python -B -m unittest discover -s tests -v
```

The local suite checks that the core can be imported without host modules and that the GUI entry point registers the manifest's workbench and an executable menu command against a minimal test double. It does **not** prove FreeCAD discovers or activates the add-on. Do not install FreeCAD, Qt or replacement CAD libraries on this machine as part of a task.

## Smoke test on a machine with FreeCAD

1. In FreeCAD's Python console, run `App.getUserAppDataDir()` to locate the user data directory. Exit FreeCAD, then place the whole project folder directly under its `Mod` directory (create `Mod` if needed). The same add-on folder should contain both `package.xml` and the `freecad` directory. Do not copy just the Python package.
2. Restart FreeCAD. Open **View > Panels > Report view**. Select **Leatherworking** in the workbench selector and check that its icon and menu appear. Choose **Leatherworking > Installation status**. The report should say `Leatherworking scaffold loaded. Pattern tools are not implemented yet.` This should work without an open document.
3. Switch to another workbench and back. Check that the command remains available without duplicate menu entries or startup errors. Record the FreeCAD build, Python and Qt binding versions. If discovery fails, record the startup report before attempting imports manually; a forced import is not a loader smoke test.

The manifest is for local development. Do not submit to Addon Manager until the publishing checklist in the backlog is complete.

## Project documents

- [FreeCAD add-on development agent skill](./.github/skills/freecad-addon-development/SKILL.md) - reusable guidance for building and checking FreeCAD extensions. In a skills-enabled Copilot chat, invoke `/freecad-addon-development` or describe the FreeCAD task. To reuse it in another repository, copy the entire skill directory under `.github/skills/`; it is agent tooling, not a FreeCAD `Mod` installation.
- [Requirements and acceptance examples](./docs/REQUIREMENTS.md)
- [Ordered implementation backlog](./docs/TASKS.md)
- [Workbench interface implementation plan](./docs/INTERFACE-PLAN.md)
- [FreeCAD implementation research](./docs/FREECAD-IMPLEMENTATION.md)
- [Comparable tools](./docs/COMPARABLE-TOOLS.md)
