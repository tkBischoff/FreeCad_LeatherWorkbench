"""Reproduce the offline FL9 acceptance gate with ``python -m tests.unit.freecad.leatherworking.core.fl9_acceptance``."""

import math
from dataclasses import dataclass, replace
from typing import Literal

from freecad.leatherworking.core.flex_contact import ContactSettings
from freecad.leatherworking.core.flex_equilibrium import (
    PanelEquilibrium,
    ShellPanel,
    solve_shell_equilibrium,
)
from freecad.leatherworking.core.flex_material import EstimatedMaterial
from freecad.leatherworking.core.flex_mesh import MeshedPanel, RestMesh
from freecad.leatherworking.core.flex_stitches import StitchSeam
from freecad.leatherworking.core.paths import Line, Path
from freecad.leatherworking.core.patterns import (
    PatternInstance,
    PatternMetadata,
    PatternPiece,
    StitchRow,
)
from freecad.leatherworking.core.print_geometry import map_pattern_tiles
from freecad.leatherworking.core.print_plan import PrintPiece, build_print_plan
from freecad.leatherworking.core.seam_references import (
    SavedSeamSpan,
    SeamPick,
    SeamProposal,
    SeamRowReference,
    preview_seam,
)
from freecad.leatherworking.core.tile_layout import PaperSize
from freecad.leatherworking.core.transforms import (
    Frame,
    RigidTransform,
    Vector3,
    _cross,
    _dot,
    _unit,
)

_THICKNESS = 1.0
_HEIGHT = 100
_STATIONS = (25, 50, 75)
_MATERIAL = EstimatedMaterial(100, 0.25, "synthetic FL9")


def _minus(a: Vector3, b: Vector3) -> Vector3:
    return tuple(x - y for x, y in zip(a, b, strict=True))


def _mean(a: Vector3, b: Vector3) -> Vector3:
    return tuple((x + y) / 2 for x, y in zip(a, b, strict=True))


def measure_profile(left: Vector3, right: Vector3, upward: Vector3, points: tuple[Vector3, ...]):
    chord = _minus(right, left)
    normal = _unit(_cross(chord, upward), "section depth")
    axis = _unit(chord, "section chord")
    xy = tuple((_dot(_minus(p, left), axis), _dot(_minus(p, left), normal)) for p in points)
    turns = []
    for a, b, c in zip(xy, xy[1:], xy[2:]):
        u, v = (b[0] - a[0], b[1] - a[1]), (c[0] - b[0], c[1] - b[1])
        first, second = math.hypot(*u), math.hypot(*v)
        if not (first and second):
            raise ValueError("Section contains coincident projected samples")
        turns.append(
            2 * math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1]) / (first + second)
        )
    return math.dist(left, right), tuple(y for _, y in xy), tuple(turns)


def _path(*points):
    return Path(tuple(Line(a, b) for a, b in zip(points, points[1:])))


def _section_points(width):
    return (
        (0, 0),
        (width, 0),
        (0, _HEIGHT),
        (width, _HEIGHT),
        *((width * i / 8, y) for y in _STATIONS for i in range(9)),
    )


def _wall(name, width, hand, divisions, step):
    outline = _path((0, 0), (width, 0), (width, _HEIGHT), (0, _HEIGHT), (0, 0))
    rows = (
        StitchRow("left", _path((0, 0), (0, _HEIGHT)), pitch=25),
        StitchRow("right", _path((width, 0), (width, _HEIGHT)), pitch=25),
        StitchRow("base", _path((0, 0), (width, 0)), pitch=width / 2),
    )
    piece = PatternPiece(
        PatternMetadata(name, name, "grain", _THICKNESS), outline, stitch_rows=rows
    )
    xs = (0, 1.5, *(width * i / divisions for i in range(1, divisions)), width - 1.5, width)
    ys = (0, 1.5, *(step * i for i in range(1, int(_HEIGHT / step))), _HEIGHT)
    vertices = tuple((x, y) for y in ys for x in xs)
    stride = len(xs)
    triangles = tuple(
        tri
        for j in range(len(ys) - 1)
        for i in range(stride - 1)
        for a in (j * stride + i,)
        for tri in ((a + stride, a, a + 1), (a + stride, a + 1, a + stride + 1))
    )
    panel = MeshedPanel(PatternInstance(name, name), RestMesh(vertices, triangles, "grain"))
    pose = RigidTransform(Frame((-width / 2, 0, hand * 4), (1, 0, 0), (0, 0, 1)))
    seed = tuple(hand * 80 * x * (width - x) / width**2 for x, _ in vertices)
    shell = ShellPanel(
        panel,
        _MATERIAL.stiffness(_THICKNESS),
        100,
        pose=pose,
        seed_z_mm=seed,
        thickness_mm=_THICKNESS,
        sample_points_xy_mm=_section_points(width),
    )
    return piece, shell


