"""Translate flat pattern geometry into a tile's millimetre page coordinates."""

from collections.abc import Sequence
from dataclasses import dataclass

from .paths import Arc, Line, Path, Point
from .patterns import AlignmentMark, FoldLine, GlueZone, PatternPiece
from .print_plan import PrintPlan
from .tile_layout import Rect, Tile


@dataclass(frozen=True)
class TileStitchRow:
    mark_id: str
    path: Path
    punches: tuple[Point, ...]


@dataclass(frozen=True)
class TileGeometry:
    """Unclipped page-space geometry and the clip a renderer should apply."""

    clip: Rect
    outline: Path
    cutouts: tuple[Path, ...]
    stitch_rows: tuple[TileStitchRow, ...]
    folds: tuple[FoldLine, ...]
    glue_zones: tuple[GlueZone, ...]
    alignment_marks: tuple[AlignmentMark, ...] = ()

    @property
    def glue_label(self) -> str | None:
        return "GLUE" if self.glue_zones else None


def map_tile_geometry(
    piece: PatternPiece, tile: Tile, *, include_glue: bool = True
) -> TileGeometry:
    """Translate a piece without resizing or reflecting it, optionally omitting glue."""
    dx, dy = tile.translation

    def point_at_page(point: Point) -> Point:
        return point[0] + dx, point[1] + dy

    def line_at_page(line: Line) -> Line:
        return Line(point_at_page(line.start), point_at_page(line.end))

    def path_at_page(path: Path) -> Path:
        return Path(
            tuple(
                Arc(
                    point_at_page(segment.center),
                    segment.radius,
                    segment.start_angle,
                    segment.sweep,
                )
                if isinstance(segment, Arc)
                else line_at_page(segment)
                for segment in path.segments
            )
        )

    return TileGeometry(
        clip=tile.page_clip,
        outline=path_at_page(piece.outline),
        cutouts=tuple(path_at_page(cutout) for cutout in piece.cutouts)
        + tuple(
            path_at_page(Path((hole,))) for row in piece.stitch_rows for hole in row.cut_holes()
        ),
        stitch_rows=tuple(
            TileStitchRow(
                row.mark_id,
                path_at_page(row.path),
                tuple(point_at_page(point) for point in row.points())
                if row.hole_diameter is None
                else (),
            )
            for row in piece.stitch_rows
        ),
        folds=tuple(FoldLine(fold.mark_id, line_at_page(fold.line)) for fold in piece.folds),
        glue_zones=tuple(
            GlueZone(zone.mark_id, path_at_page(zone.region), zone.face)
            for zone in piece.glue_zones
        )
        if include_glue
        else (),
        alignment_marks=tuple(
            AlignmentMark(mark.mark_id, point_at_page(mark.center), mark.half_size)
            for mark in piece.alignment_marks
        ),
    )


def map_pattern_tiles(
    plan: PrintPlan,
    pieces: Sequence[PatternPiece],
    *,
    include_glue: bool = True,
) -> tuple[TileGeometry, ...]:
    """Map in tile order, rejecting definitions changed since planning."""
    by_id: dict[str, list[PatternPiece]] = {}
    for piece in pieces:
        by_id.setdefault(piece.metadata.piece_id, []).append(piece)
    geometry = []
    for page in plan.tiles:
        piece_id = page.piece.piece_id
        if piece_id is None:
            raise ValueError(f"{page.tile_id}: plan lacks a pattern piece ID")
        matches = by_id.get(piece_id, ())
        if len(matches) != 1:
            problem = "missing" if not matches else "ambiguous"
            raise ValueError(f"{page.tile_id}: {problem} pattern piece {piece_id!r}")
        piece = matches[0]
        if page.piece.pattern is None:
            raise ValueError(f"{page.tile_id}: plan lacks a pattern snapshot for {piece_id!r}")
        if piece != page.piece.pattern:
            raise ValueError(
                f"{page.tile_id}: stale print plan for piece {piece_id!r}; rebuild the plan"
            )
        geometry.append(map_tile_geometry(piece, page.tile, include_glue=include_glue))
    return tuple(geometry)
