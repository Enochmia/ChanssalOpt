"""Unit tests for parametric_hanok.exporter (Day 3 CAD verification gate)."""

from __future__ import annotations

import math
from pathlib import Path
import xml.etree.ElementTree as ET

import ezdxf
import pytest

from parametric_hanok.exporter import (
    LAYER_CENTERLINE,
    LAYER_FRAME,
    LAYER_LATTICE_CUT,
    export_dxf,
    export_dxf_bytes,
    export_svg,
    render_svg_string,
)
from parametric_hanok.lattice_symmetry import (
    WALLPAPER_SIX_CORE,
    PatternType,
    build_lattice_geometry,
)


def test_svg_export_true_millimeter_viewbox_and_xml_validity(tmp_path: Path) -> None:
    geom = build_lattice_geometry(
        PatternType.GWIGAP_SAL,
        window_w=1.0,
        window_h=1.5,
        frame_w=0.04,
        nx=6,
        ny=6,
        bar_w=0.016,
    )
    svg_path = tmp_path / "gwigap.svg"
    svg_text = export_svg(geom, svg_path, show_centerlines=True)

    assert svg_path.exists()
    assert svg_path.read_text(encoding="utf-8") == svg_text

    # Must parse as valid XML with exact mm physical size and viewBox
    root = ET.fromstring(svg_text)
    assert root.attrib["width"] == "1000.000mm"
    assert root.attrib["height"] == "1500.000mm"
    view_box = [float(v) for v in root.attrib["viewBox"].split()]
    assert len(view_box) == 4
    assert math.isclose(view_box[2], 1000.0, abs_tol=1e-3)
    assert math.isclose(view_box[3], 1500.0, abs_tol=1e-3)


def test_svg_laser_cut_mode_uses_hairline_no_fill() -> None:
    geom = build_lattice_geometry(
        PatternType.WAN_JA_SAL, window_w=1.0, window_h=1.2, nx=3, ny=4, bar_w=0.018
    )
    svg_text = render_svg_string(geom, laser_cut_mode=True)
    assert 'fill="none"' in svg_text
    assert 'stroke="#FF0000"' in svg_text


@pytest.mark.parametrize("pattern", WALLPAPER_SIX_CORE)
def test_dxf_export_roundtrip_and_layer_separation(
    tmp_path: Path, pattern: PatternType
) -> None:
    """Day 3 CAD gate: DXF re-parses cleanly via ezdxf.readfile with 3 layers."""
    geom = build_lattice_geometry(
        pattern=pattern,
        window_w=1.0,
        window_h=1.5,
        frame_w=0.04,
        nx=4,
        ny=6,
        bar_w=0.018,
    )
    dxf_path = tmp_path / f"{pattern.value}.dxf"
    export_dxf(geom, dxf_path, include_centerlines=True)
    assert dxf_path.exists()

    # Re-parse with ezdxf.readfile without errors
    doc = ezdxf.readfile(dxf_path)
    assert doc.dxfversion == "AC1032"  # R2018
    assert doc.header["$INSUNITS"] == 4  # Millimeters

    # All 3 required layers must exist
    for layer_name in (LAYER_FRAME, LAYER_LATTICE_CUT, LAYER_CENTERLINE):
        assert layer_name in doc.layers

    msp = doc.modelspace()
    frame_entities = list(msp.query(f'LWPOLYLINE[layer=="{LAYER_FRAME}"]'))
    cut_entities = list(msp.query(f'LWPOLYLINE[layer=="{LAYER_LATTICE_CUT}"]'))
    cl_entities = list(msp.query(f'LINE[layer=="{LAYER_CENTERLINE}"]'))

    # FRAME has outer + inner rectangle = 2 polylines
    assert len(frame_entities) == 2
    # LATTICE_CUT has 1 exterior + N glazing holes
    assert len(cut_entities) >= 1 + len(geom.glazing_holes)
    # CENTERLINE matches deduplicated centerlines
    assert len(cl_entities) == len(geom.centerlines)

    # All coordinates must stay within physical millimeter bounds [0, 1000] x [0, 1500]
    for poly in cut_entities:
        for x, y, *_ in poly.get_points():
            assert -1e-3 <= x <= 1000.0 + 1e-3
            assert -1e-3 <= y <= 1500.0 + 1e-3


def test_export_dxf_bytes_non_empty() -> None:
    geom = build_lattice_geometry(
        PatternType.TTI_SAL, window_w=0.8, window_h=1.2, nx=3, ny=4, bar_w=0.016
    )
    raw = export_dxf_bytes(geom)
    assert isinstance(raw, bytes)
    assert len(raw) > 500
    assert b"LATTICE_CUT" in raw
    assert b"CENTERLINE" in raw
