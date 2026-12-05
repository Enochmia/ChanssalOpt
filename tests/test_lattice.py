"""Unit tests for parametric_hanok.lattice_symmetry (Day 2 verification gate)."""

from __future__ import annotations

import pytest
from shapely.geometry import LineString

from parametric_hanok.lattice_symmetry import (
    WALLPAPER_SIX_CORE,
    PatternType,
    apply_affine_to_segments,
    build_lattice_geometry,
    deduplicate_edges,
    generate_lattice_centerlines,
    get_point_group_matrices,
    mat_reflect_x,
    mat_rotate,
)


def test_point_group_orders() -> None:
    """Verify exact symmetry group order for all 6 Korean wallpaper groups."""
    assert len(get_point_group_matrices("p2")) == 2
    assert len(get_point_group_matrices("pmm")) == 4
    assert len(get_point_group_matrices("cmm")) == 4
    assert len(get_point_group_matrices("p4")) == 4
    assert len(get_point_group_matrices("p4m")) == 8
    assert len(get_point_group_matrices("p6m", cx=0.0, cy=0.0)) == 12


def test_wanja_interlocking_squares_4fold_and_mirror_symmetry() -> None:
    """Traditional Wan-ja-sal (완자살) is invariant under 90-deg rotation and x-reflection."""
    lines = generate_lattice_centerlines(
        PatternType.WAN_JA_SAL, inner_box=(1.0, 1.0), nx=1, ny=1
    )
    segs = [(tuple(l.coords[0]), tuple(l.coords[-1])) for l in lines]

    def _canon_set(seg_list):
        out = set()
        for (x0, y0), (x1, y1) in seg_list:
            p0 = (round(x0, 5), round(y0, 5))
            p1 = (round(x1, 5), round(y1, 5))
            out.add((p0, p1) if p0 < p1 else (p1, p0))
        return out

    base = _canon_set(segs)
    rot90 = _canon_set(apply_affine_to_segments(segs, mat_rotate(90.0, 0.5, 0.5)))
    refx = _canon_set(apply_affine_to_segments(segs, mat_reflect_x(0.5)))

    assert len(base) > 0
    assert rot90 == base
    assert refx == base


def test_bitsal_is_pure_diagonal_and_distinct_from_gyeokja_bitsal() -> None:
    """Bit-sal (빗살) has zero orthogonal crossbars; Gyeokja-bit-sal has both."""
    bit = build_lattice_geometry(
        PatternType.BIT_SAL, window_w=1.0, window_h=1.5, frame_w=0.04, nx=4, ny=6, bar_w=0.018
    )
    gyeokja = build_lattice_geometry(
        PatternType.GYEOKJA_BIT_SAL, window_w=1.0, window_h=1.5, frame_w=0.04, nx=4, ny=6, bar_w=0.018
    )

    for line in bit.centerlines:
        (x0, y0), (x1, y1) = line.coords[0], line.coords[-1]
        assert abs(x1 - x0) > 1e-6 and abs(y1 - y0) > 1e-6

    has_ortho = any(
        abs(l.coords[-1][0] - l.coords[0][0]) < 1e-6 or abs(l.coords[-1][1] - l.coords[0][1]) < 1e-6
        for l in gyeokja.centerlines
    )
    has_diag = any(
        abs(l.coords[-1][0] - l.coords[0][0]) > 1e-6 and abs(l.coords[-1][1] - l.coords[0][1]) > 1e-6
        for l in gyeokja.centerlines
    )
    assert has_ortho and has_diag
    assert gyeokja.l_g > bit.l_g


def test_jeongja_has_no_frame_boundary_notches() -> None:
    """Jeong-ja-sal must not place centerlines collinearly on the outer Ulgeomi frame."""
    res = build_lattice_geometry(
        PatternType.JEONG_JA_SAL, window_w=1.0, window_h=1.5, frame_w=0.04, nx=4, ny=6, bar_w=0.018
    )
    # 4x6 grid has exactly 24 rectangular glazing holes
    assert len(res.glazing_holes) == 24
    # No centerline may lie collinearly along the inner Ulgeomi frame edges
    x0, y0, x1, y1 = res.inner_box.bounds
    for line in res.centerlines:
        xs = [c[0] for c in line.coords]
        ys = [c[1] for c in line.coords]
        assert not (
            all(abs(x - x0) < 1e-7 for x in xs)
            or all(abs(x - x1) < 1e-7 for x in xs)
            or all(abs(y - y0) < 1e-7 for y in ys)
            or all(abs(y - y1) < 1e-7 for y in ys)
        )
    # Exact 4-way symmetry: all 8 interior holes match and all 4 corner holes match
    areas = sorted(h.area for h in res.glazing_holes)
    assert max(areas[:8]) - min(areas[:8]) < 1e-6
    assert max(areas[-4:]) - min(areas[-4:]) < 1e-6