def _bottom(hand, refined):
    left, right = (0, 0), (180, 0)
    back = (90, math.sqrt(100**2 - 90**2))
    front = (90, -math.sqrt(115**2 - 90**2))
    ring = (left, front, right, back)
    rows = (
        StitchRow("back", _path(left, back, right), pitch=100),
        StitchRow("front", _path(left, front, right), pitch=115),
    )
    piece = PatternPiece(
        PatternMetadata("bottom", "bottom", "grain", _THICKNESS),
        _path(*ring, left),
        stitch_rows=rows,
    )
    points = [*ring, (90, 0)]
    triangles = [(4, i, (i + 1) % 4) for i in range(4)]
    if refined:
        edges = {}

        def midpoint(i, j):
            key = min(i, j), max(i, j)
            if key not in edges:
                edges[key] = len(points)
                points.append(tuple((a + b) / 2 for a, b in zip(points[i], points[j], strict=True)))
            return edges[key]

        refined_triangles = []
        for a, b, c in triangles:
            ab, bc, ca = midpoint(a, b), midpoint(b, c), midpoint(c, a)
            refined_triangles.extend(((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)))
        triangles = refined_triangles
    panel = MeshedPanel(
        PatternInstance("bottom", "bottom"), RestMesh(tuple(points), tuple(triangles), "grain")
    )
    pose = RigidTransform(Frame((-90, -10, 0), (1, 0, 0), (0, hand, 0)))
    return piece, ShellPanel(
        panel, _MATERIAL.stiffness(_THICKNESS), 100, pose=pose, thickness_mm=_THICKNESS
    )


@dataclass(frozen=True)
class Fixture:
    pieces: tuple[PatternPiece, ...]
    shells: tuple[ShellPanel, ...]
    seams: tuple[StitchSeam, ...]

    def flat_snapshot(self):
        pieces = self.pieces
        plan = build_print_plan(tuple(map(PrintPiece.from_pattern, pieces)), PaperSize.A4)
        outlines_and_punches = tuple(
            (p.outline, tuple(tuple(row.points()) for row in p.stitch_rows)) for p in pieces
        )
        return outlines_and_punches, map_pattern_tiles(plan, pieces)


def make_fixture(
    kind: Literal["control", "sleeve", "bag"], hand: Literal[-1, 1] = 1, refined: bool = False
) -> Fixture:
    divisions, step = (8, 12.5) if refined else (4, 25)
    front_width = 200 if kind == "control" else 230
    parts = (
        _wall("back", 200, -hand, divisions, step),
        _wall("front", front_width, hand, divisions, step),
    )
    sides = [
        ("left", "back", "left", "front", "left", 100),
        ("right", "back", "right", "front", "right", 100),
    ]
    if kind == "bag":
        parts += (_bottom(hand, refined),)
        sides.extend(
            (
                ("back-base", "back", "base", "bottom", "back", 200),
                ("front-base", "front", "base", "bottom", "front", 230),
            )
        )
    pieces, shells = zip(*parts, strict=True)
    instances = tuple(s.panel.instance for s in shells)

    def pick(piece, row, end):
        return SeamPick(SavedSeamSpan(SeamRowReference(piece, piece, row), 0, end))

    seams = tuple(
        StitchSeam(
            preview_seam(
                SeamProposal(
                    name,
                    pick(a, ra, end),
                    pick(b, rb, end),
                    "edge",
                    "authored",
                    False,
                    1e-8,
                ),
                instances,
                pieces,
            )
        )
        for name, a, ra, b, rb, end in sides
    )
    if kind == "control" and hand < 0:
        shells = shells[::-1]
    return Fixture(pieces, shells, seams)


