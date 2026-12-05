"""Unit tests for parametric_hanok.joinery_3d (Phase 2 3D-printable joinery gate)."""

from __future__ import annotations

import io
import json
from pathlib import Path
import zipfile

import pytest

trimesh = pytest.importorskip("trimesh")
pytest.importorskip("mapbox_earcut")
pytest.importorskip("manifold3d")

from parametric_hanok.joinery_3d import (
    JoineryMode,
    JoinerySpec,
    PrinterSpec,
    build_dovetail_mortise_polygon,
    build_dovetail_tenon_polygon,
    build_modular_print_package,
    compute_tile_grid,
    export_modular_stl_zip,
)
from parametric_hanok.lattice_symmetry import (
    WALLPAPER_SIX_CORE,
    PatternType,
    build_lattice_geometry,
)


def test_tile_grid_respects_small_180mm_bed_and_seam_parity() -> None:
    printer = PrinterSpec(bed_x_mm=180.0, bed_y_mm=180.0, bed_z_mm=180.0, bed_margin_mm=5.0)
    joinery = JoinerySpec(scale_factor=0.5, dovetail_depth_mm=6.0)

    # 1.0 x 1.5 m window at 1:2 scale = 500 x 750 mm -> must split into multiple tiles
    tiles, rows, cols = compute_tile_grid(1.0, 1.5, printer, joinery)
    assert cols >= 3
    assert rows >= 5
    assert len(tiles) == rows * cols

    tile_map = {(t.row, t.col): t for t in tiles}
    for (r, c), t in tile_map.items():
        # Perimeter seams must be "none"
        if c == 0:
            assert t.seams["west"] == "none"
        if c == cols - 1:
            assert t.seams["east"] == "none"
        if r == 0:
            assert t.seams["south"] == "none"
        if r == rows - 1:
            assert t.seams["north"] == "none"
        # Mating interior seams must have exact male <-> female parity
        if c < cols - 1:
            assert t.seams["east"] == "male"
            assert tile_map[(r, c + 1)].seams["west"] == "female"
        if r < rows - 1:
            assert t.seams["north"] == "male"
            assert tile_map[(r + 1, c)].seams["south"] == "female"


def test_dovetail_tenon_and_mortise_have_positive_fdm_clearance_and_wedge_lock() -> None:
    joinery = JoinerySpec(
        clearance_mm=0.22,
        dovetail_depth_mm=6.0,
        dovetail_neck_mm=5.0,
        dovetail_head_mm=8.5,
    )
    assert joinery.dovetail_head_mm > joinery.dovetail_neck_mm

    # East male tenon at x=100 vs West female mortise at x=100
    tenon = build_dovetail_tenon_polygon("east", 100.0, 50.0, joinery)
    mortise = build_dovetail_mortise_polygon("west", 100.0, 50.0, joinery)

    # Mortise strictly encloses the protruding portion of the tenon (positive FDM clearance)
    protruding_tenon = tenon.intersection(mortise.envelope)
    assert mortise.contains(tenon.buffer(-0.05))
    assert mortise.area > protruding_tenon.area


@pytest.mark.parametrize("pattern", WALLPAPER_SIX_CORE)
def test_all_six_patterns_sliding_dovetail_fit_180mm_bed_and_are_watertight(
    pattern: PatternType,
) -> None:
    """Gate 1 & 2: All 6 core patterns fit 180x180 mm bed and yield watertight STLs."""
    geom = build_lattice_geometry(
        pattern=pattern,
        window_w=1.0,
        window_h=1.5,
        frame_w=0.04,
        nx=4,
        ny=6,
        bar_w=0.018,
    )
    printer = PrinterSpec(bed_x_mm=180.0, bed_y_mm=180.0, bed_z_mm=180.0)
    joinery = JoinerySpec(
        mode=JoineryMode.SLIDING_DOVETAIL,
        scale_factor=0.25,  # 250 x 375 mm study model -> 2 x 3 = 6 tiles
        depth_mm=12.0,
    )
    pkg = build_modular_print_package(geom, printer=printer, joinery=joinery)

    assert pkg.cols >= 2 and pkg.rows >= 2
    for tm in pkg.tiles:
        assert tm.fits_bed
        assert tm.is_watertight
        assert tm.volume_mm3 > 0.0
        assert tm.bbox_mm[0] <= printer.bed_x_mm + 1e-3
        assert tm.bbox_mm[1] <= printer.bed_y_mm + 1e-3
        assert tm.bbox_mm[2] <= printer.bed_z_mm + 1e-3

        # Round-trip reload via trimesh.load
        reloaded = trimesh.load(io.BytesIO(tm.stl_bytes), file_type="stl")
        assert reloaded.is_watertight


