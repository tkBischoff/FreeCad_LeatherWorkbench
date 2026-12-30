"""Page instructions in millimetres, independent of the PDF renderer."""

import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from .paths import Arc, Line, Point
from .patterns import Face, PatternPiece
from .tile_layout import Insets, PaperSize, Rect, Tile, TileGrid, layout_tiles, printable_area

_GUIDES = Insets(left=6, bottom=6, right=6, top=14)
_GUIDE_OFFSET = 3
_TRIM_LENGTH = 2
_CALIBRATION_SIZE = 100
_LABEL_HEIGHT = 8
_MIN_NOTES_HEIGHT = 42
_DEFAULT_MARGINS = Insets(left=10, bottom=10, right=10, top=10)


@dataclass(frozen=True)
class PrintPiece:
    name: str
    bounds: Rect
    quantity: int = 1
    mirrored: bool = False
    piece_id: str | None = None
    face: Face | None = None
    pattern: PatternPiece | None = field(default=None, repr=False, compare=False, kw_only=True)

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("A print piece must have a name")
        if type(self.quantity) is not int or self.quantity < 1:
            raise ValueError(f"{self.name}: print quantity must be a positive integer")
        if self.piece_id is not None and not self.piece_id.strip():
            raise ValueError(f"{self.name}: print piece ID must not be blank")
        if self.face not in (None, "grain", "flesh"):
            raise ValueError(f"{self.name}: print face must be grain or flesh when specified")

    @classmethod
    def from_pattern(cls, piece: PatternPiece) -> "PrintPiece":
        """Derive millimetre bounds and labels from the flat printable geometry."""
        paths = (
            piece.outline,
            *piece.cutouts,
            *(row.path for row in piece.stitch_rows),
            *(zone.region for zone in piece.glue_zones),
        )
        points = [
            point for path in paths for segment in path.segments for point in _extrema(segment)
        ]
        points.extend(point for fold in piece.folds for point in _extrema(fold.line))
        points.extend(
            point
            for row in piece.stitch_rows
            for hole in row.cut_holes()
            for point in _extrema(hole)
        )
        for mark in piece.alignment_marks:
            x, y = mark.center
            size = mark.half_size
            points.extend(((x - size, y - size), (x + size, y + size)))
        xs, ys = zip(*points)
        metadata = piece.metadata
        try:
            bounds = Rect(min(xs), min(ys), max(xs), max(ys))
        except ValueError as error:
            raise ValueError(f"{metadata.name}: {error}") from error
        return cls(
            metadata.name,
            bounds,
            metadata.quantity,
            metadata.mirrored,
            metadata.piece_id,
            metadata.face,
            pattern=piece,
        )


def _extrema(segment: Line | Arc) -> Iterator[Point]:
    yield segment.start
    yield segment.end
    if isinstance(segment, Arc):
        x, y = segment.center
        start = math.remainder(segment.start_angle, math.tau)
        for quarter, (dx, dy) in enumerate(((1, 0), (0, 1), (-1, 0), (0, -1))):
            angle = quarter * (math.pi / 2)
            travel = angle - start if segment.sweep > 0 else start - angle
            if travel % math.tau <= abs(segment.sweep):
                yield x + dx * segment.radius, y + dy * segment.radius


@dataclass(frozen=True)
class RegistrationMark:
    center: Point
    half_size: float = 1


@dataclass(frozen=True)
class JoinGuides:
    neighbor_id: str
    registration: tuple[RegistrationMark, RegistrationMark]
    trim_ticks: tuple[tuple[Point, Point], ...]


@dataclass(frozen=True)
class TilePage:
    page_number: int
    tile_id: str
    piece: PrintPiece
    tile: Tile
    label_box: Rect
    joins: tuple[JoinGuides, ...]

    @property
    def label(self) -> str:
        handedness = " (mirrored)" if self.piece.mirrored else ""
        face = f" | Face: {self.piece.face}" if self.piece.face is not None else ""
        return (
            f"{self.tile_id} | Page {self.page_number} | "
            f"{self.piece.name}{handedness}{face} | Cut {self.piece.quantity}"
        )


@dataclass(frozen=True)
class LegendEntry:
    layer: str
    label: str
    style: str


@dataclass(frozen=True)
class CalibrationPage:
    page_number: int
    square: Rect
    label_box: Rect
    notes_box: Rect
    size_label: str
    instructions: tuple[str, ...]
    legend: tuple[LegendEntry, ...]


@dataclass(frozen=True)
class PrintPlan:
    paper: PaperSize
    printable: Rect
    calibration: CalibrationPage
    tiles: tuple[TilePage, ...]

    @property
    def sheets(self) -> tuple[CalibrationPage | TilePage, ...]:
        """List the actual pages to summarize, in print order."""
        return (self.calibration, *self.tiles)

    def replacement_tile(self, tile_id: str) -> TilePage:
        """Return the original page instructions without rebuilding or renumbering."""
        for page in self.tiles:
            if page.tile_id == tile_id:
                return page
        raise ValueError(f"Unknown print tile ID: {tile_id!r}")


