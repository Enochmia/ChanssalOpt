"""Unit tests for parametric_hanok.thermal_pareto (Day 3 thermal/Pareto gate)."""

from __future__ import annotations

import math

from parametric_hanok.lattice_symmetry import PatternType
from parametric_hanok.sun_eaves import (
    EavesGeom,
    WindowGeom,
    evaluate_annual_solar_load,
    get_annual_solar_table,
)
from parametric_hanok.thermal_pareto import (
    GlazingPresetKey,
    ParetoCandidate,
    compare_patterns_at_matched_wood_ratio,
    compute_infiltration_comparison,
    compute_pattern_pareto_front,
    extract_pareto_front,
    get_glazing_preset,
    solve_mixed_integer_de,
)


def test_glazing_presets_capture_thermal_inversion() -> None:
    p1 = get_glazing_preset(GlazingPresetKey.HANJI_1PLY)
    p2 = get_glazing_preset(GlazingPresetKey.HANJI_2PLY)
    p3 = get_glazing_preset(GlazingPresetKey.SHIN_HANOK_LOWE)

    assert not p1.has_thermal_inversion      # U_g=5.77 > U_f=2.82
    assert not p2.has_thermal_inversion      # U_g=2.83 ~= U_f=2.82
    assert p3.has_thermal_inversion          # U_g=1.10 < U_f=2.82 (thermal inversion!)


def test_iso10077_thermal_bridge_differentiates_matched_35pct_patterns() -> None:
    """Day 3 gate: 4 patterns at matched 35% wood area show distinct U_w via l_g*psi."""
    df = compare_patterns_at_matched_wood_ratio(
        patterns=[
            (PatternType.TTI_SAL, 4, 6),
            (PatternType.JEONG_JA_SAL, 4, 6),
            (PatternType.BIT_SAL, 4, 6),
            (PatternType.GWIGAP_SAL, 8, 6),
        ],
        target_wood_ratio=0.35,
        window_w=1.0,
        window_h=1.5,
        frame_w=0.04,
        preset=GlazingPresetKey.SHIN_HANOK_LOWE,
    )

    assert len(df) == 4
    # All 4 patterns calibrated tightly to 35.0% wood area ratio
    assert (df["wood_ratio"] - 0.35).abs().max() < 1e-3

    # Naive area-only U_w is nearly identical across all 4 patterns
    assert (df["u_w_area_only"].max() - df["u_w_area_only"].min()) < 0.02

    # Full EN ISO 10077-1 U_w diverges meaningfully due to l_g * psi
    assert (df["u_w_iso10077"].max() - df["u_w_iso10077"].min()) > 0.15
    assert (df["thermal_bridge_delta_u"] > 0.0).all()

    # Gwigap-sal (p6m) has strictly larger perimeter and higher U_w than Jeong-ja-sal
    u_jeong = float(df.loc[df["pattern"] == "p4m", "u_w_iso10077"].iloc[0])
    u_gwigap = float(df.loc[df["pattern"] == "p6m", "u_w_iso10077"].iloc[0])
    assert u_gwigap > u_jeong


def test_infiltration_sensitivity_matches_audit_benchmark() -> None:
    """Verify Seoul Jan bedroom (31.1 m^3, dT=22.4 K) infiltration dominance."""
    df = compute_infiltration_comparison(
        uw=4.177,
        window_area=3.0,
        room_vol=31.1,
        delta_t=22.4,
        ach50_values=(1.0, 10.0, 25.0, 45.0),
    )
    assert len(df) == 4
    # Conductive loss = 4.177 * 3.0 * 22.4 = 280.69 W
    assert math.isclose(df["conductive_loss_w"].iloc[0], 280.6944, rel_tol=1e-3)
    # ACH50=10 -> Q_inf = 0.33 * 31.1 * (10/20) * 22.4 = 114.95 W
    assert 110.0 <= df["infiltration_loss_w"].iloc[1] <= 120.0
    # ACH50=25 exceeds conductive loss of the entire window
    assert df["infiltration_loss_w"].iloc[2] > df["conductive_loss_w"].iloc[2]
    # Strictly increasing with ACH50
    assert df["infiltration_loss_w"].is_monotonic_increasing


def test_extract_pareto_front_non_dominated_ordering() -> None:
    cands = [
        ParetoCandidate(PatternType.TTI_SAL, 3, 4, 0.012, 3.0, 3.0, 0.40, 0.25, 20.0, 0.0),
        ParetoCandidate(PatternType.TTI_SAL, 4, 6, 0.018, 2.5, 2.5, 0.35, 0.35, 25.0, 0.0),
        ParetoCandidate(PatternType.TTI_SAL, 4, 6, 0.022, 2.8, 2.8, 0.32, 0.40, 26.0, 0.0),  # dominated
        ParetoCandidate(PatternType.TTI_SAL, 5, 6, 0.025, 2.2, 2.2, 0.28, 0.45, 30.0, 0.0),
    ]
    front = extract_pareto_front(cands)
    assert len(front) == 3
    # Sorted by ascending U_w and strictly ascending effective_vlt
    assert [c.u_w for c in front] == [2.2, 2.5, 3.0]
    assert [c.effective_vlt for c in front] == [0.28, 0.35, 0.40]


