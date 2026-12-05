"""Unit tests for parametric_hanok.sun_eaves (Day 1 verification gate)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from parametric_hanok.sun_eaves import (
    FULL_DAY_HOURS,
    EavesBounds,
    EavesGeom,
    WindowGeom,
    compute_2d_vsa_shading_fraction,
    compute_3d_shading_fraction,
    compute_vsa_deg,
    generate_roof_profile_curve,
    get_annual_solar_table,
    normalize_relative_azimuth,
    optimize_eaves,
    solstice_closed_form_eaves,
)

SEOUL_LAT = 37.5665
SEOUL_LON = 126.9780


def test_window_and_eaves_validation() -> None:
    win = WindowGeom(width=2.0, y_sill=0.4, y_head=2.0)
    assert math.isclose(win.height, 1.6)
    assert math.isclose(win.area, 3.2)

    eaves = EavesGeom(projection=1.05, clearance=0.3)
    assert math.isclose(eaves.eaves_height(win), 2.3)

    with pytest.raises(ValueError):
        WindowGeom(width=-1.0)
    with pytest.raises(ValueError):
        WindowGeom(y_sill=2.0, y_head=1.5)
    with pytest.raises(ValueError):
        EavesGeom(projection=-0.1)


def test_vsa_and_singularity_guards() -> None:
    # Due south (gamma = 0) -> VSA equals solar altitude
    assert math.isclose(compute_vsa_deg(45.0, 0.0) or 0.0, 45.0, rel_tol=1e-9)

    # Exact +/-90 deg and behind-facade azimuths must not divide by zero
    win = WindowGeom()
    eaves = EavesGeom(projection=1.05, clearance=0.3)
    for gamma in (-180.0, -120.0, -90.0, 90.0, 120.0, 180.0):
        assert compute_vsa_deg(40.0, gamma) is None
        assert compute_3d_shading_fraction(eaves, win, 40.0, gamma) == 1.0
        assert compute_2d_vsa_shading_fraction(eaves, win, 40.0, gamma) == 1.0

    # Below horizon -> 100% shaded (no direct beam)
    assert compute_vsa_deg(0.0, 0.0) is None
    assert compute_vsa_deg(-5.0, 10.0) is None
    assert compute_3d_shading_fraction(eaves, win, -1.0, 0.0) == 1.0


def test_3d_side_spilling_vs_2d_vsa() -> None:
    """Verify Seoul summer 09:00 side-spilling behavior against infinite-width VSA."""
    win = WindowGeom(width=2.0, y_sill=0.4, y_head=2.0)
    eaves = EavesGeom(projection=1.05, clearance=0.3, side_left=0.3, side_right=0.3)

    # At solar noon (gamma = 0), 2D VSA and 3D finite-width must agree identically
    s_2d_noon = compute_2d_vsa_shading_fraction(eaves, win, 66.22, 0.0)
    s_3d_noon = compute_3d_shading_fraction(eaves, win, 66.22, 0.0)
    assert math.isclose(s_2d_noon, s_3d_noon, abs_tol=1e-9)

    # At oblique morning azimuth (alpha=49.2 deg, gamma=-83.0 deg):
    # Infinite-width VSA predicts 100% shading, whereas 3D finite-width admits
    # >32% lateral sunlight (~0.678 shaded) due to side-spilling.
    s_2d_oblique = compute_2d_vsa_shading_fraction(eaves, win, 49.2, -83.0)
    s_3d_oblique = compute_3d_shading_fraction(eaves, win, 49.2, -83.0)
    assert math.isclose(s_2d_oblique, 1.0, abs_tol=1e-9)
    assert 0.60 < s_3d_oblique < 0.75
    assert s_2d_oblique - s_3d_oblique > 0.25


def test_solstice_closed_form_baseline_seoul() -> None:
    """Solstice closed-form reproduces ~0.478 m (fixed y_e=2.3) and ~0.468 m (joint)."""
    win = WindowGeom(width=2.0, y_sill=0.4, y_head=2.0)

    fixed = solstice_closed_form_eaves(SEOUL_LAT, win, fixed_clearance=0.3)
    assert 0.46 <= fixed.projection <= 0.49

    joint = solstice_closed_form_eaves(SEOUL_LAT, win, fixed_clearance=None)
    assert 0.45 <= joint.projection <= 0.48
    assert 2.24 <= joint.eaves_height(win) <= 2.28


def test_roof_profile_curve_is_monotonically_descending() -> None:
    """Verify roof profile dy/dx <= 0 so shadow depends only on outermost tip (L_e, y_e)."""
    win = WindowGeom(width=2.0, y_sill=0.4, y_head=2.0)
    eaves = EavesGeom(projection=1.05, clearance=0.3)
    xs, ys = generate_roof_profile_curve(eaves, win, pitch_deg=29.0, sag_ratio=0.08)

    assert math.isclose(xs[0], 0.0, abs_tol=1e-9)
    assert math.isclose(xs[-1], eaves.projection, abs_tol=1e-9)
    assert math.isclose(ys[-1], eaves.eaves_height(win), abs_tol=1e-9)
    assert np.all(np.diff(ys) <= 1e-12)

    # Confirm 0.000 m shadow difference between full curve and tip-only point
    for alpha_deg in (15.0, 29.0, 52.4, 75.9):
        tan_a = math.tan(math.radians(alpha_deg))
        y_shadow_curve = float(np.min(ys - xs * tan_a))
        y_shadow_tip = float(ys[-1] - xs[-1] * tan_a)
        assert math.isclose(y_shadow_curve, y_shadow_tip, abs_tol=1e-12)


def test_annual_solar_table_and_seoul_eaves_optimization() -> None:
    """Day 1 gate: Seoul annual optimization beats solstice baseline and yields ~0.85–1.35 m."""
    win = WindowGeom(width=2.0, y_sill=0.4, y_head=2.0, wall_azimuth=180.0)
    solar_df = get_annual_solar_table(SEOUL_LAT, SEOUL_LON, year=2026)

    # 12 months * 7 hours (09:00-15:00) = 84 rows
    assert len(solar_df) == 84
    assert set(solar_df["month"].unique()) == set(range(1, 13))
    assert (solar_df["poa_direct"] >= 0.0).all()

    opt = optimize_eaves(
        window=win,
        solar_df=solar_df,
        bounds=EavesBounds(projection=(0.30, 2.50), clearance=(0.10, 0.80)),
        lat_for_baseline=SEOUL_LAT,
    )

    assert opt.success
    # Annual optimal eaves must be substantially deeper than the ~0.48 m solstice baseline
    assert opt.optimal_eaves.projection > opt.solstice_baseline_eaves.projection + 0.25
    assert 0.80 <= opt.optimal_eaves.projection <= 1.45
    # Objective must strictly improve over the 2-day solstice baseline
    assert opt.evaluation.objective_value < opt.solstice_baseline_eval.objective_value
    # August 15 noon overheating should be significantly reduced vs solstice baseline
    assert opt.evaluation.aug15_noon_unshaded < opt.solstice_baseline_eval.aug15_noon_unshaded


def test_normalize_relative_azimuth() -> None:
    assert normalize_relative_azimuth(180.0, 180.0) == 0.0
    assert normalize_relative_azimuth(90.0, 180.0) == -90.0
    assert normalize_relative_azimuth(270.0, 180.0) == 90.0
    assert normalize_relative_azimuth(0.0, 180.0) == -180.0


def test_zenith_90_and_southern_hemisphere_and_helsinki_no_nan() -> None:
    win = WindowGeom(width=2.0, y_sill=0.4, y_head=2.0)
    eaves = EavesGeom(projection=1.05, clearance=0.3)

    # Direct zenith (90 deg) must not overflow tan(90 deg)
    assert compute_vsa_deg(90.0, 0.0) == 90.0
    assert compute_3d_shading_fraction(eaves, win, 90.0, 0.0) == 1.0

    # Southern Hemisphere (-37.57 deg) mirrors Seoul (+37.57 deg) solstice baseline
    s_north = solstice_closed_form_eaves(37.5665, win, fixed_clearance=0.3)
    s_south = solstice_closed_form_eaves(-37.5665, win, fixed_clearance=0.3)
    assert math.isclose(s_north.projection, s_south.projection, rel_tol=1e-9)

    # High-latitude Helsinki (60.17 N): winter 09:00 below horizon must never produce NaN
    hel_df = get_annual_solar_table(60.1699, 24.9384, year=2026)
    assert not hel_df["poa_direct"].isna().any()
    assert not hel_df["poa_global"].isna().any()
    assert (hel_df["poa_direct"] >= 0.0).all()


def test_west_facade_full_day_captures_afternoon_peaks() -> None:
    """West-facing wall (270 deg) must capture significant 16:00-18:00 direct irradiance."""
    west_df = get_annual_solar_table(
        SEOUL_LAT, SEOUL_LON, year=2026, wall_azimuth=270.0, hours=FULL_DAY_HOURS
    )
    assert len(west_df) == 12 * len(FULL_DAY_HOURS) == 156
    late_afternoon = west_df[(west_df["month"] == 8) & (west_df["hour"].isin([16, 17, 18]))]
    assert late_afternoon["poa_direct"].sum() > 500.0


def test_southern_hemisphere_flips_cooling_and_heating_seasons() -> None:
    """Southern Hemisphere site (lat < 0) evaluates Dec-Mar cooling & May-Aug heating."""
    win = WindowGeom(width=2.0, y_sill=0.4, y_head=2.0, wall_azimuth=0.0)  # North-facing in SH
    south_df = get_annual_solar_table(-37.5665, 144.9631, year=2026, wall_azimuth=0.0)
    opt = optimize_eaves(
        window=win,
        solar_df=south_df,
        bounds=EavesBounds(projection=(0.30, 2.50), clearance=(0.10, 0.80)),
        lat_for_baseline=-37.5665,
    )
    assert opt.success
    assert opt.evaluation.cooling_irradiance_wh_m2 > 0.0
    assert opt.evaluation.heating_irradiance_wh_m2 > 0.0
    assert opt.evaluation.objective_value < opt.solstice_baseline_eval.objective_value
    assert opt.optimal_eaves.projection > opt.solstice_baseline_eaves.projection + 0.15
