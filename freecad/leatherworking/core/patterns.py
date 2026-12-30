"""Flat pattern data in piece-local XY, independent of host documents."""

from collections.abc import Iterator
from dataclasses import dataclass, field
import math
from typing import Literal

from .paths import Line, Path, Point
from .stitches import SeamSpan, pair_seam_stitches, pitch_distances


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
    """A named path with either fixed pitch or ordered absolute distances in mm."""

    mark_id: str
    path: Path
    pitch: float | None = None
    start_inset: float = 0
    end_inset: float = 0
    explicit_distances: tuple[float, ...] | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        _require_text(self.mark_id, "mark_id")
        if self.explicit_distances is None:
            self.distances()
            return
        if self.pitch is not None or self.start_inset != 0 or self.end_inset != 0:
            raise ValueError(f"{self.mark_id}: explicit distances cannot be combined with pitch or insets")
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
        return pitch_distances(
            self.path, pitch=self.pitch, start_inset=self.start_inset, end_inset=self.end_inset
        )

    def points(self) -> Iterator[Point]:
        return (self.path.point_at_distance(distance) for distance in self.distances())


def pair_stitch_rows(
    first: StitchRow, second: StitchRow, *, reverse_second: bool, tolerance: float,
) -> tuple[tuple[Point, Point], ...]:
    """Pair complete rows as authored, with spans from the first to last punch."""
    first_marks, second_marks = tuple(first.distances()), tuple(second.distances())
    for row, marks in ((first, first_marks), (second, second_marks)):
        if len(marks) < 2:
            raise ValueError(f"{row.mark_id}: seam pairing requires at least two punches")
    return pair_seam_stitches(
        SeamSpan(first.mark_id, first.path, first_marks[0], first_marks[-1]),
        SeamSpan(second.mark_id, second.path, second_marks[0], second_marks[-1]),
        stitch_count=len(first_marks), reverse_second=reverse_second, tolerance=tolerance,
        first_manual=first_marks, second_manual=second_marks,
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
            raise ValueError(f"{self.mark_id}: alignment cross half-size must be finite and positive")
        if not all(math.isfinite(value + delta) for value in self.center
                   for delta in (-self.half_size, self.half_size)):
            raise ValueError(f"{self.mark_id}: alignment cross coordinates must be finite")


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

    def __post_init__(self) -> None:
        seen: set[str] = set()
        for mark in (*self.stitch_rows, *self.folds, *self.glue_zones, *self.alignment_marks):
            if mark.mark_id in seen:
                raise ValueError(f"{self.metadata.piece_id}: duplicate mark_id {mark.mark_id!r}")
            seen.add(mark.mark_id)


@dataclass(frozen=True)
class PatternInstance:
    """An assembly reference to a cut definition, with no copied geometry."""

    instance_id: str
    piece_id: str

    def __post_init__(self) -> None:
        _require_text(self.instance_id, "instance_id")
        _require_text(self.piece_id, "piece_id")
