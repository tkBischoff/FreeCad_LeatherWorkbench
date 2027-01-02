"""Editable manufacturing marks linked to a local pattern definition."""

from __future__ import annotations

from types import SimpleNamespace

import FreeCAD as App
import Part

from .core.paths import Arc, Line, Path
from .core.patterns import (
    AlignmentMark,
    FoldLine,
    PatternPiece,
    StitchRow,
    preview_pattern_mark,
)

_PLANE_TOLERANCE_MM = 1e-7


def _vector(point):
    return App.Vector(point[0], point[1], 0)


def _edge_path(edge):
    curve = edge.Curve
    if hasattr(curve, "Radius") and hasattr(curve, "Center"):
        center = curve.Center
        if edge.Orientation == "Reversed":
            start_angle = edge.LastParameter
            sweep = edge.FirstParameter - edge.LastParameter
        else:
            start_angle = edge.FirstParameter
            sweep = edge.LastParameter - edge.FirstParameter
        return Path((Arc((center.x, center.y), curve.Radius, start_angle, sweep),))
    if not hasattr(curve, "Direction"):
        raise ValueError(
            f"unsupported stitch/fold curve type {type(curve).__name__}; "
            "use straight lines or circular arcs"
        )
    if len(edge.Vertexes) >= 2:
        start, end = edge.Vertexes[0].Point, edge.Vertexes[-1].Point
    else:
        start, end = curve.StartPoint, curve.EndPoint
    return Path((Line((start.x, start.y), (end.x, end.y)),))


def _path_shape(path):
    edges = []
    for segment in path.segments:
        if isinstance(segment, Line):
            edges.append(Part.makeLine(_vector(segment.start), _vector(segment.end)))
        else:
            circle = Part.Circle(
                App.Vector(segment.center[0], segment.center[1], 0),
                App.Vector(0, 0, 1),
                segment.radius,
            )
            edges.append(
                Part.ArcOfCircle(
                    circle, segment.start_angle, segment.start_angle + segment.sweep
                ).toShape()
            )
    return Part.makeCompound(edges)


def _configure_view(obj):
    view = getattr(obj, "ViewObject", None)
    if view is None:
        return
    view.Proxy = 0
    view.LineColor = (0.25, 0.25, 0.25)
    view.PointColor = (0.05, 0.05, 0.05)
    view.LineWidth = 1.5


def _source_edge(obj):
    parent, subnames = obj.Source
    if parent is None or not subnames:
        raise ValueError(f"{obj.Parent.PieceName}: mark {obj.MarkID}: select a source edge")
    try:
        return _pattern_shape(parent).getElement(subnames[0])
    except Exception as exc:
        raise ValueError(
            f"{obj.Parent.PieceName}: mark {obj.MarkID}: source edge {subnames[0]} is unavailable"
        ) from exc


def _pattern_shape(parent):
    """Return the pattern's local shape without its document-object placement."""
    shape = Part.getShape(parent, transform=False)
    if shape.isNull():
        raise ValueError(f"{parent.PieceName}: pattern has no usable face")
    return shape


def stitch_sketch_parent(sketch):
    """Return the pattern face supporting this sketch or explain the bad link."""
    if getattr(sketch, "TypeId", "") != "Sketcher::SketchObject":
        raise ValueError(f"{getattr(sketch, 'Label', 'Sketch')}: select a Sketcher sketch")
    support = getattr(sketch, "AttachmentSupport", None)
    if isinstance(support, tuple) and len(support) == 2 and hasattr(support[0], "TypeId"):
        supports = [support]
    else:
        supports = list(support or ())
    if len(supports) != 1 or len(supports[0]) != 2:
        raise ValueError(f"{sketch.Label}: attach the sketch to one pattern face")
    parent, subnames = supports[0]
    if (
        getattr(getattr(parent, "Proxy", None), "__class__", type(None)).__name__
        != "PatternDefinition"
    ):
        raise ValueError(f"{sketch.Label}: its support must be a Leatherworking pattern face")
    subnames = (subnames,) if isinstance(subnames, str) else tuple(subnames or ())
    if not subnames or not any(str(name).startswith("Face") for name in subnames):
        raise ValueError(f"{sketch.Label}: attach it to the pattern's planar face")
    if getattr(sketch, "MapMode", "") != "FlatFace":
        raise ValueError(f"{sketch.Label}: use FlatFace mapping on the pattern")
    return parent


