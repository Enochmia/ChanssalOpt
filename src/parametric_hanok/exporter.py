"""Laser/CNC-ready true-millimeter SVG and multi-layer DXF CAD exporter.

Translates verified Shapely geometries from ``lattice_symmetry.py`` (meters)
into fabrication-ready millimeter CAD artifacts:

- **True-Millimeter SVG (``drawsvg``, MIT):** Writes outer frame boundaries and
  glazing hole cut paths directly from Shapely polygons with explicit numeric
  ``viewBox`` and physical ``width``/``height`` in ``mm`` (avoiding ``ezdxf``'s
  ``SVGBackend`` integer coordinate compression).
- **Multi-Layer DXF R2018 (``ezdxf``, MIT):** Produces millimeter DXF drawings
  (``$INSUNITS = 4``) with strict layer separation:
  - ``FRAME``: outer *Ulgeomi* boundary and inner aperture reference box
  - ``LATTICE_CUT``: boolean-unioned wood exterior & interior cutout rings
  - ``CENTERLINE``: deduplicated joinery reference axes
"""

from __future__ import annotations

import io
from pathlib import Path
import re
from typing import Sequence

import drawsvg as draw
import ezdxf
from ezdxf import units as dxf_units
from shapely.geometry import Polygon

from parametric_hanok.lattice_symmetry import LatticeGeometryResult

M_TO_MM: float = 1000.0

LAYER_FRAME: str = "FRAME"
LAYER_LATTICE_CUT: str = "LATTICE_CUT"
LAYER_CENTERLINE: str = "CENTERLINE"


def _iter_polygons(geom) -> list[Polygon]:
    """Normalize a Shapely Polygon or MultiPolygon into a list of Polygons."""
    if geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    if hasattr(geom, "geoms"):
        return [g for g in geom.geoms if g.geom_type == "Polygon" and not g.is_empty]
    return []


def _ring_to_svg_mm(
    coords: Sequence[tuple[float, ...]],
    window_h_m: float,
) -> list[tuple[float, float]]:
    """Convert meter coordinates (y-up) to SVG millimeter coordinates (y-down)."""
    return [
        (float(pt[0]) * M_TO_MM, (window_h_m - float(pt[1])) * M_TO_MM)
        for pt in coords
    ]


def _ring_to_dxf_mm(coords: Sequence[tuple[float, ...]]) -> list[tuple[float, float]]:
    """Convert meter coordinates (y-up) to CAD millimeter coordinates (y-up)."""
    pts = [(float(pt[0]) * M_TO_MM, float(pt[1]) * M_TO_MM) for pt in coords]
    # Remove duplicate closing vertex since LWPOLYLINE sets close=True
    if len(pts) >= 2 and pts[0] == pts[-1]:
        pts = pts[:-1]
    return pts


def _append_ring_to_svg_path(path: draw.Path, pts_mm: Sequence[tuple[float, float]]) -> None:
    """Append a closed polygon ring (M ... L ... Z) to a ``drawsvg.Path``."""
    if len(pts_mm) < 3:
        return
    # Drop redundant closing vertex if already matching start
    ring = pts_mm[:-1] if pts_mm[0] == pts_mm[-1] else pts_mm
    if len(ring) < 3:
        return
    path.M(round(ring[0][0], 4), round(ring[0][1], 4))
    for x, y in ring[1:]:
        path.L(round(x, 4), round(y, 4))
    path.Z()


def render_svg_string(
    geom: LatticeGeometryResult,
    *,
    show_centerlines: bool = False,
    laser_cut_mode: bool = False,
    wood_fill: str = "#C89D66",
    stroke_color: str = "#2B1B0E",
    stroke_width_mm: float = 0.6,
    centerline_color: str = "#1F6FEB",
) -> str:
    """Render a true-millimeter SVG string from ``LatticeGeometryResult``.

    Parameters
    ----------
    geom:
        Verified lattice geometry in meters.
    show_centerlines:
        If ``True``, overlays deduplicated joinery centerlines as dashed strokes.
    laser_cut_mode:
        If ``True``, renders stroke-only hairline paths (``fill="none"``,
        ``stroke="#FF0000"``, ``stroke_width=0.1 mm``) suitable for laser cutters.
    wood_fill:
        Fill color for wood lattice preview mode (ignored in ``laser_cut_mode``).
    stroke_color:
        Cut contour stroke color in preview mode.
    stroke_width_mm:
        Contour stroke width in millimeters in preview mode.
    centerline_color:
        Stroke color for optional joinery centerlines.

    Returns
    -------
    str
        UTF-8 SVG markup with physical ``mm`` width/height and matching ``viewBox``.
    """
    w_mm = geom.window_w * M_TO_MM
    h_mm = geom.window_h * M_TO_MM

    d = draw.Drawing(w_mm, h_mm, origin=(0, 0))

    fill = "none" if laser_cut_mode else wood_fill
    stroke = "#FF0000" if laser_cut_mode else stroke_color
    sw = 0.1 if laser_cut_mode else stroke_width_mm

    wood_group = draw.Group(id="LATTICE_CUT")
    for poly in _iter_polygons(geom.wood_polygon):
        path = draw.Path(
            fill=fill,
            stroke=stroke,
            stroke_width=sw,
            fill_rule="evenodd",
        )
        _append_ring_to_svg_path(
            path, _ring_to_svg_mm(list(poly.exterior.coords), geom.window_h)
        )
        for interior in poly.interiors:
            _append_ring_to_svg_path(
                path, _ring_to_svg_mm(list(interior.coords), geom.window_h)
            )
        wood_group.append(path)
    d.append(wood_group)

    if show_centerlines and geom.centerlines:
        cl_group = draw.Group(id="CENTERLINE")
        for line in geom.centerlines:
            coords = list(line.coords)
            if len(coords) < 2:
                continue
            pts = _ring_to_svg_mm(coords, geom.window_h)
            for idx in range(len(pts) - 1):
                cl_group.append(
                    draw.Line(
                        round(pts[idx][0], 4),
                        round(pts[idx][1], 4),
                        round(pts[idx + 1][0], 4),
                        round(pts[idx + 1][1], 4),
                        stroke=centerline_color,
                        stroke_width=0.35 if not laser_cut_mode else 0.1,
                        stroke_dasharray="4,3",
                    )
                )
        d.append(cl_group)

    svg_text = d.as_svg()
    # Attach explicit physical millimeter units to root <svg> width/height while
    # preserving drawsvg's exact numeric viewBox="0 0 {w_mm} {h_mm}".
    def _set_mm_dims(match: re.Match[str]) -> str:
        tag = match.group(0)
        tag = re.sub(r'\bwidth="[^"]*"', f'width="{w_mm:.3f}mm"', tag, count=1)
        tag = re.sub(r'\bheight="[^"]*"', f'height="{h_mm:.3f}mm"', tag, count=1)
        return tag

    return re.sub(r"<svg\b[^>]*>", _set_mm_dims, svg_text, count=1)