def test_macro_micro_closed_loop_pareto_front() -> None:
    """Verify eaves shading couples into thermal_pareto and yields valid Pareto front."""
    win = WindowGeom(width=1.0, y_sill=0.4, y_head=1.9, wall_azimuth=180.0)
    solar_df = get_annual_solar_table(37.5665, 126.9780, year=2026)
    eaves = EavesGeom(projection=1.05, clearance=0.3)
    shading = evaluate_annual_solar_load(eaves, win, solar_df)

    # 1-ply Hanji creates a multi-point trade-off between U_w and effective VLT
    res = compute_pattern_pareto_front(
        pattern=PatternType.TTI_SAL,
        window=win,
        preset=GlazingPresetKey.HANJI_1PLY,
        shading=shading,
        nx_values=(3, 4),
        ny_values=(4, 6),
        bar_w_values=(0.012, 0.020, 0.030),
    )
    assert len(res.all_candidates) == 12
    assert len(res.pareto_front) >= 2
    assert all(c.winter_solar_gain_wh > 0.0 for c in res.pareto_front)


def test_mixed_integer_differential_evolution_returns_valid_design() -> None:
    win = WindowGeom(width=1.0, y_sill=0.4, y_head=1.9)
    best = solve_mixed_integer_de(
        pattern=PatternType.JEONG_JA_SAL,
        window=win,
        preset=GlazingPresetKey.SHIN_HANOK_LOWE,
        nx_bounds=(2, 5),
        ny_bounds=(3, 6),
        bar_w_bounds=(0.012, 0.030),
        maxiter=5,
    )
    assert 2 <= best.nx <= 5
    assert 3 <= best.ny <= 6
    assert 0.012 <= best.bar_w <= 0.030
    assert best.u_w > 0.0
    assert best.effective_vlt > 0.0


def test_infiltration_zero_delta_t_returns_zero_ratio() -> None:
    df = compute_infiltration_comparison(
        uw=2.5, window_area=1.5, room_vol=31.1, delta_t=0.0, ach50_values=(1.0, 10.0)
    )
    assert (df["infiltration_to_conduction_ratio"] == 0.0).all()
    assert (df["infiltration_share_pct"] == 0.0).all()


def test_coupled_net_load_pareto_responds_to_eaves_shading() -> None:
    """Eaves shading must actively shift coupled net thermal load and Pareto fronts."""
    from parametric_hanok.sun_eaves import FULL_DAY_HOURS

    # West-facing full-day facade receives heavy afternoon summer direct irradiance,
    # creating a genuine summer-cooling vs daylight Pareto trade-off even under Low-E thermal inversion.
    win = WindowGeom(width=1.0, y_sill=0.4, y_head=1.9, wall_azimuth=270.0)
    solar_df = get_annual_solar_table(
        37.5665, 126.9780, year=2026, wall_azimuth=270.0, hours=FULL_DAY_HOURS
    )

    shallow_eval = evaluate_annual_solar_load(EavesGeom(projection=0.35, clearance=0.3), win, solar_df)
    deep_eval = evaluate_annual_solar_load(EavesGeom(projection=1.50, clearance=0.3), win, solar_df)

    shallow_res = compute_pattern_pareto_front(
        pattern=PatternType.TTI_SAL,
        window=win,
        preset=GlazingPresetKey.SHIN_HANOK_LOWE,
        shading=shallow_eval,
        nx_values=(3, 4),
        ny_values=(4, 6),
        bar_w_values=(0.012, 0.022, 0.032),
        objective_mode="coupled_net_load",
        w_cool_penalty=2.0,
    )
    deep_res = compute_pattern_pareto_front(
        pattern=PatternType.TTI_SAL,
        window=win,
        preset=GlazingPresetKey.SHIN_HANOK_LOWE,
        shading=deep_eval,
        nx_values=(3, 4),
        ny_values=(4, 6),
        bar_w_values=(0.012, 0.022, 0.032),
        objective_mode="coupled_net_load",
        w_cool_penalty=2.0,
    )

    assert len(shallow_res.pareto_front) >= 2
    assert (
        shallow_res.summary_df["net_daily_thermal_load_wh_m2"].mean()
        > deep_res.summary_df["net_daily_thermal_load_wh_m2"].mean()
    )


def test_mixed_integer_de_coupled_net_load_mode() -> None:
    win = WindowGeom(width=1.0, y_sill=0.4, y_head=1.9, wall_azimuth=180.0)
    solar_df = get_annual_solar_table(37.5665, 126.9780, year=2026)
    shading = evaluate_annual_solar_load(EavesGeom(projection=1.05, clearance=0.3), win, solar_df)
    best = solve_mixed_integer_de(
        pattern=PatternType.JEONG_JA_SAL,
        window=win,
        preset=GlazingPresetKey.HANJI_1PLY,
        shading=shading,
        nx_bounds=(2, 5),
        ny_bounds=(3, 6),
        bar_w_bounds=(0.012, 0.030),
        maxiter=5,
        objective_mode="coupled_net_load",
    )
    assert best.net_daily_thermal_load_wh_m2 > 0.0
    assert best.summer_solar_gain_wh > 0.0