def _transform_edge(edge, matrix):
    curve = edge.Curve.copy()
    curve.transform(matrix)
    result = Part.Edge(curve, edge.FirstParameter, edge.LastParameter)
    if edge.Orientation == "Reversed":
        result.reverse()
    return result


def _sketch_path(parent, sketch, mark_id: str):
    """Map one supported sketch wire to piece-local XY and check full containment."""
    context = f"{parent.PieceName}: mark {mark_id}: sketch {sketch.Label}"
    if stitch_sketch_parent(sketch) != parent:
        raise ValueError(f"{context} is not attached to this pattern")
    try:
        world_shape = Part.getShape(sketch, transform=True)
        if world_shape.isNull() or not world_shape.Edges:
            raise ValueError("sketch has no usable geometry")
        to_local = parent.Placement.inverse().toMatrix()
        edges = [_transform_edge(edge, to_local) for edge in world_shape.Edges]
        local_shape = Part.makeCompound(edges)
        bounds = local_shape.BoundBox
        if abs(bounds.ZMin) > _PLANE_TOLERANCE_MM or abs(bounds.ZMax) > _PLANE_TOLERANCE_MM:
            raise ValueError("sketch geometry is not on the pattern surface")
        groups = Part.sortEdges(edges)
        if len(groups) != 1 or len(groups[0]) != len(edges):
            raise ValueError("use exactly one connected sketch wire per stitch row")
        wire = Part.Wire(groups[0])
        if not wire.isValid():
            raise ValueError("sketch wire is invalid")
        path = _wire_path(wire)
        common = _pattern_shape(parent).common(wire)
        source_length = sum(edge.Length for edge in wire.Edges)
        inside_length = sum(edge.Length for edge in common.Edges)
        if abs(source_length - inside_length) > max(_PLANE_TOLERANCE_MM, source_length * 1e-9):
            raise ValueError("part of the sketch leaves the pattern face or crosses a cutout")
        return path
    except Exception as exc:
        if isinstance(exc, ValueError) and str(exc).startswith(context):
            raise
        raise ValueError(f"{context}: {exc}") from exc


def _wire_path(wire):
    return Path(tuple(_edge_path(edge).segments[0] for edge in wire.Edges))


def _stitch_row(mark_id, path, *, pitch, start_inset, end_inset, hole_diameter):
    options = {
        "pitch": float(pitch),
        "hole_diameter": float(hole_diameter) if hole_diameter > 0 else None,
    }
    if path.is_closed:
        if start_inset or end_inset:
            raise ValueError(f"{mark_id}: closed sketch rows do not use start or end insets")
        return StitchRow(mark_id, path, loop_datum=0, **options)
    return StitchRow(
        mark_id,
        path,
        start_inset=float(start_inset),
        end_inset=float(end_inset),
        **options,
    )


def _piece_from_parent(parent):
    shape = _pattern_shape(parent)
    if len(shape.Faces) != 1:
        raise ValueError(f"{parent.PieceName}: pattern must contain exactly one face")
    face = shape.Faces[0]
    outer = face.OuterWire
    cutouts = tuple(_wire_path(wire) for wire in face.Wires if not wire.isSame(outer))
    marks = [
        item
        for item in parent.Document.Objects
        if getattr(item, "Parent", None) == parent
        and getattr(getattr(item, "Proxy", None), "__class__", type(None)).__name__ == "PatternMark"
    ]
    rows, folds, aligns = [], [], []
    for item in marks:
        if item.ValidationError:
            raise ValueError(item.ValidationError)
        if item.Kind == "Alignment mark":
            aligns.append(
                AlignmentMark(item.MarkID, (float(item.X), float(item.Y)), float(item.HalfSize))
            )
            continue
        if item.Kind == "Stitch row":
            path = _sketch_path(parent, item.StitchSketch, item.MarkID)
            rows.append(
                _stitch_row(
                    item.MarkID,
                    path,
                    pitch=float(item.Pitch),
                    start_inset=float(item.StartInset),
                    end_inset=float(item.EndInset),
                    hole_diameter=float(item.HoleDiameter),
                )
            )
            continue
        edge = _source_edge(item)
        path = _edge_path(edge)
        if item.Kind == "Fold line":
            if not isinstance(path.segments[0], Line):
                raise ValueError(f"{item.MarkID}: a fold line must be straight")
            folds.append(FoldLine(item.MarkID, path.segments[0]))
    return PatternPiece(
        parent.Proxy.metadata(parent),
        _wire_path(outer),
        cutouts=cutouts,
        stitch_rows=tuple(rows),
        folds=tuple(folds),
        alignment_marks=tuple(aligns),
    )


