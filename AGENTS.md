# Working on this project

Take one task ID at a time from [TASKS.md](./docs/TASKS.md). Read its prerequisites and the relevant acceptance case in [REQUIREMENTS.md](./docs/REQUIREMENTS.md). Do not implement the next task or add placeholder commands that look functional.

- Use `freecad/leatherworking/core/` for code that runs in ordinary Python. Keep `FreeCAD`, `FreeCADGui`, `Part`, `Sketcher`, and Qt out of it and out of the add-on's package initializer. Put host adapters beside `core/`, not inside it. Keep GUI commands thin. The lowercase `freecad` directory is FreeCAD's shared namespace; do not add an `__init__.py` at that level.
- Keep cut patterns authoritative in piece-local XY, with millimetres as the physical unit. Keep pattern data, assembly placements, and page coordinates separate. Preview transforms must never feed back into pattern geometry or influence print scale.
- Add the smallest API needed for the assigned task. Use typed inputs and explicit errors for invalid data; report errors at the UI boundary instead of hiding them. Prefer FreeCAD's geometry kernel for CAD validation and booleans. Do not build a second CAD kernel in the core.
- Run `python -B -m unittest discover -s tests -v`. Add focused tests for new behavior with known numerical results or observable errors. Test doubles are for the add-on's wiring, not for asserting how the FreeCAD geometry kernel, GUI, or PDF backend behaves.
- If FreeCAD cannot run here, implement host code only against documented or source-verified APIs for the target release. Report what passed locally and what must still be verified in FreeCAD. Leave any FreeCAD acceptance gate open until someone runs the named check in the real host.
- Update the relevant task status and evidence in your handoff. Do not represent a scaffold, mock test, or unchecked PDF as a working feature.
