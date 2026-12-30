"""Flat pattern data in piece-local XY, independent of host documents."""

from collections.abc import Iterator
from dataclasses import dataclass
import math
from typing import Literal

from .paths import Line, Path, Point
from .stitches import sample_stitch_row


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
    mark_id: str
    path: Path
    pitch: float
    start_inset: float = 0
    end_inset: float = 0

    def __post_init__(self) -> None:
        _require_text(self.mark_id, "mark_id")
        # The sampler validates settings eagerly without generating any marks.
        self.points()

    def points(self) -> Iterator[Point]:
        return sample_stitch_row(
            self.path, pitch=self.pitch, start_inset=self.start_inset, end_inset=self.end_inset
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
class PatternPiece:
    """One cut definition; the host checks outline and region topology."""

    metadata: PatternMetadata
    outline: Path
    cutouts: tuple[Path, ...] = ()
    stitch_rows: tuple[StitchRow, ...] = ()
    folds: tuple[FoldLine, ...] = ()
    glue_zones: tuple[GlueZone, ...] = ()

    def __post_init__(self) -> None:
        seen: set[str] = set()
        for mark in (*self.stitch_rows, *self.folds, *self.glue_zones):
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
