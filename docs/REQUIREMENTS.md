# FreeCAD leatherworking workbench: proposed requirements

These are proposed product requirements, not descriptions of features that already exist. The target user designs and hand-builds leather goods such as wallets, sleeves, and small bags.

## Core workflow

1. **Define pieces in 2D.** Draw a dimensioned FreeCAD sketch or use existing planar geometry. Create a named pattern piece from a closed cut outline with optional cutouts. Edit the source and recompute without redrawing the pattern.
2. **Add manufacturing marks.** Define stitch paths independently of cut lines, with an edge inset where appropriate. Set pitch, start/end treatment, and point or hole marks. Add fold lines, alignment marks, face orientation, piece labels and quantity. Mark optional glue zones on the face that receives adhesive. Keep cut, stitch, fold, glue, and annotation layers visually distinct in monochrome.
3. **Assemble pieces in 3D.** Create instances of pattern pieces, anchor one, and pair directed seam spans, place overlapping pieces against faces, or join flat faces with a glue joint. Preview the assembly, inspect seam correspondences and glue coverage, and adjust face orientation, fold angle or layer placement without changing the cut patterns.
4. **Print and build.** Select pieces and export a life-size vector PDF with paper size, margins, a scale check, and tile alignment guides. Print at Actual Size / 100%, measure the scale check, and tape the sheets where necessary.

## MVP scope and rules

| Area | Required behavior |
|---|---|
| Geometry | At least straight segments and circular arcs. Require planar, closed, non-self-intersecting cut loops; reject malformed outlines and invalid offsets with a message naming the piece. Support one exterior loop and optional interior cutouts. Keep millimetres as the internal physical unit regardless of display preference. |
| Leather-specific marks | Distinguish the cut boundary, stitch centerline, and individual punch marks or cut holes. Allow independent stitch rows on a piece, including paths not derived from the cut outline. Provide piece name, quantity, face indicator, and visible orientation or registration marks. |
| Glue zones | Define an optional adhesive area from a closed planar sketch region and assign it to the grain or flesh face. Keep it independent of stitch paths. When enabled in the PDF, show it with a light hatch labeled `GLUE` that leaves punch marks legible; allow hiding it for a cutting-only print. |
| Editable references | Store the source geometry, piece definition, assembly instances, seams and folds in the `.FCStd` document. A repeated piece is one pattern definition with multiple instances. A mirrored cut must be labeled as such; export must not silently swap handedness or grain/flesh face. |
| Seam definition | Pair two named, directed spans of stitch paths or explicit seam paths, not necessarily whole cut edges. Allow reversing correspondence, selecting anchor endpoints, and inspecting paired marks in 3D. Store assembly type (at least edge join or overlapping stack); distinguish it from stitch count and thickness. |
| Glue joints | Join a glue zone to a mating flat face or to a zone on that face, without requiring a stitched seam. Use a reference point and direction on each side to fix in-plane translation and rotation. Highlight the actual overlap in 3D and flag adhesive outside the intended mating area, including over cutouts. Keep the glue joint separate from the printable zone and leave the flat pattern unchanged. |
| Stitch matching | Use distance along the seam path, not curve parameter. For paired paths, show both lengths and use a shared stitch count and explicit endpoint policy in compatible cases. Compare stitch paths rather than raw cut perimeters. Flag length mismatch, missing spans, incompatible manual patterns, or accidental reversal; do not silently stretch a pattern or add/delete marks. |
| 3D preview | Start with placed flat panels, face-to-face layering, and manually defined straight folds; split previews into rigid regions at folds, keeping each region's geometry unchanged. Allow manual adjustment plus seam alignment for supported straight spans with a chosen dihedral angle. Show the inside/outside face, piece identity, seam correspondence, and gaps. Curved spans may be inspected on manually placed panels but do not imply a curved-seam solver. |
| Thickness | Let a piece carry material thickness and use it to inspect stack spacing where supported. Treat geometry as a thin neutral surface for the first fold preview; do not advertise thickness compensation, bend allowance, or collision-free fit. |
| Output | Export chosen flat patterns as a vector PDF at 1:1, on A4 and US Letter. Tile oversized patterns with overlap, trim guides, registration marks and tile/page IDs. Include a dimensioned 100 x 100 mm scale check, print instructions, labels and a line legend. Respect margins; do not auto-fit or silently clip. Export one tile set per piece initially; nesting is not required. |

### Deliberately out of scope initially

The [post-MVP flexible assembly plan](./FLEXIBLE-ASSEMBLY.md) describes a separate proposed preview in which every stitched or bonded panel can bend. It does not change the initial rigid-preview acceptance criteria.

- Cloth-style drape, contact/collision solving, detailed leather stretch or stiffness modeling, curved gusset fitting, inverse pattern flattening, and production bend allowance.
- Curved glue joints and simulation of bond strength, adhesive squeeze-out, or how the leather conforms under pressure.
- Automatic nesting on irregular hides, defect maps, BOM/costing, and cutter/CAM integration. SVG/DXF, large-format PDF, skiving zones and hardware libraries are good follow-ups, not prerequisites unless physical prototype feedback changes the scope.

## Suggested acceptance cases

- **Wallet pocket:** Create a rounded pocket with a stitch row on three sides and place it over a backing panel. The arcs and marks remain editable; 3D previews the stack. Change the pocket width, recompute, save and reopen. Valid references and seam correspondence persist; incompatible edits identify the affected seam instead of silently reattaching it.
- **Glued wallet lining:** Join a glue zone on the flesh face to a flat lining without a stitched seam. Verify that the reference point and direction align the pieces, then adjust the alignment so the glue zone extends past the lining or over a cutout. The preview highlights the overlap and flags uncovered adhesive. Export with and without glue marks; the cut geometry and punch marks remain identical.
- **Folded pouch mock-up:** Assemble a front/base/back strip from one flat piece with two straight 90° folds and two flat side panels. Show separately paired straight spans and point out any gap on an inconsistent join. Changing fold angle affects only the assembly; the 2D cut outline and stitch marks do not change.
- **Stitch count and orientation:** Join equal-length paths created in opposite directions and verify the intended first/last marks pair. Also test a mixed line-and-arc path for distance-based spacing, a mismatched seam that must warn, and a topology edit that deletes a seam reference.
- **Life-size print:** Export a small piece that fits a sheet and a curved, marked piece that crosses tile boundaries on both paper sizes. Measure the digital calibration square and a known pattern distance (proposed tolerance: 0.1 mm); confirm that adjoining tiles overlap with identical geometry and registration. Print at 100%, tape, then measure both axes and across a tile join (prototype target: within 0.5 mm over 100 mm after printer calibration). Check grayscale markings and trim guides. Printer scaling and mechanical tolerances are separate from PDF correctness.
- **Failure handling:** Invalid outlines, impossible offsets, unresolved seams, and unwritable output must be reported, not silently skipped or treated as complete. A valid flat pattern should still be printable when its 3D assembly has unresolved constraints; the warning should distinguish assembly from print validity.
