"""FreeCAD document object and Part-kernel validation for flat patterns."""

from __future__ import annotations

import uuid

import FreeCAD as App
import Part

from .core.patterns import PatternMetadata

_PLANE_TOLERANCE_MM = 1e-7


class PatternGeometryError(ValueError):
    """The selected source cannot define one valid planar pattern piece."""


def _piece_context(source) -> str:
    return str(getattr(source, "Label", "Pattern piece")) or "Pattern piece"


def _source_shape_in_world(source, subname=None):
    """Get a copy with document/link placements applied by FreeCAD."""
    try:
        options = {"transform": True, "needSubElement": subname is not None}
        if subname is not None:
            options["subname"] = subname
        shape = Part.getShape(source, **options)
    except Exception as exc:
        raise PatternGeometryError(
            f"{_piece_context(source)}: cannot read source geometry ({exc})"
        ) from exc
    if shape.isNull():
        raise PatternGeometryError(f"{_piece_context(source)}: source has no geometry")
    return shape


def _closed_wires(shape, source):
    context = _piece_context(source)
    faces = list(shape.Faces)
    if faces:
        if len(faces) != 1:
            raise PatternGeometryError(f"{context}: source must contain exactly one planar face")
        face = faces[0]
        wires = list(face.Wires)
    else:
        wires = list(shape.Wires)
        if not wires and shape.Edges:
            try:
                groups = Part.sortEdges(list(shape.Edges))
                wires = [Part.Wire(group) for group in groups]
            except Exception as exc:
                raise PatternGeometryError(
                    f"{context}: source edges do not form closed contours ({exc})"
                ) from exc

    if not wires:
        raise PatternGeometryError(f"{context}: source has no outline wires")
    for index, wire in enumerate(wires, start=1):
        if not wire.isClosed():
            raise PatternGeometryError(
                f"{context}: contour {index} is open; close every outline and cutout"
            )
        if not wire.isValid():
            raise PatternGeometryError(f"{context}: contour {index} is invalid")
    return wires


def _reject_touching_contours(wires, source):
    context = _piece_context(source)
    for first_index, first in enumerate(wires):
        for second_index in range(first_index + 1, len(wires)):
            second = wires[second_index]
            try:
                distance = first.distToShape(second)[0]
            except Exception as exc:
                raise PatternGeometryError(
                    f"{context}: could not check contours {first_index + 1} and "
                    f"{second_index + 1} for contact ({exc})"
                ) from exc
            if distance <= _PLANE_TOLERANCE_MM:
                raise PatternGeometryError(
                    f"{context}: contours {first_index + 1} and {second_index + 1} "
                    "touch or intersect; keep cutouts separate from the outer outline"
                )


def _make_valid_face(wires, source):
    context = _piece_context(source)
    try:
        candidate = Part.makeFace(wires, "Part::FaceMakerBullseye")
    except Exception as exc:
        raise PatternGeometryError(
            f"{context}: contours must be coplanar, non-touching, and non-self-intersecting ({exc})"
        ) from exc

    faces = [candidate] if candidate.ShapeType == "Face" else list(candidate.Faces)
    if len(faces) != 1:
        raise PatternGeometryError(
            f"{context}: contours must contain one outer outline and zero or more cutouts"
        )
    face = faces[0]
    if face.isNull() or face.ShapeType != "Face" or not face.isValid():
        raise PatternGeometryError(
            f"{context}: contours do not form one valid planar outline with optional cutouts"
        )
    if face.Surface.TypeId != "Part::GeomPlane":
        raise PatternGeometryError(f"{context}: pattern outline must be planar")
    return face


def _transform_face(face, matrix, source):
    """Transform edge curves with FreeCAD and rebuild a face with identity placement."""
    context = _piece_context(source)
    transformed_wires = []
    try:
        for wire in face.Wires:
            transformed_edges = []
            for edge in wire.Edges:
                curve = edge.Curve.copy()
                curve.transform(matrix)
                transformed_edge = Part.Edge(
                    curve, edge.FirstParameter, edge.LastParameter
                )
                if edge.Orientation == "Reversed":
                    transformed_edge.reverse()
                transformed_edges.append(transformed_edge)
            transformed_wires.append(Part.Wire(transformed_edges))
        result = Part.makeFace(transformed_wires, "Part::FaceMakerBullseye")
    except Exception as exc:
        raise PatternGeometryError(
            f"{context}: could not transform the planar outline into piece-local coordinates ({exc})"
        ) from exc

    faces = [result] if result.ShapeType == "Face" else list(result.Faces)
    if len(faces) != 1 or not faces[0].isValid():
        raise PatternGeometryError(
            f"{context}: transformed outline did not produce one valid pattern face"
        )
    return faces[0]


