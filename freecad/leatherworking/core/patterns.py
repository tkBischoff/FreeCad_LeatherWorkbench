"""Flat pattern data in piece-local XY, independent of host documents."""

import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal

from .paths import Arc, Line, Path, Point
from .stitches import SeamSpan, loop_pitch_travel, pair_seam_stitches, pitch_distances

Face = Literal["grain", "flesh"]


def _require_text(value: str, field: str) -> None:
    if not value.strip():
        raise ValueError(f"{field} must not be blank")


def _validate_face(face: Face) -> None:
    if face not in ("grain", "flesh"):
        raise ValueError("face must be grain or flesh")


@dataclass(frozen=True)
class PatternMetadata:
    """Piece identity and manufacturing settings with no host references.

    The face is the reference side of the flat drawing. The mirrored flag
    labels handedness; it does not transform geometry or swap faces.
    """

    piece_id: str
    name: str
    face: Face
    thickness: float
    quantity: int = 1
    mirrored: bool = False

    def __post_init__(self) -> None:
        _require_text(self.piece_id, "piece_id")
        _require_text(self.name, "name")
        _validate_face(self.face)
        if not math.isfinite(self.thickness) or self.thickness <= 0:
            raise ValueError("thickness must be finite and positive in mm")
        if type(self.quantity) is not int or self.quantity < 1:
            raise ValueError("quantity must be a positive integer")
        if type(self.mirrored) is not bool:
            raise ValueError("mirrored must be a boolean")


@dataclass(frozen=True)
class StitchRow:
    """A named row with fixed pitch or explicit distances, all in mm.

    Set loop_datum to an absolute path distance to punch one closed circuit.
    """

    mark_id: str
    path: Path
    pitch: float | None = None
    start_inset: float = 0
    end_inset: float = 0
    explicit_distances: tuple[float, ...] | None = field(default=None, kw_only=True)
    loop_datum: float | None = field(default=None, kw_only=True)
    hole_diameter: float | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        _require_text(self.mark_id, "mark_id")
        if self.hole_diameter is not None and not 0 < self.hole_diameter / 2 < math.inf:
            raise ValueError(
                f"{self.mark_id}: cut hole diameter must give a finite positive radius in mm"
            )
        if self.loop_datum is not None:
            if not 0 <= self.loop_datum < self.path.length:
                raise ValueError(f"{self.mark_id}: loop datum must be within one circuit")
            if self.explicit_distances is not None or self.start_inset != 0 or self.end_inset != 0:
                raise ValueError(
                    f"{self.mark_id}: loop mode cannot use explicit distances or insets"
                )
        if self.explicit_distances is None:
            self.distances()
            return
        if self.pitch is not None or self.start_inset != 0 or self.end_inset != 0:
            raise ValueError(
                f"{self.mark_id}: explicit distances cannot be combined with pitch or insets"
            )
        distances = self.explicit_distances
        if not distances or any(not 0 <= distance <= self.path.length for distance in distances):
            raise ValueError(f"{self.mark_id}: provide explicit distances within the path length")
        if any(b <= a for a, b in zip(distances, distances[1:])):
            raise ValueError(f"{self.mark_id}: explicit distances must be strictly increasing")

    def distances(self) -> Iterator[float]:
        if self.explicit_distances is not None:
            return iter(self.explicit_distances)
        if self.pitch is None:
            raise ValueError(f"{self.mark_id}: provide a pitch or explicit distances")
        if self.loop_datum is not None:
            datum = self.loop_datum
            travel = loop_pitch_travel(self.path, pitch=self.pitch)
            remaining = self.path.length - datum
            return (
                datum + offset if offset < remaining else offset - remaining for offset in travel
            )
        return pitch_distances(
            self.path, pitch=self.pitch, start_inset=self.start_inset, end_inset=self.end_inset
        )

    def points(self) -> Iterator[Point]:
        return (self.path.point_at_distance(distance) for distance in self.distances())

    def cut_holes(self) -> Iterator[Arc]:
        """Return full cut circles at the authoritative row centres in hole mode."""
        if self.hole_diameter is not None:
            for center in self.points():
                yield Arc(center, self.hole_diameter / 2, 0, math.tau)

    @property
    def closing_gap(self) -> float | None:
        """Return mm from the last loop punch back to the datum, or None for an open row."""
        if self.loop_datum is None:
            return None
        last = self.loop_datum
        for distance in self.distances():
            last = distance
        travel = last - self.loop_datum
        return -travel if travel < 0 else self.path.length - travel


@dataclass(frozen=True)
class RowPunch:
    row_id: str
    number: int
    distance: float
    point: Point


