"""End-to-end closed-loop integration and CLI benchmark tests (Day 4 gate)."""

from __future__ import annotations

from pathlib import Path

from parametric_hanok.cli import main as cli_main, run_benchmark
from parametric_hanok.exporter import export_dxf, export_svg
from parametric_hanok.lattice_symmetry import PatternType, build_lattice_geometry
from parametric_hanok.sun_eaves import WindowGeom, get_annual_solar_table, optimize_eaves
from parametric_hanok.thermal_pareto import (
    GlazingPresetKey,
    calculate_iso10077_uw,
    compute_pattern_pareto_front,
)


def test_end_to_end_closed_loop_pipeline(tmp_path: Path) -> None:
    """Verify full macro -> micro -> thermal/Pareto -> CAD export workflow."""
    win = WindowGeom(width=1.0, y_sill=0.4, y_head=1.9, wall_azimuth=180.0)
    solar_df = get_annual_solar_table(37.5665, 126.9780, year=2026)
    opt_eaves = optimize_eaves(window=win, solar_df=solar_df, lat_for_baseline=37.5665)

    geom = build_lattice_geometry(
        pattern=PatternType.GWIGAP_SAL,
        window_w=win.width,
        window_h=win.height,
        frame_w=0.04,
        nx=6,
        ny=6,
        bar_w=0.016,
    )
    assert geom.is_connected

    metrics = calculate_iso10077_uw(
        geom, GlazingPresetKey.SHIN_HANOK_LOWE, shading=opt_eaves.evaluation
    )
    assert metrics.u_w > metrics.u_w_area_only
    assert metrics.winter_solar_gain_wh > 0.0

    pareto = compute_pattern_pareto_front(
        pattern=PatternType.TTI_SAL,
        window=win,
        preset=GlazingPresetKey.HANJI_1PLY,
        shading=opt_eaves.evaluation,
        nx_values=(3, 4),
        ny_values=(4, 6),
        bar_w_values=(0.014, 0.024),
    )
    assert len(pareto.pareto_front) >= 1

    svg_path = tmp_path / "closed_loop.svg"
    dxf_path = tmp_path / "closed_loop.dxf"
    export_svg(geom, svg_path)
    export_dxf(geom, dxf_path)
    assert svg_path.exists() and svg_path.stat().st_size > 200
    assert dxf_path.exists() and dxf_path.stat().st_size > 500


def test_cli_benchmark_report_and_cad_export(tmp_path: Path, capsys) -> None:
    """Verify python -m parametric_hanok benchmark CLI output and batch CAD export."""
    rc = cli_main(["benchmark", "--export-dir", str(tmp_path)])
    assert rc == 0

    captured = capsys.readouterr().out
    assert "Macro Eaves Optimization" in captured
    assert "EN ISO 10077-1 Thermal Bridge Differentiation" in captured
    assert "Infiltration (ACH50) Sensitivity" in captured

    # 6 core patterns -> 6 SVGs + 6 DXFs
    assert len(list(tmp_path.glob("*.svg"))) == 6
    assert len(list(tmp_path.glob("*.dxf"))) == 6


def test_run_benchmark_markdown_structure() -> None:
    md = run_benchmark(lat=37.5665, lon=126.9780, export_dir=None)
    assert "| 2-Day Solstice Baseline |" in md
    assert "| Annual VSA/3D Optimal |" in md
    assert "`p6m`" in md


def test_cli_print3d_and_invalid_pattern_guard(tmp_path: Path) -> None:
    """Reject unsupported --pattern keys (e.g. p2) cleanly via argparse and verify print3d ZIP export."""
    import pytest

    with pytest.raises(SystemExit) as exc_info:
        cli_main(["print3d", "--pattern", "p2", "--out", str(tmp_path / "bad.zip")])
    assert exc_info.value.code == 2

    pytest.importorskip("trimesh")
    pytest.importorskip("mapbox_earcut")
    pytest.importorskip("manifold3d")

    out_zip = tmp_path / "p6m_tiles.zip"
    rc = cli_main(
        [
            "print3d",
            "--pattern",
            "p6m",
            "--scale",
            "0.25",
            "--out",
            str(out_zip),
        ]
    )
    assert rc == 0
    assert out_zip.exists() and out_zip.stat().st_size > 500