def _sections(panels: tuple[PanelEquilibrium, ...]):
    by_name = {p.shape.panel.instance.instance_id: p.sample_positions_mm for p in panels}
    back, front = by_name["back"], by_name["front"]
    ends = tuple(_mean(a, b) for a, b in zip(back[:4], front[:4], strict=True))
    lower_left, lower_right, upper_left, upper_right = ends
    upward = _minus(_mean(upper_left, upper_right), _mean(lower_left, lower_right))
    sections = []
    for i in range(len(_STATIONS)):
        start = 4 + 9 * i
        profiles = back[start : start + 9], front[start : start + 9]
        left, right = (_mean(*(row[j] for row in profiles)) for j in (0, 8))
        sections.append(tuple(measure_profile(left, right, upward, row) for row in profiles))
    return tuple(sections)


def _compare(first, second, sign):
    return all(
        abs(c - d) <= 0.5
        and max(abs(x - sign * y) for x, y in zip(p, q, strict=True)) <= 0.5
        and max(abs(x - sign * y) for x, y in zip(k, m, strict=True)) <= 0.01
        for a, b in zip(first, second, strict=True)
        for (c, p, k), (d, q, m) in zip(a, b, strict=True)
    )


def main():
    passed = True
    for kind in ("control", "sleeve", "bag"):
        profiles = {}
        for refined in (False, True):
            for hand in (1, -1):
                fixture = make_fixture(kind, hand, refined)
                before = fixture.flat_snapshot()
                print(f"{kind}, refined={refined}, seed={hand:+d}", flush=True)
                labels = (
                    ("nominal", "material-change")
                    if kind == "control" and not refined and hand == 1
                    else ("nominal",)
                )
                for label in labels:
                    shells = (
                        fixture.shells
                        if label == "nominal"
                        else tuple(
                            replace(
                                s,
                                stiffness=EstimatedMaterial(150, 0.25, "synthetic FL9").stiffness(
                                    _THICKNESS
                                ),
                            )
                            for s in fixture.shells
                        )
                    )
                    result = solve_shell_equilibrium(
                        shells, stitches=fixture.seams, contact=ContactSettings()
                    )
                    gap = max(pair.gap_mm for seam in result.stitches for pair in seam.pairs)
                    penetration = max(p.penetration_mm for p in result.contact)
                    nearest = min(
                        (
                            (clearance, pair.first_instance, pair.second_instance)
                            for pair in result.contact
                            if (clearance := pair.clearance_mm) is not None
                        ),
                        default=None,
                    )
                    accepted = result.converged and gap <= 0.1 and penetration <= 1e-6
                    unchanged = fixture.flat_snapshot() == before
                    passed &= accepted and unchanged
                    print(
                        f"  {label}: accepted={accepted}; gap={gap:.6g} mm; penetration={penetration:.6g} mm;"
                        f" flat unchanged={unchanged}; {result.failure or 'solver converged'}",
                        flush=True,
                    )
                    if nearest is not None:
                        clearance, first, second = nearest
                        print(
                            f"    closest: {first} / {second}: {clearance:.6g} mm clearance",
                            flush=True,
                        )
                    if accepted:
                        sections = _sections(result.panels)
                        if label == "nominal":
                            profiles[refined, hand] = sections
                        for y, section in zip(_STATIONS, sections, strict=True):
                            for wall, (chord, depth, curvature) in zip(
                                ("back", "front"), section, strict=True
                            ):
                                print(
                                    f"    y={y}, {wall}: chord={chord:.6g} mm, depth=[{min(depth):.6g}, {max(depth):.6g}] mm,"
                                    f" curvature={tuple(round(k, 6) for k in curvature)} 1/mm"
                                )
        for key in profiles:
            refined, hand = key
            comparisons = []
            if hand == 1 and (refined, -1) in profiles:
                comparisons.append(("reflected seeds", (refined, -1), -1))
            if not refined and (True, hand) in profiles:
                comparisons.append(("mesh refinement", (True, hand), 1))
            for label, other, sign in comparisons:
                agrees = _compare(profiles[key], profiles[other], sign)
                print(f"{kind}, {key}: {label}: {'agrees' if agrees else 'sensitive'}")
                if kind == "control" and label == "reflected seeds":
                    passed &= agrees
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
