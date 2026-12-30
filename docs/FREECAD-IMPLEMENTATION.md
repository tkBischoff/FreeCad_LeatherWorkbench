# FreeCAD leatherworking workbench: technical research

Research date: 2026-12-30. This is a proposed design based on documentation and source inspection. The [development scaffold](../README.md) has not been run in FreeCAD. See the [product requirements](./REQUIREMENTS.md) for scope and the [implementation backlog](./TASKS.md) for local and host work.

## Building an external workbench

- **Use the official [FreeCAD Addon Template](https://github.com/FreeCAD/Addon-Template)** and the [modern namespaced layout](https://www.freecad.org/dev/academy/topics/layout/). Put Python in `freecad/leatherworking/`; use `init_gui.py` for workbench registration and optional `init.py` for application-only startup work. Older examples put `Init.py` and `InitGui.py` at the add-on root; FreeCAD still supports that format, but it is not the recommended starting point.
- **Register commands and the workbench with FreeCAD's GUI.** Follow the [workbench creation guide](https://wiki.freecad.org/Workbench_creation): `Gui.addWorkbench`, `Gui.addCommand`, and `Initialize()` to populate the menu/toolbar. Commands expose `GetResources()` and `Activated()`, with `IsActive()` for selection and document preconditions. Start with **Create Pattern**, **Add Stitch Path**, **Add Fold**, **Pair Seam**, **Preview Assembly**, and **Export Pattern PDF**. Keep modeling and page layout out of command callbacks so they can be tested independently.
- **Install locally before publishing.** Place the repository under the user `Mod` directory (use `App.getUserAppDataDir()` in the FreeCAD console to locate the application data directory) and restart. For distribution, add the documented [root `package.xml`](https://www.freecad.org/dev/academy/topics/manifest/), icon, README and license; follow the [Addon Manager indexing process](https://www.freecad.org/dev/academy/guides/indexed/). Avoid external runtime packages for the prototype; the [dependency rules](https://www.freecad.org/dev/academy/topics/dependency/) matter for wider distribution.
- **Pick a tested host before setting minimum versions.** The [official download page](https://www.freecad.org/download/) listed FreeCAD 26.3 when checked. Use that Windows build for the first spike; record its FreeCAD, Python and Qt binding versions. Do not claim compatibility with other builds or operating systems until tested.

## Keep the flat pattern authoritative

| Document element | Proposed implementation |
|---|---|
| Pattern piece | Use a [scripted feature](https://wiki.freecad.org/Scripted_objects) with links to [Sketcher](https://wiki.freecad.org/Sketcher_scripting) or other planar sources. Derive and validate planar Part wires in piece-local coordinates. Keep cut loops, stitch rows, folds, and marks separate. Use serializable FreeCAD properties for document state; derived geometry is recomputable. |
| Seam span | Store a named span on an explicit seam or stitch path, with travel direction and endpoint policy. Prefer dedicated source geometry and path IDs to treating generated `EdgeN` indices as permanent IDs. When editing makes a selection ambiguous, ask for re-selection rather than guessing. Prototype this with sketches whose topology changes. |
| Assembly instance | Link back to a pattern piece and store placement, face orientation and fold angles separately. Use FreeCAD placements/transforms; evaluate `App::Link` for repeated rigid pieces, but do not require it for independently folded instances. |
| Assembly preview | Derive faces or sub-panels from the flat pieces. Straight seam mating can align start/end/tangent frames, with a chosen face or dihedral angle. Straight folds apply rigid transforms to regions and their marks. Constrain a tree from an anchored panel first; use additional joins to check closure and report inconsistent constraints, rather than silently moving already constrained panels. Overlap seams use face normals and offset placement rather than pretending they are edge hinges. |

Use the document dependency graph for recompute: sources -> pattern definitions -> assembly previews; PDF consumes pattern definitions, never a projection of the 3D assembly. Keep generated views and UI objects reconstructible. Wrap user edits in document transactions so undo works. Scripted feature behavior requires the add-on's Python code on the machine that reopens the file; a PDF should remain portable without it.

**3D scope:** FreeCAD supplies placements and geometry, not an automatic leather stitching solver. A geometric mock-up can answer which edges join, which face is out, and whether stitch marks and folds line up. It will not predict springback, compression across a stack, drape, or where a curved gusset stretches. Use a sewn sample before trusting fit.

## PDF: own the tiled layout

| Candidate | Evidence and recommendation |
|---|---|
| TechDraw | FreeCAD 26.3 source exposes [`TechDrawGui.exportPageAsPdf(page, path)`](https://github.com/FreeCAD/FreeCAD/blob/26.3/src/Mod/TechDraw/Gui/AppTechDrawGuiPy.cpp). A [drawing template](https://wiki.freecad.org/TechDraw_Templates) provides the page format; set the [view scale](https://wiki.freecad.org/TechDraw_View) explicitly to 1:1. This is a useful single-page proof or technical-drawing option. The API takes one page, and [Print All](https://wiki.freecad.org/TechDraw_PrintAll) prints pages that already exist; neither establishes automatic pattern tiling. |
| Qt PDF writer (recommended for the product) | [`QPdfWriter`](https://doc.qt.io/qtforpython-6/PySide6/QtGui/QPdfWriter.html) accepts `QPainter` drawing commands and supports multiple pages through `newPage()`. Render vector paths and text from a shared layout expressed in millimetres. Verify the writer and page layout APIs are exposed by the Qt binding shipped with the target FreeCAD build before committing to this route. |
| Viewer-side tiling | [Acrobat's Poster mode](https://helpx.adobe.com/acrobat/desktop/print-documents/booklets-posters-banners/posters-banners.html) illustrates tile scale, overlap, cut marks and labels. It is an optional way to print a future large-format PDF, not a dependency for the workbench's already tiled A4/Letter files. |

**Layout rules:** Set physical page dimensions (A4: 210 x 297 mm; US Letter: 215.9 x 279.4 mm). Compute the usable tile area from the page margins and space reserved for marks; choose a consistent tile origin and advance by usable width/height minus overlap. Clip geometry to that area and draw assembly guides outside the cut geometry as appropriate. Transform millimetres to paint-device coordinates once using the documented resolution; check the resulting PDF against `72 / 25.4` points per mm. Include a calibration square and label the output **Print Actual Size / 100%; do not use Fit or Poster on this tiled PDF**. Set a conservative margin and allow changes for printers with different unprintable areas.

## Recommended implementation order

1. **Risk spike:** Scaffold the add-on and load it in Windows FreeCAD. With one pattern built from a sketch, save/reopen and edit a dimension; check that a seam reference either survives correctly or reports loss. Export a vector page and a two-tile PDF with a known-size square; inspect the PDF and print both on a home printer.
2. **End-to-end slice:** Build the wallet pocket workflow (outline, stitch path, repeatable marks, stacked preview, print). Verify undo, reopen, PDF scale, and unsupported input handling.
3. **Assembly slice:** Build the folded pouch workflow. Show seam direction, anchors, residual gaps and stitch pairing; prove 3D edits cannot change flat dimensions or print coordinates.
4. **Release preparation:** Test a clean install from a separate profile, test recovery from unsupported geometry and missing references, supply the two sample designs, and package for Addon Manager. Keep geometry and tile-layout tests separate from installed-FreeCAD integration checks; see [FreeCAD's testing entry points](https://wiki.freecad.org/Testing).