def _local_xy_face_and_placement(face, source):
    """Return local XY geometry and the placement back onto its source plane."""
    context = _piece_context(source)
    try:
        u_min, u_max, v_min, v_max = face.ParameterRange
        normal = face.normalAt((u_min + u_max) / 2, (v_min + v_max) / 2)
        if normal.Length <= _PLANE_TOLERANCE_MM:
            raise ValueError("face has a zero normal")
        normal.normalize()
        if getattr(source, "TypeId", "") == "Sketcher::SketchObject":
            rotation = source.Placement.Rotation.inverted()
        else:
            rotation = App.Rotation(normal, App.Vector(0, 0, 1))
        center = face.CenterOfMass
        world_to_frame = App.Placement(
            -rotation.multVec(center),
            rotation,
        )
        oriented = _transform_face(face, world_to_frame.toMatrix(), source)
        bounds = oriented.BoundBox
        shift_to_origin = App.Placement(
            App.Vector(-bounds.XMin, -bounds.YMin, -bounds.ZMin), App.Rotation()
        )
        to_local = shift_to_origin.multiply(world_to_frame)
        result = _transform_face(face, to_local.toMatrix(), source)
        source_placement = to_local.inverse()
    except Exception as exc:
        raise PatternGeometryError(
            f"{context}: could not map the planar outline into piece-local XY ({exc})"
        ) from exc

    if not result.isValid() or result.ShapeType != "Face":
        raise PatternGeometryError(f"{context}: local pattern face is invalid")
    if (
        abs(result.BoundBox.ZMin) > _PLANE_TOLERANCE_MM
        or abs(result.BoundBox.ZMax) > _PLANE_TOLERANCE_MM
    ):
        raise PatternGeometryError(f"{context}: local pattern is not on XY")
    return result, source_placement


def _validated_local_pattern(source, subname=None):
    """Return validated piece-local geometry and its source-plane placement."""
    shape = _source_shape_in_world(source, subname)
    wires = _closed_wires(shape, source)
    _reject_touching_contours(wires, source)
    face = _make_valid_face(wires, source)
    return _local_xy_face_and_placement(face, source)


class PatternDefinition:
    """Parametric document feature holding a linked source and local cut face."""

    def __init__(self, obj, source, *, piece_name: str, subname=None):
        obj.addProperty("App::PropertyLinkSub", "Source", "Pattern", "Linked source geometry")
        obj.addProperty("App::PropertyString", "PieceID", "Pattern", "Stable definition ID")
        obj.addProperty("App::PropertyString", "PieceName", "Pattern", "Pattern piece name")
        obj.addProperty("App::PropertyEnumeration", "ReferenceFace", "Pattern", "Reference side")
        obj.ReferenceFace = ["grain", "flesh"]
        obj.addProperty("App::PropertyInteger", "Quantity", "Pattern", "Number of cuts")
        obj.addProperty("App::PropertyLength", "MaterialThickness", "Pattern", "Leather thickness")
        obj.addProperty("App::PropertyBool", "Mirrored", "Pattern", "Label as a mirrored cut")
        obj.addProperty(
            "App::PropertyString",
            "ValidationError",
            "Pattern",
            "Last source geometry validation error",
        )

        obj.Source = (source, [subname] if subname else [])
        obj.PieceID = uuid.uuid4().hex
        obj.PieceName = piece_name
        obj.ReferenceFace = "grain"
        obj.Quantity = 1
        obj.MaterialThickness = 1.0
        obj.Mirrored = False
        obj.ValidationError = ""
        obj.Label = piece_name
        obj.setEditorMode("PieceID", 1)
        obj.setEditorMode("ValidationError", 1)
        obj.Proxy = self

    def execute(self, obj):
        source = None
        try:
            source, subnames = obj.Source
            subname = subnames[0] if subnames else None
            shape, placement = _validated_local_pattern(source, subname)
            # Clear the old object placement before replacing local geometry.
            # Otherwise a recompute can carry the previous plane transform
            # into the new shape before applying the refreshed placement.
            obj.Placement = App.Placement()
            obj.Shape = shape
            obj.Placement = placement
            obj.ValidationError = ""
        except PatternGeometryError as exc:
            obj.Shape = Part.Shape()
            obj.ValidationError = str(exc)
            App.Console.PrintError(f"{exc}\n")
        except Exception as exc:
            message = f"{_piece_context(source)}: pattern recompute failed ({exc})"
            obj.Shape = Part.Shape()
            obj.ValidationError = message
            App.Console.PrintError(f"{message}\n")

    def onChanged(self, obj, property_name):
        if property_name == "PieceName" and obj.PieceName and obj.Label != obj.PieceName:
            obj.Label = obj.PieceName

    @staticmethod
    def metadata(obj):
        """Return the validated host-independent metadata contract."""
        return PatternMetadata(
            piece_id=obj.PieceID,
            name=obj.PieceName,
            face=obj.ReferenceFace,
            thickness=float(obj.MaterialThickness),
            quantity=obj.Quantity,
            mirrored=obj.Mirrored,
        )

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


def create_pattern_definition(doc, source, subname=None):
    """Validate first, then add a single undoable definition to ``doc``."""
    local_shape, source_placement = _validated_local_pattern(source, subname)
    name = _piece_context(source).strip()
    if not name:
        raise PatternGeometryError("Pattern piece name must not be blank")

    doc.openTransaction("Create Pattern")
    try:
        obj = doc.addObject("Part::FeaturePython", "PatternDefinition")
        PatternDefinition(obj, source, piece_name=name, subname=subname)
        obj.ViewObject.Proxy = 0
        obj.Shape = local_shape
        obj.Placement = source_placement
        obj.ViewObject.ShapeColor = (0.82, 0.62, 0.34)
        obj.ViewObject.LineColor = (0.15, 0.12, 0.08)
        doc.recompute()
        doc.commitTransaction()
    except Exception:
        doc.abortTransaction()
        raise
    return obj