def test_streamlit_app_smoke() -> None:
    """Verify app.py initializes cleanly without runtime exceptions."""
    import pytest

    app_testing = pytest.importorskip("streamlit.testing.v1")
    app_path = Path(__file__).resolve().parent.parent / "app.py"
    at = app_testing.AppTest.from_file(str(app_path)).run(timeout=60)
    assert not at.exception


def test_25d_shadow_projection_guardrails_and_seasons() -> None:
    """Verify 2.5D floor shadow projection handles guardrails, winter sunlight, and deep summer eaves."""
    import importlib.util
    import pytest
    from parametric_hanok.sun_eaves import EavesGeom, WindowGeom

    pytest.importorskip("streamlit")
    pytest.importorskip("plotly")

    app_path = Path(__file__).resolve().parent.parent / "app.py"
    spec = importlib.util.spec_from_file_location("chanssal_app", app_path)
    assert spec is not None and spec.loader is not None
    app_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app_mod)

    win = WindowGeom(width=1.0, y_sill=0.4, y_head=1.9, wall_azimuth=180.0)
    geom = build_lattice_geometry(
        pattern=PatternType.JEONG_JA_SAL,
        window_w=1.0,
        window_h=1.5,
        frame_w=0.04,
        nx=4,
        ny=6,
        bar_w=0.018,
    )
    eaves = EavesGeom(projection=1.10, clearance=0.30, side_left=0.30, side_right=0.30)

    # Guardrail 1: low altitude <= 2 deg or behind facade -> no direct sun
    low = app_mod.project_lattice_shadows_to_floor(
        geom, win, eaves, altitude_deg=1.5, rel_azimuth_deg=0.0, room_x_bounds=(-0.85, 1.85), room_depth=3.6
    )
    assert not low["has_direct_sun"]

    behind = app_mod.project_lattice_shadows_to_floor(
        geom, win, eaves, altitude_deg=35.0, rel_azimuth_deg=95.0, room_x_bounds=(-0.85, 1.85), room_depth=3.6
    )
    assert not behind["has_direct_sun"]

    # Guardrail 2: high summer noon with deep eaves -> 100% shaded -> no direct floor patch
    summer_noon = app_mod.project_lattice_shadows_to_floor(
        geom, win, eaves, altitude_deg=75.9, rel_azimuth_deg=0.0, room_x_bounds=(-0.85, 1.85), room_depth=3.6
    )
    assert not summer_noon["has_direct_sun"]

    # Winter noon (29 deg): deep indoor sunlight + projected lattice shadows on floor
    winter_noon = app_mod.project_lattice_shadows_to_floor(
        geom, win, eaves, altitude_deg=29.0, rel_azimuth_deg=0.0, room_x_bounds=(-0.85, 1.85), room_depth=3.6
    )
    assert winter_noon["has_direct_sun"]
    assert len(winter_noon["sunlit_floor_polys"]) >= 1
    sh_x, sh_y, sh_z = winter_noon["shadow_lines_xyz"]
    assert len(sh_x) > 10 and len(sh_x) == len(sh_y) == len(sh_z)


def test_streamlit_app_interactive_controls() -> None:
    """Verify KPI metrics render and changing solar hour / pattern does not crash or raise KeyError."""
    import pytest

    app_testing = pytest.importorskip("streamlit.testing.v1")
    app_path = Path(__file__).resolve().parent.parent / "app.py"
    at = app_testing.AppTest.from_file(str(app_path)).run(timeout=60)
    assert not at.exception
    assert len(at.metric) >= 4

    at.slider(key="sim_hour").set_value(10).run(timeout=60)
    assert not at.exception

    at.selectbox(key="pattern").select(PatternType.GWIGAP_SAL).run(timeout=60)
    assert not at.exception