def _candidate_mark(parent, mark_id, kind, source, values):
    current = SimpleNamespace(Parent=parent, MarkID=mark_id, Source=source)
    for name in (
        "Pitch",
        "StartInset",
        "EndInset",
        "HoleDiameter",
        "X",
        "Y",
        "HalfSize",
    ):
        setattr(current, name, values.get(name, 0.0))
    if kind == "Alignment mark":
        return AlignmentMark(mark_id, (float(current.X), float(current.Y)), float(current.HalfSize))
    if kind == "Stitch row":
        path = _sketch_path(parent, source, mark_id)
        if current.HoleDiameter < 0:
            raise ValueError(f"{mark_id}: cut-hole diameter cannot be negative")
        return _stitch_row(
            mark_id,
            path,
            pitch=float(current.Pitch),
            start_inset=float(current.StartInset),
            end_inset=float(current.EndInset),
            hole_diameter=float(current.HoleDiameter),
        )
    edge = _source_edge(current)
    path = _edge_path(edge)
    if kind == "Fold line":
        if not isinstance(path.segments[0], Line):
            raise ValueError(f"{mark_id}: a fold line must be straight")
        return FoldLine(mark_id, path.segments[0])
    raise ValueError(f"{mark_id}: unsupported mark kind {kind!r}")


class PatternMark:
    """FeaturePython object for a single persistent stitch, fold, or alignment mark."""

    def __init__(self, obj, parent, mark_id: str, kind: str, source=None):
        obj.addProperty("App::PropertyLink", "Parent", "Pattern mark", "Owning pattern definition")
        obj.addProperty("App::PropertyString", "MarkID", "Pattern mark", "Stable mark ID")
        obj.addProperty(
            "App::PropertyEnumeration", "Kind", "Pattern mark", "Manufacturing mark kind"
        )
        obj.Kind = ["Stitch row", "Fold line", "Alignment mark"]
        obj.addProperty("App::PropertyLinkSub", "Source", "Pattern mark", "Linked fold edge")
        obj.addProperty("App::PropertyLink", "StitchSketch", "Stitch row", "Sketch path source")
        obj.addProperty("App::PropertyLength", "Pitch", "Stitch row", "Punch pitch")
        obj.addProperty("App::PropertyLength", "StartInset", "Stitch row", "First punch inset")
        obj.addProperty("App::PropertyLength", "EndInset", "Stitch row", "Last punch inset")
        obj.addProperty(
            "App::PropertyLength", "HoleDiameter", "Stitch row", "Optional cut-hole diameter"
        )
        obj.addProperty("App::PropertyLength", "X", "Alignment mark", "Piece-local X coordinate")
        obj.addProperty("App::PropertyLength", "Y", "Alignment mark", "Piece-local Y coordinate")
        obj.addProperty("App::PropertyLength", "HalfSize", "Alignment mark", "Half arm length")
        obj.addProperty("App::PropertyString", "ValidationError", "Pattern mark", "Recompute error")
        obj.Parent = parent
        obj.MarkID = mark_id
        obj.Kind = kind
        if source is not None:
            if kind == "Stitch row":
                obj.StitchSketch = source
            else:
                obj.Source = source
        obj.Pitch = 4
        obj.StartInset = 0
        obj.EndInset = 0
        obj.HoleDiameter = 0
        obj.X = 0
        obj.Y = 0
        obj.HalfSize = 1
        obj.ValidationError = ""
        obj.Label = mark_id
        obj.setEditorMode("ValidationError", 1)
        obj.Proxy = self
        _configure_view(obj)

    def execute(self, obj):
        try:
            if obj.Kind == "Alignment mark":
                mark = AlignmentMark(obj.MarkID, (float(obj.X), float(obj.Y)), float(obj.HalfSize))
                x, y = mark.center
                h = mark.half_size
                obj.Shape = Part.makeCompound(
                    (
                        Part.makeLine(App.Vector(x - h, y, 0), App.Vector(x + h, y, 0)),
                        Part.makeLine(App.Vector(x, y - h, 0), App.Vector(x, y + h, 0)),
                    )
                )
            elif obj.Kind == "Fold line":
                edge = _source_edge(obj)
                path = _edge_path(edge)
                if not isinstance(path.segments[0], Line):
                    raise ValueError(f"{obj.MarkID}: a fold line must be straight")
                FoldLine(obj.MarkID, path.segments[0])
                obj.Shape = _path_shape(path)
            else:
                path = _sketch_path(obj.Parent, obj.StitchSketch, obj.MarkID)
                if obj.HoleDiameter < 0:
                    raise ValueError(f"{obj.MarkID}: cut-hole diameter cannot be negative")
                row = _stitch_row(
                    obj.MarkID,
                    path,
                    pitch=float(obj.Pitch),
                    start_inset=float(obj.StartInset),
                    end_inset=float(obj.EndInset),
                    hole_diameter=float(obj.HoleDiameter),
                )
                dots = (
                    [Part.Vertex(_vector(point)) for point in row.points()]
                    if row.hole_diameter is None
                    else []
                )
                rings = (
                    [
                        Part.makeCircle(row.hole_diameter / 2, _vector(point))
                        for point in row.points()
                    ]
                    if row.hole_diameter is not None
                    else []
                )
                obj.Shape = Part.makeCompound([_path_shape(path), *dots, *rings])
            obj.Placement = obj.Parent.Placement
            obj.ViewObject.DrawStyle = {
                "Stitch row": "Dotted",
                "Fold line": "Dashed",
                "Alignment mark": "Solid",
            }[obj.Kind]
            obj.ValidationError = ""
        except Exception as exc:
            obj.Shape = Part.Shape()
            obj.ValidationError = str(exc)
            App.Console.PrintError(str(exc) + "\n")

    def onChanged(self, obj, prop):
        if prop == "MarkID" and obj.MarkID and obj.Label != obj.MarkID:
            obj.Label = obj.MarkID

    def onDocumentRestored(self, obj):
        _configure_view(obj)

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