def select_row_punches(row: StitchRow, *, start: float, end: float) -> tuple[RowPunch, ...]:
    """Select existing punches by their exact authored distances, in requested order."""
    if row.loop_datum is not None:
        raise ValueError(f"{row.mark_id}: loop spans require explicit travel direction")
    if start == end:
        raise ValueError(f"{row.mark_id}: span endpoints must be distinct punches")

    low, high = sorted((start, end))
    selected = tuple(
        RowPunch(row.mark_id, number, distance, row.path.point_at_distance(distance))
        for number, distance in enumerate(row.distances(), start=1)
        if low <= distance <= high
    )
    for endpoint, punch in ((low, selected[:1]), (high, selected[-1:])):
        if not punch or punch[0].distance != endpoint:
            raise ValueError(f"{row.mark_id}: {endpoint:g} mm is not an existing punch")
    return selected if start < end else selected[::-1]


@dataclass(frozen=True)
class LoopPunchSpan:
    length: float
    punches: tuple[RowPunch, ...]


def loop_travel_distance(start: float, end: float, length: float, *, positive: bool) -> float:
    delta = end - start if positive else start - end
    return delta if delta >= 0 else length + delta


def select_loop_punches(
    row: StitchRow,
    *,
    start: float,
    end: float,
    direction: Literal["positive", "negative"],
) -> LoopPunchSpan:
    """Select existing punches along one explicitly directed circuit interval.

    Choose endpoints in [0, path length); the end of the drawing is its start.
    """
    length = row.path.length
    if not row.path.is_closed:
        raise ValueError(f"{row.mark_id}: wrap selection requires a closed path")
    if direction not in ("positive", "negative"):
        raise ValueError(f"{row.mark_id}: choose positive or negative loop travel")
    if not (0 <= start < length and 0 <= end < length):
        raise ValueError(f"{row.mark_id}: loop endpoints must be within one circuit")
    if start == end:
        raise ValueError(f"{row.mark_id}: loop endpoints must be distinct punches")

    def travel(distance: float) -> float:
        return loop_travel_distance(start, distance, length, positive=direction == "positive")

    span_length = travel(end)
    selected: dict[float, RowPunch] = {}
    for number, distance in enumerate(row.distances(), start=1):
        position = 0 if distance == length else distance
        if travel(position) <= span_length and (position not in selected or distance == position):
            selected[position] = RowPunch(
                row.mark_id, number, distance, row.path.point_at_distance(distance)
            )
    for endpoint in (start, end):
        if endpoint not in selected:
            raise ValueError(f"{row.mark_id}: {endpoint:g} mm is not an existing punch")
    return LoopPunchSpan(
        span_length, tuple(selected[position] for position in sorted(selected, key=travel))
    )


def pair_stitch_rows(
    first: StitchRow,
    second: StitchRow,
    *,
    reverse_second: bool,
    tolerance: float,
) -> tuple[tuple[Point, Point], ...]:
    """Pair complete rows as authored, with spans from the first to last punch."""
    for row in (first, second):
        if row.loop_datum is not None:
            raise ValueError(f"{row.mark_id}: whole-row seam pairing does not support loop rows")
    first_marks, second_marks = tuple(first.distances()), tuple(second.distances())
    for row, marks in ((first, first_marks), (second, second_marks)):
        if len(marks) < 2:
            raise ValueError(f"{row.mark_id}: seam pairing requires at least two punches")
    return pair_seam_stitches(
        SeamSpan(first.mark_id, first.path, first_marks[0], first_marks[-1]),
        SeamSpan(second.mark_id, second.path, second_marks[0], second_marks[-1]),
        stitch_count=len(first_marks),
        reverse_second=reverse_second,
        tolerance=tolerance,
        first_manual=first_marks,
        second_manual=second_marks,
    )


@dataclass(frozen=True)
class FoldLine:
    mark_id: str
    line: Line

    def __post_init__(self) -> None:
        _require_text(self.mark_id, "mark_id")


@dataclass(frozen=True)
class GlueZone:
    """A region boundary on an explicit face, not an assembly bond."""

    mark_id: str
    region: Path
    face: Face

    def __post_init__(self) -> None:
        _require_text(self.mark_id, "mark_id")
        _validate_face(self.face)