def export_svg(
    geom: LatticeGeometryResult,
    filepath: str | Path,
    *,
    show_centerlines: bool = False,
    laser_cut_mode: bool = False,
    wood_fill: str = "#C89D66",
    stroke_color: str = "#2B1B0E",
    stroke_width_mm: float = 0.6,
) -> str:
    """Write a true-millimeter SVG file to ``filepath`` and return the SVG text."""
    svg_text = render_svg_string(
        geom,
        show_centerlines=show_centerlines,
        laser_cut_mode=laser_cut_mode,
        wood_fill=wood_fill,
        stroke_color=stroke_color,
        stroke_width_mm=stroke_width_mm,
    )
    out_path = Path(filepath)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(svg_text, encoding="utf-8")
    return svg_text


def build_dxf_document(
    geom: LatticeGeometryResult,
    *,
    include_centerlines: bool = True,
) -> ezdxf.document.Drawing:
    """Construct an in-memory multi-layer DXF R2018 document in millimeters."""
    doc = ezdxf.new("R2018", setup=True)
    doc.units = dxf_units.MM
    doc.header["$INSUNITS"] = 4  # Millimeters

    # Define strict fabrication layers with standard AutoCAD ACI colors
    doc.layers.add(LAYER_FRAME, color=7)         # White / Black
    doc.layers.add(LAYER_LATTICE_CUT, color=1)   # Red (CNC / laser cut contours)
    if "DASHED" in doc.linetypes:
        doc.layers.add(LAYER_CENTERLINE, color=5, linetype="DASHED")  # Blue
    else:
        doc.layers.add(LAYER_CENTERLINE, color=5)

    msp = doc.modelspace()

    # 1. FRAME layer: outer Ulgeomi frame + inner aperture box
    outer_pts = _ring_to_dxf_mm(list(geom.outer_frame.exterior.coords))
    if len(outer_pts) >= 3:
        msp.add_lwpolyline(outer_pts, close=True, dxfattribs={"layer": LAYER_FRAME})

    inner_pts = _ring_to_dxf_mm(list(geom.inner_box.exterior.coords))
    if len(inner_pts) >= 3:
        msp.add_lwpolyline(inner_pts, close=True, dxfattribs={"layer": LAYER_FRAME})

    # 2. LATTICE_CUT layer: boolean-unioned wood exterior & glazing hole rings
    for poly in _iter_polygons(geom.wood_polygon):
        ext_pts = _ring_to_dxf_mm(list(poly.exterior.coords))
        if len(ext_pts) >= 3:
            msp.add_lwpolyline(
                ext_pts, close=True, dxfattribs={"layer": LAYER_LATTICE_CUT}
            )
        for interior in poly.interiors:
            hole_pts = _ring_to_dxf_mm(list(interior.coords))
            if len(hole_pts) >= 3:
                msp.add_lwpolyline(
                    hole_pts, close=True, dxfattribs={"layer": LAYER_LATTICE_CUT}
                )

    # 3. CENTERLINE layer: deduplicated joinery reference axes
    if include_centerlines:
        for line in geom.centerlines:
            coords = list(line.coords)
            for idx in range(len(coords) - 1):
                p0 = (float(coords[idx][0]) * M_TO_MM, float(coords[idx][1]) * M_TO_MM)
                p1 = (
                    float(coords[idx + 1][0]) * M_TO_MM,
                    float(coords[idx + 1][1]) * M_TO_MM,
                )
                msp.add_line(p0, p1, dxfattribs={"layer": LAYER_CENTERLINE})

    return doc


def export_dxf(
    geom: LatticeGeometryResult,
    filepath: str | Path,
    *,
    include_centerlines: bool = True,
) -> None:
    """Write a multi-layered millimeter DXF R2018 file to ``filepath``."""
    doc = build_dxf_document(geom, include_centerlines=include_centerlines)
    out_path = Path(filepath)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(out_path)


def export_dxf_bytes(
    geom: LatticeGeometryResult,
    *,
    include_centerlines: bool = True,
) -> bytes:
    """Serialize a multi-layered millimeter DXF R2018 document to UTF-8 bytes."""
    doc = build_dxf_document(geom, include_centerlines=include_centerlines)
    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")