def test_aja_is_distinct_from_ttisal() -> None:
    """A-ja-sal (아자살) and Tti-sal (띠살) are separate patterns with distinct metrics."""
    tti = build_lattice_geometry(
        PatternType.TTI_SAL, window_w=1.0, window_h=1.5, frame_w=0.04, nx=4, ny=2, bar_w=0.018
    )
    aja = build_lattice_geometry(
        PatternType.A_JA_SAL, window_w=1.0, window_h=1.5, frame_w=0.04, nx=2, ny=2, bar_w=0.018
    )
    assert tti.is_connected and aja.is_connected
    assert len(aja.glazing_holes) != len(tti.glazing_holes) or abs(aja.l_g - tti.l_g) > 0.5


def test_deduplicate_edges_removes_reversed_and_duplicate_segments() -> None:
    lines = [
        LineString([(0.0, 0.0), (1.0, 0.0)]),
        LineString([(1.0, 0.0), (0.0, 0.0)]),           # reversed duplicate
        LineString([(0.0, 0.0), (1.0 + 1e-8, 0.0)]),   # within 1e-4 mm tolerance
        LineString([(0.5, 0.5), (0.5, 0.5)]),           # zero-length degenerate
        LineString([(0.0, 0.0), (0.0, 1.0)]),           # distinct segment
    ]
    dedup = deduplicate_edges(lines, tol_mm=1e-4)
    assert len(dedup) == 2


@pytest.mark.parametrize("pattern", list(PatternType))
def test_all_patterns_day2_verification_gate(pattern: PatternType) -> None:
    """Day 2 gate: 0 floating segments, 0 duplicate edges, |A_f + A_g - A_tot| < 1e-6."""
    nx, ny = (2, 3) if pattern is PatternType.WAN_JA_SAL else (4, 6)
    res = build_lattice_geometry(
        pattern=pattern,
        window_w=1.0,
        window_h=1.5,
        frame_w=0.04,
        nx=nx,
        ny=ny,
        bar_w=0.018,
    )

    # Zero floating wood segments and single connected wood polygon
    assert res.floating_component_count == 0
    assert res.is_connected

    # Exact area conservation: |A_f + A_g - A_tot| < 1e-6 m^2
    assert abs((res.A_f + res.A_g) - res.A_tot) < 1e-6
    assert 0.0 < res.A_f < res.A_tot
    assert 0.0 < res.A_g < res.A_tot
    assert res.l_g > 0.0
    assert len(res.glazing_holes) > 0

    # Zero duplicate edges remaining in final centerlines
    re_dedup = deduplicate_edges(res.centerlines, tol_mm=1e-4)
    assert len(re_dedup) == len(res.centerlines)

    # All centerlines strictly inside inner frame box (no overhang past Ulgeomi)
    for line in res.centerlines:
        assert res.inner_box.buffer(1e-7).covers(line)


def test_gwigap_p6m_has_longer_thermal_bridge_perimeter_than_ttisal_pmm() -> None:
    """Verify geometric basis for EN ISO 10077-1 differentiation: p6m l_g > pmm l_g."""
    tti = build_lattice_geometry(
        PatternType.TTI_SAL, window_w=1.0, window_h=1.5, frame_w=0.04, nx=4, ny=6, bar_w=0.018
    )
    gwigap = build_lattice_geometry(
        PatternType.GWIGAP_SAL, window_w=1.0, window_h=1.5, frame_w=0.04, nx=8, ny=6, bar_w=0.014
    )

    assert gwigap.l_g > tti.l_g
    assert len(gwigap.glazing_holes) > len(tti.glazing_holes)


def test_six_core_patterns_distinct() -> None:
    assert len(WALLPAPER_SIX_CORE) == 6
    assert len(set(WALLPAPER_SIX_CORE)) == 6
    groups = {p.wallpaper_group for p in WALLPAPER_SIX_CORE}
    assert groups == {"pmm", "cmm", "p4m", "p6m"}