@dataclass(frozen=True)
class AlignmentMark:
    """A named piece-local cross with a half-arm length in millimetres."""

    mark_id: str
    center: Point
    half_size: float = 1

    def __post_init__(self) -> None:
        _require_text(self.mark_id, "mark_id")
        if not math.isfinite(self.half_size) or self.half_size <= 0:
            raise ValueError(
                f"{self.mark_id}: alignment cross half-size must be finite and positive"
            )
        if not all(
            math.isfinite(value + delta)
            for value in self.center
            for delta in (-self.half_size, self.half_size)
        ):
            raise ValueError(f"{self.mark_id}: alignment cross coordinates must be finite")


@dataclass(frozen=True)
class SeamPath:
    """Named piece-local geometry for correspondence only, not a cut or punch row."""

    path_id: str
    path: Path

    def __post_init__(self) -> None:
        _require_text(self.path_id, "path_id")


@dataclass(frozen=True)
class PatternPiece:
    """One cut definition; the host checks outline and region topology."""

    metadata: PatternMetadata
    outline: Path
    cutouts: tuple[Path, ...] = ()
    stitch_rows: tuple[StitchRow, ...] = ()
    folds: tuple[FoldLine, ...] = ()
    glue_zones: tuple[GlueZone, ...] = ()
    alignment_marks: tuple[AlignmentMark, ...] = ()
    seam_paths: tuple[SeamPath, ...] = ()

    def __post_init__(self) -> None:
        seen: set[str] = set()
        for mark in (*self.stitch_rows, *self.folds, *self.glue_zones, *self.alignment_marks):
            if mark.mark_id in seen:
                raise ValueError(f"{self.metadata.piece_id}: duplicate mark_id {mark.mark_id!r}")
            seen.add(mark.mark_id)
        path_ids: set[str] = set()
        for seam_path in self.seam_paths:
            if seam_path.path_id in path_ids:
                raise ValueError(
                    f"{self.metadata.piece_id}: duplicate seam path ID {seam_path.path_id!r}"
                )
            path_ids.add(seam_path.path_id)


def preview_pattern_mark(
    piece: PatternPiece,
    intent: Literal["add", "edit"],
    mark: StitchRow | FoldLine | AlignmentMark | GlueZone,
) -> PatternPiece:
    """Return a candidate definition; an edit retains the supplied mark's ID and kind."""
    if not isinstance(mark, (StitchRow, FoldLine, AlignmentMark, GlueZone)):
        raise ValueError(f"{piece.metadata.piece_id}: unsupported pattern mark")
    context = f"{piece.metadata.piece_id}: mark {mark.mark_id!r}"
    if intent not in ("add", "edit"):
        raise ValueError(f"{context}: choose add or edit")

    def update[T: (StitchRow, FoldLine, AlignmentMark, GlueZone)](
        marks: tuple[T, ...],
        candidate: T,
    ) -> tuple[T, ...]:
        if intent == "add":
            return (*marks, candidate)
        for index, current in enumerate(marks):
            if current.mark_id == candidate.mark_id:
                return (*marks[:index], candidate, *marks[index + 1 :])
        raise ValueError(f"{context}: no existing {type(candidate).__name__} with this ID")

    if isinstance(mark, StitchRow):
        return replace(piece, stitch_rows=update(piece.stitch_rows, mark))
    if isinstance(mark, FoldLine):
        return replace(piece, folds=update(piece.folds, mark))
    if isinstance(mark, AlignmentMark):
        return replace(piece, alignment_marks=update(piece.alignment_marks, mark))
    return replace(piece, glue_zones=update(piece.glue_zones, mark))


@dataclass(frozen=True)
class PatternInstance:
    """An assembly reference to a cut definition, with no copied geometry."""

    instance_id: str
    piece_id: str

    def __post_init__(self) -> None:
        _require_text(self.instance_id, "instance_id")
        _require_text(self.piece_id, "piece_id")


def resolve_instance_piece(
    instance_id: str,
    piece_id: str,
    instances: Sequence[PatternInstance],
    pieces: Sequence[PatternPiece],
) -> tuple[PatternInstance, PatternPiece]:
    """Resolve the picked instance and confirm that it still links the saved definition."""
    matches = [item for item in instances if item.instance_id == instance_id]
    if len(matches) != 1:
        problem = "missing" if not matches else "ambiguous"
        raise ValueError(f"{problem} instance {instance_id!r}")
    instance = matches[0]
    if instance.piece_id != piece_id:
        raise ValueError(
            f"instance {instance_id!r} no longer points to piece {piece_id!r}; now points to {instance.piece_id!r}"
        )
    definitions = [item for item in pieces if item.metadata.piece_id == piece_id]
    if len(definitions) != 1:
        problem = "missing" if not definitions else "ambiguous"
        raise ValueError(f"{problem} piece {piece_id!r}")
    return instance, definitions[0]