def build_print_plan(
    pieces: Sequence[PrintPiece],
    paper: PaperSize,
    *,
    margins: Insets = _DEFAULT_MARGINS,
    overlap: float = 10,
) -> PrintPlan:
    """Plan a check page followed by each piece's tiles in selection order."""
    if not pieces:
        raise ValueError("Select at least one piece to print")
    seen: set[str] = set()
    for piece in pieces:
        if piece.piece_id is not None:
            if piece.piece_id in seen:
                raise ValueError(f"Duplicate print selection: {piece.piece_id!r}")
            seen.add(piece.piece_id)
    printable = printable_area(paper, margins)
    calibration = _calibration_page(printable)
    pages = []
    for piece_number, piece in enumerate(pieces, start=1):
        grid = layout_tiles(piece.bounds, paper, margins=margins, guides=_GUIDES, overlap=overlap)
        joins = _grid_joins(grid, piece_number)
        label_box = Rect(
            printable.x_min, printable.y_max - _LABEL_HEIGHT, printable.x_max, printable.y_max
        )
        for tile in grid.tiles:
            pages.append(
                TilePage(
                    len(pages) + 2,
                    _tile_id(piece_number, tile),
                    piece,
                    tile,
                    label_box,
                    tuple(joins[tile.number]),
                )
            )
    return PrintPlan(paper, printable, calibration, tuple(pages))


def plan_pattern_export(
    selected_ids: Sequence[str],
    pieces: Sequence[PatternPiece],
    paper: PaperSize,
    *,
    margins: Insets = _DEFAULT_MARGINS,
    overlap: float = 10,
) -> PrintPlan:
    """Resolve the ordered flat selection and snapshot it for summary and tile mapping."""
    by_id: dict[str, list[PatternPiece]] = {}
    for piece in pieces:
        by_id.setdefault(piece.metadata.piece_id, []).append(piece)
    selected = []
    for piece_id in selected_ids:
        matches = by_id.get(piece_id, [])
        if len(matches) != 1:
            problem = "missing" if not matches else "ambiguous"
            raise ValueError(f"Print selection: {problem} pattern piece {piece_id!r}")
        selected.append(PrintPiece.from_pattern(matches[0]))
    return build_print_plan(selected, paper, margins=margins, overlap=overlap)


def _calibration_page(printable: Rect) -> CalibrationPage:
    if printable.width < _CALIBRATION_SIZE or printable.height < (
        _CALIBRATION_SIZE + 2 * _LABEL_HEIGHT + _MIN_NOTES_HEIGHT
    ):
        raise ValueError(
            "Printable area is too small for the 100 x 100 mm calibration page and notes"
        )
    left = printable.x_min + (printable.width - _CALIBRATION_SIZE) / 2
    top = printable.y_max - _LABEL_HEIGHT
    square = Rect(left, top - _CALIBRATION_SIZE, left + _CALIBRATION_SIZE, top)
    return CalibrationPage(
        page_number=1,
        square=square,
        label_box=Rect(printable.x_min, top, printable.x_max, printable.y_max),
        notes_box=Rect(
            printable.x_min, printable.y_min, printable.x_max, square.y_min - _LABEL_HEIGHT
        ),
        size_label="Calibration square: 100 x 100 mm",
        instructions=(
            "Print at Actual Size / 100%. Do not use Fit or Poster.",
            "Measure the square in both directions before cutting.",
            "Trim at the ticks, align matching registration crosses, and tape the sheets.",
        ),
        legend=(
            LegendEntry("cut", "Cut line", "solid"),
            LegendEntry("stitch", "Stitch path", "dashed"),
            LegendEntry("punch", "Punch mark", "dot"),
            LegendEntry("fold", "Fold line", "dash-dot"),
            LegendEntry("alignment", "Alignment mark", "cross"),
        ),
    )


def _tile_id(piece_number: int, tile: Tile) -> str:
    return f"P{piece_number}-R{tile.row}-C{tile.column}"


def _grid_joins(grid: TileGrid, piece_number: int) -> dict[int, list[JoinGuides]]:
    tiles = {(tile.row, tile.column): tile for tile in grid.tiles}
    guides: dict[int, list[JoinGuides]] = {tile.number: [] for tile in grid.tiles}
    for tile in grid.tiles:
        for horizontal, key in (
            (True, (tile.row, tile.column + 1)),
            (False, (tile.row + 1, tile.column)),
        ):
            neighbor = tiles.get(key)
            if neighbor is None:
                continue
            if horizontal:
                low, high = neighbor.source_clip.x_min, tile.source_clip.x_max
            else:
                low, high = tile.source_clip.y_min, neighbor.source_clip.y_max
            axis = low + (high - low) / 2
            guides[tile.number].append(
                _join_guides(
                    tile, neighbor, piece_number, grid.viewport, axis, horizontal, trim=False
                )
            )
            guides[neighbor.number].append(
                _join_guides(
                    neighbor, tile, piece_number, grid.viewport, axis, horizontal, trim=True
                )
            )
    return guides


def _join_guides(
    tile: Tile,
    neighbor: Tile,
    piece_number: int,
    viewport: Rect,
    axis: float,
    horizontal: bool,
    *,
    trim: bool,
) -> JoinGuides:
    tx, ty = tile.translation
    if horizontal:
        x = axis + tx
        bottom, top = viewport.y_min, viewport.y_max
        centers = ((x, bottom - _GUIDE_OFFSET), (x, top + _GUIDE_OFFSET))
        ticks = (((x, bottom - _TRIM_LENGTH), (x, bottom)), ((x, top), (x, top + _TRIM_LENGTH)))
    else:
        y = axis + ty
        left, right = viewport.x_min, viewport.x_max
        centers = ((left - _GUIDE_OFFSET, y), (right + _GUIDE_OFFSET, y))
        ticks = (((left - _TRIM_LENGTH, y), (left, y)), ((right, y), (right + _TRIM_LENGTH, y)))
    return JoinGuides(
        _tile_id(piece_number, neighbor),
        (RegistrationMark(centers[0]), RegistrationMark(centers[1])),
        ticks if trim else (),
    )