def create_pattern_mark(doc, parent, mark_id: str, kind: str, source=None, **values):
    """Create one undoable editable mark linked to a pattern definition."""
    candidate = _candidate_mark(parent, mark_id, kind, source, values)
    preview_pattern_mark(_piece_from_parent(parent), "add", candidate)
    if any(
        getattr(existing, "Parent", None) == parent and getattr(existing, "MarkID", None) == mark_id
        for existing in doc.Objects
    ):
        raise ValueError(f"{parent.PieceName}: mark ID {mark_id!r} is already in use")
    doc.openTransaction("Add Pattern Mark")
    try:
        obj = doc.addObject("Part::FeaturePython", "PatternMark")
        PatternMark(obj, parent, mark_id, kind, source)
        for prop, value in values.items():
            if prop not in (
                "Pitch",
                "StartInset",
                "EndInset",
                "HoleDiameter",
                "X",
                "Y",
                "HalfSize",
            ):
                raise ValueError(f"unsupported pattern mark property {prop!r}")
            setattr(obj, prop, value)
        doc.recompute()
        if obj.ValidationError:
            raise ValueError(obj.ValidationError)
        doc.commitTransaction()
        return obj
    except Exception:
        doc.abortTransaction()
        raise


def edit_pattern_mark(doc, mark, replacement=None, **values):
    """Validate an ID-targeted candidate before applying one undoable edit."""
    parent = mark.Parent
    source = (
        replacement
        if replacement is not None
        else (mark.StitchSketch if mark.Kind == "Stitch row" else mark.Source)
    )
    current_values = {
        name: values.get(name, getattr(mark, name))
        for name in (
            "Pitch",
            "StartInset",
            "EndInset",
            "HoleDiameter",
            "X",
            "Y",
            "HalfSize",
        )
    }
    candidate = _candidate_mark(parent, mark.MarkID, mark.Kind, source, current_values)
    preview_pattern_mark(_piece_from_parent(parent), "edit", candidate)
    doc.openTransaction("Edit Pattern Mark")
    try:
        if replacement is not None:
            if mark.Kind == "Stitch row":
                mark.StitchSketch = replacement
            else:
                mark.Source = replacement
        for prop, value in values.items():
            setattr(mark, prop, value)
        doc.recompute()
        if mark.ValidationError:
            raise ValueError(mark.ValidationError)
        doc.commitTransaction()
    except Exception:
        doc.abortTransaction()
        raise