def test_halflap_dovetail_mode_is_watertight_and_exports_valid_zip(tmp_path: Path) -> None:
    """Gate 2 & 4: 2-layer Banteok + Jumeokjang mode is watertight with valid ZIP/manifest."""
    geom = build_lattice_geometry(
        pattern=PatternType.GWIGAP_SAL,
        window_w=1.0,
        window_h=1.5,
        frame_w=0.04,
        nx=5,
        ny=6,
        bar_w=0.018,
    )
    printer = PrinterSpec(bed_x_mm=180.0, bed_y_mm=180.0, bed_z_mm=180.0)
    joinery = JoinerySpec(
        mode=JoineryMode.HALFLAP_DOVETAIL,
        scale_factor=0.25,
        depth_mm=14.0,
        clearance_mm=0.22,
    )
    zip_path = tmp_path / "gwigap_halflap.zip"
    pkg = export_modular_stl_zip(geom, zip_path, printer=printer, joinery=joinery)

    assert zip_path.exists()
    for tm in pkg.tiles:
        assert tm.fits_bed
        assert tm.is_watertight
        assert tm.volume_mm3 > 0.0

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        assert "assembly_manifest.json" in names
        stl_files = [n for n in names if n.endswith(".stl")]
        assert len(stl_files) == pkg.rows * pkg.cols

        manifest = json.loads(zf.read("assembly_manifest.json").decode("utf-8"))
        assert manifest["pattern"] == "p6m"
        assert manifest["joinery_mm"]["mode"] == "halflap_dovetail"
        assert len(manifest["tiles"]) == pkg.rows * pkg.cols


def test_tiny_scale_raises_clear_value_error() -> None:
    printer = PrinterSpec(bed_x_mm=180.0, bed_y_mm=180.0, bed_z_mm=180.0)
    # 1.0 x 1.5 m at scale 0.02 -> 20 x 30 mm (single tile OK, but tiny bed forcing split must raise)
    small_bed = PrinterSpec(bed_x_mm=45.0, bed_y_mm=45.0, bed_z_mm=180.0)
    joinery = JoinerySpec(scale_factor=0.05, dovetail_depth_mm=6.0)
    with pytest.raises(ValueError):
        compute_tile_grid(1.0, 1.5, small_bed, joinery)
    # Single tile at scale 0.10 (100 x 150 mm) on 180 mm bed is valid (1x1)
    tiles, r, c = compute_tile_grid(1.0, 1.5, printer, JoinerySpec(scale_factor=0.10))
    assert (r, c) == (1, 1) and len(tiles) == 1


def test_halflap_dovetail_multitile_preserves_positive_z_clearance_on_middle_tiles() -> None:
    """Middle tiles with both female west/south and male east/north seams must retain Z clearance."""
    geom = build_lattice_geometry(
        pattern=PatternType.JEONG_JA_SAL,
        window_w=1.0,
        window_h=0.6,
        frame_w=0.04,
        nx=4,
        ny=3,
        bar_w=0.018,
    )
    printer = PrinterSpec(bed_x_mm=180.0, bed_y_mm=180.0, bed_z_mm=180.0)
    joinery = JoinerySpec(
        mode=JoineryMode.HALFLAP_DOVETAIL,
        scale_factor=0.40,  # 400 x 240 mm -> cols >= 3, rows >= 2 (guarantees middle tiles)
        depth_mm=14.0,
        clearance_mm=0.22,
        dovetail_depth_mm=6.0,
    )
    pkg = build_modular_print_package(geom, printer=printer, joinery=joinery)
    assert pkg.cols >= 3 and pkg.rows >= 2

    half_d = 0.5 * joinery.depth_mm
    z_clear = min(0.20, joinery.clearance_mm)
    lip = max(0.5, 0.5 * joinery.dovetail_depth_mm - joinery.clearance_mm)

    tile_map = {(tm.spec.row, tm.spec.col): tm for tm in pkg.tiles}
    for tm in pkg.tiles:
        assert tm.is_watertight
        assert tm.fits_bed

    for r in range(pkg.rows):
        for c in range(pkg.cols - 1):
            left = tile_map[(r, c)]
            right = tile_map[(r, c + 1)]
            assert left.spec.seams["east"] == "male"
            assert right.spec.seams["west"] == "female"

            # On bed-aligned left tile, east male tenons protrude past body east edge
            left_body_east = (
                (lip if left.spec.seams["west"] == "female" else 0.0)
                + left.spec.width_mm
            )
            tenon_verts = left.mesh.vertices[left.mesh.vertices[:, 0] > left_body_east + 0.1]
            # On bed-aligned right tile, west female lip occupies [0, lip]
            lip_verts = right.mesh.vertices[right.mesh.vertices[:, 0] < lip - 0.1]

            assert len(tenon_verts) > 0
            assert len(lip_verts) > 0
            tenon_max_z = float(tenon_verts[:, 2].max())
            lip_min_z = float(lip_verts[:, 2].min())
            assert tenon_max_z <= half_d - 0.5 * z_clear + 1e-3
            assert lip_min_z >= half_d + 0.5 * z_clear - 1e-3
            assert lip_min_z - tenon_max_z >= z_clear - 2e-3
