# Leatherworking workbench for FreeCAD

The Python core is implemented and tested locally; the FreeCAD add-on is still a development scaffold, not yet a pattern editor. The first host check targets FreeCAD 26.3 on Linux. The layout and entry points follow the [FreeCAD Addon Academy](https://www.freecad.org/dev/academy/topics/layout/) and the [26.3 GUI loader](https://github.com/FreeCAD/FreeCAD/blob/26.3/src/Gui/FreeCADGuiInit.py). The [real FreeCAD loader smoke test](./docs/TASKS.md#h0-test-oracle-real-freecad-loader-smoke-test) remains open.

## Develop without FreeCAD

Run the unit suite from the project root using regular Python; no runtime installation is needed:

```powershell
python -B -m unittest discover -s tests -v
```

The local suite checks that the core can be imported without host modules and that the GUI entry point registers the manifest's workbench and an executable menu command against a minimal test double. It does **not** prove FreeCAD discovers or activates the add-on. Do not install FreeCAD, Qt or replacement CAD libraries on this machine as part of a task.

### Pre-commit checks

Install the pinned hook runner and enable the Git hook:

```bash
python -m pip install -r requirements-dev.txt
pre-commit install
```

Commits run Ruff lint and format checks, metadata checks, and the complete unittest suite. These hooks report issues without rewriting files. To run the same checks across the whole repository:

```bash
pre-commit run --all-files
```

## Smoke test on Linux with FreeCAD

1. Use a fresh temporary Linux user profile for this check. For a native package or AppImage, create temporary config/data directories and launch FreeCAD with `XDG_CONFIG_HOME` and `XDG_DATA_HOME` set to them (replace `freecad` with the executable name for your install): `XDG_CONFIG_HOME=/tmp/leather-h0/config XDG_DATA_HOME=/tmp/leather-h0/data freecad`. Reuse those same directories for both launches. A fresh Linux user account also works. For Flatpak, use a fresh account/profile visible inside the sandbox. Keep the profile location and install method in the results.
2. Start FreeCAD and, in its Python console, run `App.getUserAppDataDir()` to locate the user data directory as seen by FreeCAD. Exit the GUI. Place the whole project folder directly under that returned directory's `Mod` directory (create `Mod` if needed). The same add-on folder must contain both `package.xml` and the `freecad` directory. Do not copy just the Python package. For sandboxed installs, copy the folder to a path FreeCAD can access inside the sandbox.
3. Restart FreeCAD normally with the same profile and no open document. Open **View > Panels > Report view**. Confirm that **Leatherworking** appears once with its icon in the workbench selector. Activate it, confirm the Leatherworking menu and **Installation status** action, and run the action. The report should say `Leatherworking workbench loaded. Pattern creation is available; other tools remain in development.`
4. Switch to another workbench and back. Confirm that the command remains available once, with no duplicate menu entries or loader errors. Record the FreeCAD version/build, OS and installation type, Python version, Qt version and binding version. In the FreeCAD Python console, check that the shipped binding exposes `QPdfWriter.setPageSize`, `QPdfWriter.setPageLayout` and `QPdfWriter.newPage` (and the page-size/layout classes used by those setters). Record the exact API names checked and their availability; this does not verify PDF output.

If discovery fails, save the startup report before attempting imports manually; a forced import is not a loader smoke test. Do not install replacement Qt or CAD libraries to make the check pass.

The manifest is for local development. Do not submit to Addon Manager until the publishing checklist in the backlog is complete.

## Project documents

- [FreeCAD add-on development agent skill](./.github/skills/freecad-addon-development/SKILL.md) - reusable guidance for building and checking FreeCAD extensions. In a skills-enabled Copilot chat, invoke `/freecad-addon-development` or describe the FreeCAD task. To reuse it in another repository, copy the entire skill directory under `.github/skills/`; it is agent tooling, not a FreeCAD `Mod` installation.
- [Requirements and acceptance examples](./docs/REQUIREMENTS.md)
- [Ordered implementation backlog](./docs/TASKS.md)
- [Workbench interface implementation plan](./docs/INTERFACE-PLAN.md)
- [FreeCAD implementation research](./docs/FREECAD-IMPLEMENTATION.md)
- [Comparable tools](./docs/COMPARABLE-TOOLS.md)
