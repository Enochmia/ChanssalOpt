"""ChanssalOpt (Parametric-Hanok) Thin Streamlit Dashboard.

Follows the Pure Generator, Thin UI discipline:
- Zero domain physics math is implemented here; all calculations delegate to
  ``src/parametric_hanok/{sun_eaves,lattice_symmetry,thermal_pareto,exporter,joinery_3d}.py``.
- Heavy pure-domain calls are memoized via ``@st.cache_data``.
- Macro Eaves and Micro Workspace panels are isolated inside separate
  ``@st.fragment`` blocks so dragging a lattice or infiltration slider never
  recomputes annual solar integrals, while keeping View 2, View 3, and View 4
  synchronized.
- Multi-pattern Pareto sweeps execute strictly behind an explicit ``st.form``
  submit button to prevent rerun freezing.

Run locally with:
    streamlit run app.py
"""

from __future__ import annotations

import base64
import math

import plotly.graph_objects as go
import streamlit as st

from parametric_hanok.exporter import export_dxf_bytes, render_svg_string
from parametric_hanok.lattice_symmetry import (
    LatticeGeometryResult,
    PatternType,
    build_lattice_geometry,
)
from parametric_hanok.sun_eaves import (
    FULL_DAY_HOURS,
    AnnualSolarResult,
    EavesBounds,
    EavesGeom,
    EavesOptResult,
    WindowGeom,
    generate_roof_profile_curve,
    get_annual_solar_table,
    optimize_eaves,
)
from parametric_hanok.thermal_pareto import (
    GLAZING_PRESETS,
    GlazingPresetKey,
    ParetoCandidate,
    ParetoFrontResult,
    calculate_iso10077_uw,
    compute_infiltration_comparison,
    compute_pattern_pareto_front,
    solve_mixed_integer_de,
)

# ---------------------------------------------------------------------------
# Location & Pattern Presets
# ---------------------------------------------------------------------------

SITE_PRESETS: dict[str, tuple[float, float]] = {
    "Seoul / Paju Hyeeumwonji (37.57°N)": (37.5665, 126.9780),
    "Jeju (33.50°N)": (33.4996, 126.5312),
    "Pyongyang (39.04°N)": (39.0392, 125.7625),
    "Helsinki (60.17°N)": (60.1699, 24.9384),
    "Custom": (37.5665, 126.9780),
}

PATTERN_LABELS: dict[PatternType, str] = {
    PatternType.TTI_SAL: "Tti-sal (띠살, pmm)",
    PatternType.A_JA_SAL: "A-ja-sal (아자살 · 亞, pmm)",
    PatternType.JEONG_JA_SAL: "Jeong-ja-sal (정자살 · 井, p4m)",
    PatternType.BIT_SAL: "Bit-sal (빗살 · 순수 45°/135° 마름모, p4m)",
    PatternType.GYEOKJA_BIT_SAL: "Gyeokja-bit-sal (격자빗살 · 격자교살, p4m)",
    PatternType.YONG_JA_SAL: "Yong-ja-sal (용자살 · 用, pmm)",
    PatternType.WAN_JA_SAL: "Wan-ja-sal (완자살 · 연귀 겹사각형, p4m)",
    PatternType.GWIGAP_SAL: "Gwigap-sal (귀갑살 · 정육각, p6m)",
    PatternType.SUTDAE_SAL: "Sutdae-sal (숫대살 · 줏대살, cmm)",
    PatternType.SOSEUL_TRI_SAL: "Semo-soseul-bit-sal (세모솟을빗살, p6m)",
    PatternType.SOSEUL_HEX_SAL: "Yukmo-soseul-bit-sal (육모솟을빗살, p6m)",
}

# Authentic default (nx, ny, min_nx, min_ny) per pattern so every traditional
# lattice opens in recognizable proportions on first selection.
PATTERN_DEFAULT_CELLS: dict[PatternType, tuple[int, int, int, int]] = {
    PatternType.TTI_SAL: (8, 2, 2, 1),
    PatternType.A_JA_SAL: (2, 2, 1, 1),
    PatternType.JEONG_JA_SAL: (4, 6, 2, 2),
    PatternType.BIT_SAL: (4, 6, 2, 2),
    PatternType.GYEOKJA_BIT_SAL: (4, 6, 2, 2),
    PatternType.YONG_JA_SAL: (2, 4, 2, 2),
    PatternType.WAN_JA_SAL: (1, 2, 1, 1),
    PatternType.GWIGAP_SAL: (4, 6, 2, 2),
    PatternType.SUTDAE_SAL: (2, 3, 1, 1),
    PatternType.SOSEUL_TRI_SAL: (4, 6, 2, 2),
    PatternType.SOSEUL_HEX_SAL: (4, 6, 2, 2),
}

# ---------------------------------------------------------------------------
# Cached Pure-Domain Wrappers
# ---------------------------------------------------------------------------


@st.cache_data(show_spinner=False)
def _cached_solar_table(
    lat: float,
    lon: float,
    wall_azimuth: float,
    use_full_day: bool = True,
):
    hours = FULL_DAY_HOURS if use_full_day else (9, 10, 11, 12, 13, 14, 15)
    return get_annual_solar_table(
        lat=lat,
        lon=lon,
        year=2026,
        wall_azimuth=wall_azimuth,
        hours=hours,
    )


@st.cache_data(show_spinner=False)
def _cached_eaves_opt(
    lat: float,
    lon: float,
    win_w: float,
    y_sill: float,
    y_head: float,
    wall_az: float,
    side_ext: float,
    w_cool: float,
    w_heat: float,
    use_full_day: bool = True,
) -> EavesOptResult:
    win = WindowGeom(width=win_w, y_sill=y_sill, y_head=y_head, wall_azimuth=wall_az)
    solar_df = _cached_solar_table(lat, lon, wall_az, use_full_day=use_full_day)
    return optimize_eaves(
        window=win,
        solar_df=solar_df,
        bounds=EavesBounds(projection=(0.30, 2.50), clearance=(0.10, 0.80)),
        w_cool=w_cool,
        w_heat=w_heat,
        side_left=side_ext,
        side_right=side_ext,
        lat_for_baseline=lat,
    )


@st.cache_data(show_spinner=False)
def _cached_lattice(
    pattern_val: str,
    win_w: float,
    win_h: float,
    frame_w: float,
    nx: int,
    ny: int,
    bar_w: float,
) -> LatticeGeometryResult:
    return build_lattice_geometry(
        pattern=PatternType(pattern_val),
        window_w=win_w,
        window_h=win_h,
        frame_w=frame_w,
        nx=nx,
        ny=ny,
        bar_w=bar_w,
    )


def _shading_proxy(
    mean_winter_unshaded: float,
    heating_irr: float,
    cooling_irr: float,
) -> AnnualSolarResult:
    import pandas as pd

    return AnnualSolarResult(
        hourly_df=pd.DataFrame(),
        monthly_summary=pd.DataFrame(),
        cooling_irradiance_wh_m2=cooling_irr,
        heating_irradiance_wh_m2=heating_irr,
        objective_value=0.0,
        mean_summer_unshaded=0.0,
        mean_winter_unshaded=mean_winter_unshaded,
        aug15_noon_unshaded=0.0,
    )


@st.cache_data(show_spinner=False)
def _cached_pareto(
    pattern_val: str,
    win_w: float,
    y_sill: float,
    y_head: float,
    wall_az: float,
    preset_val: str,
    mean_winter_unshaded: float,
    heating_irr: float,
    cooling_irr: float,
    frame_w: float,
    objective_mode: str,
    w_cool: float,
    w_heat: float,
) -> ParetoFrontResult:
    shading = _shading_proxy(mean_winter_unshaded, heating_irr, cooling_irr)
    win = WindowGeom(width=win_w, y_sill=y_sill, y_head=y_head, wall_azimuth=wall_az)
    return compute_pattern_pareto_front(
        pattern=PatternType(pattern_val),
        window=win,
        preset=GlazingPresetKey(preset_val),
        shading=shading,
        frame_w=frame_w,
        objective_mode=objective_mode,
        w_cool_penalty=w_cool,
        w_heat_benefit=w_heat,
    )


@st.cache_data(show_spinner=False)
def _cached_de_opt(
    pattern_val: str,
    win_w: float,
    y_sill: float,
    y_head: float,
    wall_az: float,
    preset_val: str,
    mean_winter_unshaded: float,
    heating_irr: float,
    cooling_irr: float,
    frame_w: float,
    objective_mode: str,
    w_cool: float,
    w_heat: float,
) -> ParetoCandidate:
    pat = PatternType(pattern_val)
    if pat is PatternType.WAN_JA_SAL:
        nx_bounds, ny_bounds = (1, 2), (1, 4)
    elif pat in (PatternType.A_JA_SAL, PatternType.SUTDAE_SAL):
        nx_bounds, ny_bounds = (1, 3), (1, 4)
    elif pat is PatternType.YONG_JA_SAL:
        nx_bounds, ny_bounds = (2, 4), (2, 5)
    else:
        nx_bounds, ny_bounds = (2, 6), (3, 8)

    shading = _shading_proxy(mean_winter_unshaded, heating_irr, cooling_irr)
    win = WindowGeom(width=win_w, y_sill=y_sill, y_head=y_head, wall_azimuth=wall_az)
    return solve_mixed_integer_de(
        pattern=pat,
        window=win,
        preset=GlazingPresetKey(preset_val),
        shading=shading,
        frame_w=frame_w,
        nx_bounds=nx_bounds,
        ny_bounds=ny_bounds,
        bar_w_bounds=(0.012, 0.032),
        maxiter=12,
        objective_mode=objective_mode,
        w_cool_penalty=w_cool,
        w_heat_benefit=w_heat,
    )


# ---------------------------------------------------------------------------
# Plotly Chart Builders
# ---------------------------------------------------------------------------


def _build_eaves_cross_section_fig(
    window: WindowGeom,
    opt_eaves: EavesGeom,
    base_eaves: EavesGeom,
    lat: float,
    pitch_deg: float,
) -> go.Figure:
    fig = go.Figure()

    # Wall & window segment at x = 0
    y_top = max(opt_eaves.eaves_height(window), base_eaves.eaves_height(window)) + 1.2
    fig.add_trace(
        go.Scatter(
            x=[0, 0],
            y=[0, y_top],
            mode="lines",
            line={"color": "#444", "width": 5},
            name="Wall (x=0)",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=[0, 0],
            y=[window.y_sill, window.y_head],
            mode="lines",
            line={"color": "#1F6FEB", "width": 9},
            name=f"Window ({window.y_sill:.2f}–{window.y_head:.2f} m)",
        )
    )

    # Optimal eaves drainage curve (visual reference only; dJ/dk == 0)
    rx, ry = generate_roof_profile_curve(opt_eaves, window, pitch_deg=pitch_deg)
    fig.add_trace(
        go.Scatter(
            x=rx,
            y=ry,
            mode="lines",
            line={"color": "#B45309", "width": 4},
            name=f"Annual Optimal Eaves (L_e={opt_eaves.projection:.2f} m)",
        )
    )

    # Baseline 2-day solstice eaves tip marker
    by_e = base_eaves.eaves_height(window)
    fig.add_trace(
        go.Scatter(
            x=[0, base_eaves.projection],
            y=[by_e + 0.25, by_e],
            mode="lines+markers",
            line={"color": "#9CA3AF", "width": 2, "dash": "dash"},
            name=f"2-Day Solstice Baseline (L_e={base_eaves.projection:.2f} m)",
        )
    )

    # Noon sun rays from optimal eaves tip for Summer Solstice, Thermal Lag, Winter Solstice
    y_e = opt_eaves.eaves_height(window)
    l_e = opt_eaves.projection
    hemi = 1.0 if lat >= 0.0 else -1.0
    ray_specs = [
        ("Summer Solstice Noon", 90.0 - abs(lat - 23.45 * hemi), "#DC2626", "solid"),
        ("Peak Heatwave Noon (Thermal Lag)", 90.0 - abs(lat - 14.0 * hemi), "#EA580C", "dot"),
        ("Winter Solstice Noon", 90.0 - abs(lat + 23.45 * hemi), "#2563EB", "dash"),
    ]
    for label, alt_deg, color, dash in ray_specs:
        if alt_deg <= 0.0 or alt_deg >= 89.9:
            continue
        y_hit = y_e - l_e * math.tan(math.radians(alt_deg))
        fig.add_trace(
            go.Scatter(
                x=[l_e, 0.0],
                y=[y_e, max(y_hit, 0.0)],
                mode="lines",
                line={"color": color, "width": 2, "dash": dash},
                name=f"{label} ({alt_deg:.1f}°)",
            )
        )

    fig.update_layout(
        title="2D Eaves Cross-Section & Seasonal Noon Rays",
        xaxis_title="Outward Projection x (m)",
        yaxis_title="Height above Floor y (m)",
        yaxis={"scaleanchor": "x", "scaleratio": 1},
        height=380,
        margin={"l": 40, "r": 20, "t": 45, "b": 40},
        legend={"orientation": "h", "y": -0.25},
    )
    return fig


def _build_monthly_solar_fig(
    opt_eval: AnnualSolarResult,
    base_eval: AnnualSolarResult,
    hours_label: str = "06:00–18:00",
) -> go.Figure:
    months = opt_eval.monthly_summary["month"]
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=months,
            y=base_eval.monthly_summary["unshaded_poa_direct_wh_m2"],
            name="Solstice Baseline (Unshaded Direct)",
            marker_color="#9CA3AF",
        )
    )
    fig.add_trace(
        go.Bar(
            x=months,
            y=opt_eval.monthly_summary["unshaded_poa_direct_wh_m2"],
            name="Annual Optimal Eaves (Unshaded Direct)",
            marker_color="#B45309",
        )
    )
    fig.update_layout(
        title=f"Monthly Unshaded Direct POA Irradiance ({hours_label})",
        xaxis_title="Month",
        yaxis_title="Direct POA Irradiance (Wh/m²·day)",
        barmode="group",
        xaxis={"dtick": 1},
        height=380,
        margin={"l": 40, "r": 20, "t": 45, "b": 40},
        legend={"orientation": "h", "y": -0.25},
    )
    return fig


# ---------------------------------------------------------------------------
# Isolated Streamlit Fragments
# ---------------------------------------------------------------------------


@st.fragment
def render_macro_eaves_panel(
    lat: float,
    lon: float,
    win_w: float,
    y_sill: float,
    y_head: float,
    wall_az: float,
    side_ext: float,
    w_cool: float,
    w_heat: float,
    pitch_deg: float,
    use_full_day: bool,
) -> None:
    """View 1: Macro Annual VSA & 3D Finite-Width Eaves Shading Panel."""
    st.subheader("1. Macro Solar Eaves Optimization (Annual VSA + 3D Side-Spilling)")
    opt_res = _cached_eaves_opt(
        lat,
        lon,
        win_w,
        y_sill,
        y_head,
        wall_az,
        side_ext,
        w_cool,
        w_heat,
        use_full_day=use_full_day,
    )

    # Store active macro coupling state for the unified micro workspace fragment
    st.session_state["active_eaves_eval"] = opt_res.evaluation
    st.session_state["active_eaves"] = opt_res.optimal_eaves

    peak_label = "Feb 15 Noon Exposure" if lat < 0.0 else "Aug 15 Noon Exposure"
    hours_label = "06:00–18:00" if use_full_day else "09:00–15:00"

    c1, c2, c3, c4 = st.columns(4)
    c1.metric(
        "Optimal Eaves L_e",
        f"{opt_res.optimal_eaves.projection:.2f} m",
        delta=f"{opt_res.optimal_eaves.projection - opt_res.solstice_baseline_eaves.projection:+.2f} m vs Solstice",
    )
    c2.metric("Optimal Clearance g", f"{opt_res.optimal_eaves.clearance:.2f} m")
    c3.metric(
        peak_label,
        f"{opt_res.evaluation.aug15_noon_unshaded * 100:.1f}%",
        delta=f"{(opt_res.evaluation.aug15_noon_unshaded - opt_res.solstice_baseline_eval.aug15_noon_unshaded) * 100:+.1f}%",
        delta_color="inverse",
    )
    c4.metric(
        "Winter Mean Exposure",
        f"{opt_res.evaluation.mean_winter_unshaded * 100:.1f}%",
    )

    win = WindowGeom(width=win_w, y_sill=y_sill, y_head=y_head, wall_azimuth=wall_az)
    col_l, col_r = st.columns(2)
    with col_l:
        st.plotly_chart(
            _build_eaves_cross_section_fig(
                win, opt_res.optimal_eaves, opt_res.solstice_baseline_eaves, lat, pitch_deg
            ),
            use_container_width=True,
        )
    with col_r:
        st.plotly_chart(
            _build_monthly_solar_fig(
                opt_res.evaluation, opt_res.solstice_baseline_eval, hours_label=hours_label
            ),
            use_container_width=True,
        )

    with st.expander("Architectural Note: 2D Drainage Curve vs. 3D Anggok (앙곡) & Anheorigok (안허리곡)"):
        st.markdown(
            """
            - **2D Cross-Section (*Mulmae* 25°–35°):** Because a traditional Hanok roof descends monotonically (`dy/dx <= 0`), the shadow boundary depends exclusively on the outermost eaves tip `(L_e, y_e)` with `∂J/∂κ ≡ 0` (0.000 m difference). Roof curvature is shown purely for rainwater drainage visualization.
            - **3D *Anggok* (앙곡) & *Anheorigok* (안허리곡):** Corner eaves uplift belongs to the 3D front elevation (*Anggok*), and outward corner extension belongs to the horizontal plan (*Anheorigok*) — not an upward hook on a 2D section.
            """
        )


@st.fragment
def render_micro_workspace_panel(
    win_w: float,
    y_sill: float,
    y_head: float,
    wall_az: float,
    preset_key: GlazingPresetKey,
    w_cool: float,
    w_heat: float,
    active_eval: AnnualSolarResult | None,
) -> None:
    """Unified Micro Fragment: View 2 (Lattice/CAD/STL) + View 3 (Pareto) + View 4 (Infiltration).

    Keeping Views 2–4 inside one ``@st.fragment`` isolates annual solar
    integration in View 1 from lattice/infiltration slider drags while
    guaranteeing View 3 (Pareto) and View 4 (Infiltration) always read live
    ``frame_w`` and ``U_w`` without cross-fragment stale state.
    """
    win_h = y_head - y_sill
    preset = GLAZING_PRESETS[preset_key]

    # ------------------------------------------------------------------
    # View 2: Korean Traditional Lattice & CAD / 3D Print Export
    # ------------------------------------------------------------------
    st.subheader("2. Korean Traditional Lattice (전통 창살) & CAD Export")
    ctrl_col, view_col = st.columns([1, 1.3])

    with ctrl_col:
        selected_pattern = st.selectbox(
            "Traditional Pattern / Wallpaper Group",
            options=list(PatternType),
            format_func=lambda p: PATTERN_LABELS[p],
            index=0,
        )
        def_nx, def_ny, min_nx, min_ny = PATTERN_DEFAULT_CELLS[selected_pattern]
        is_hex = selected_pattern.wallpaper_group == "p6m"
        nx = st.slider(
            "Horizontal Cells (nx)",
            min_value=min_nx,
            max_value=10,
            value=def_nx,
            step=1,
            key=f"nx_{selected_pattern.value}",
        )
        ny = st.slider(
            "Vertical Cells (ny)",
            min_value=min_ny,
            max_value=12,
            value=def_ny,
            step=1,
            key=f"ny_{selected_pattern.value}",
            disabled=is_hex,
            help=(
                "Hexagonal/triangular (p6m) lattices tile isotropically from nx; vertical rows adjust automatically."
                if is_hex
                else None
            ),
        )
        if is_hex:
            st.caption("ℹ Hexagonal/triangular (p6m) patterns derive vertical pitch isotropically from nx.")
        bar_w_mm = st.slider("Lattice Bar Width w (mm)", min_value=12, max_value=35, value=18, step=1)
        frame_w_mm = st.slider("Outer Ulgeomi Frame (mm)", min_value=25, max_value=60, value=40, step=5)
        show_cl = st.checkbox("Show Joinery Centerlines", value=False)
        laser_mode = st.checkbox("Laser-Cut Hairline Mode (0.1 mm red, no fill)", value=False)

    geom = _cached_lattice(
        selected_pattern.value,
        win_w,
        win_h,
        frame_w_mm / 1000.0,
        nx,
        ny,
        bar_w_mm / 1000.0,
    )
    metrics = calculate_iso10077_uw(
        geom,
        preset,
        shading=active_eval,
        w_cool_penalty=w_cool,
        w_heat_benefit=w_heat,
    )

    with view_col:
        svg_str = render_svg_string(geom, show_centerlines=show_cl, laser_cut_mode=laser_mode)
        b64 = base64.b64encode(svg_str.encode("utf-8")).decode("ascii")
        st.markdown(
            f'<div style="text-align:center; padding:8px; border:1px solid #e5e7eb; border-radius:8px; background:#fafafa;">'
            f'<img src="data:image/svg+xml;base64,{b64}" style="max-width:100%; max-height:420px;" alt="Hanok Lattice SVG"/>'
            f"</div>",
            unsafe_allow_html=True,
        )

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("ISO 10077-1 U_w", f"{metrics.u_w:.2f} W/m²K", delta=f"+{metrics.thermal_bridge_delta_u:.2f} bridge")
        m2.metric("Perimeter l_g", f"{geom.l_g:.2f} m")
        m3.metric("Wood Ratio", f"{geom.wood_ratio * 100:.1f}%")
        m4.metric("Effective VLT", f"{metrics.effective_vlt * 100:.1f}%")

        cm1, cm2, cm3 = st.columns(3)
        cm1.metric("Winter Solar Gain", f"{metrics.winter_solar_gain_daily_wh_m2:.0f} Wh/m²·d")
        cm2.metric("Summer Solar Gain", f"{metrics.summer_solar_gain_daily_wh_m2:.0f} Wh/m²·d")
        cm3.metric("Coupled Net Load Q_net", f"{metrics.net_daily_thermal_load_wh_m2:.0f} Wh/m²·d")

        dl1, dl2 = st.columns(2)
        dl1.download_button(
            label="Download True-mm SVG",
            data=svg_str.encode("utf-8"),
            file_name=f"chanssal_{selected_pattern.value}_{nx}x{ny}.svg",
            mime="image/svg+xml",
            use_container_width=True,
        )
        dl2.download_button(
            label="Download Multi-Layer DXF",
            data=export_dxf_bytes(geom),
            file_name=f"chanssal_{selected_pattern.value}_{nx}x{ny}.dxf",
            mime="application/dxf",
            use_container_width=True,
        )

    with st.expander("3D Printing Modular Joinery Export (STL .zip — Adhesive-Free Jumeokjang / Banteok)"):
        try:
            from parametric_hanok.joinery_3d import (
                JoineryMode,
                JoinerySpec,
                PrinterSpec,
                build_modular_print_package,
            )

            p_presets = {
                "Small Bed (180 × 180 × 180 mm — A1 Mini)": (180.0, 180.0, 180.0),
                "Standard Bed (220 × 220 × 250 mm — Ender/Prusa)": (220.0, 220.0, 250.0),
                "Large Bed (256 × 256 × 256 mm — P1S/X1C)": (256.0, 256.0, 256.0),
                "Custom": (180.0, 180.0, 180.0),
            }
            # Keep bed preset outside st.form so selecting "Custom" immediately renders X/Y/Z inputs
            bed_choice = st.selectbox("3D Printer Bed Preset", list(p_presets.keys()), index=0)
            bx_def, by_def, bz_def = p_presets[bed_choice]

            with st.form("print3d_form"):
                pc1, pc2, pc3 = st.columns(3)
                if bed_choice == "Custom":
                    bed_x = pc1.number_input("Bed X (mm)", min_value=80.0, max_value=600.0, value=bx_def, step=10.0)
                    bed_y = pc1.number_input("Bed Y (mm)", min_value=80.0, max_value=600.0, value=by_def, step=10.0)
                    bed_z = pc1.number_input("Bed Z (mm)", min_value=40.0, max_value=600.0, value=bz_def, step=10.0)
                else:
                    bed_x, bed_y, bed_z = bx_def, by_def, bz_def
                    pc1.caption(f"Bed Volume: {bed_x:.0f} × {bed_y:.0f} × {bed_z:.0f} mm")

                j_mode = pc2.selectbox(
                    "Traditional Joinery Mode",
                    options=[JoineryMode.SLIDING_DOVETAIL, JoineryMode.HALFLAP_DOVETAIL],
                    format_func=lambda m: (
                        "Sliding Dovetail (주먹장 — 0° overhang)"
                        if m is JoineryMode.SLIDING_DOVETAIL
                        else "Half-Lap Dovetail (반턱 + 주먹장 Z-lock)"
                    ),
                )
                scale_3d = pc2.slider("Print Scale Factor", min_value=0.15, max_value=1.0, value=0.25, step=0.05)
                depth_mm = pc3.slider("Extrusion Depth (mm)", min_value=8.0, max_value=30.0, value=14.0, step=1.0)
                clearance_mm = pc3.slider("FDM Fit Clearance (mm)", min_value=0.10, max_value=0.40, value=0.22, step=0.02)
                gen_stl = st.form_submit_button("Generate Watertight Modular STL (.zip)")

            current_3d_key = (
                selected_pattern.value,
                round(win_w, 4),
                round(win_h, 4),
                int(frame_w_mm),
                int(nx),
                int(ny),
                int(bar_w_mm),
                round(float(bed_x), 2),
                round(float(bed_y), 2),
                round(float(bed_z), 2),
                j_mode.value,
                round(float(scale_3d), 3),
                round(float(depth_mm), 2),
                round(float(clearance_mm), 3),
            )

            if gen_stl:
                try:
                    pkg = build_modular_print_package(
                        geom=geom,
                        printer=PrinterSpec(bed_x_mm=bed_x, bed_y_mm=bed_y, bed_z_mm=bed_z),
                        joinery=JoinerySpec(
                            mode=j_mode,
                            depth_mm=depth_mm,
                            clearance_mm=clearance_mm,
                            scale_factor=scale_3d,
                        ),
                    )
                    st.session_state["print3d_pkg"] = {
                        "config_key": current_3d_key,
                        "tile_count": len(pkg.tiles),
                        "rows": pkg.rows,
                        "cols": pkg.cols,
                        "all_watertight": all(t.is_watertight for t in pkg.tiles),
                        "all_fit_bed": all(t.fits_bed for t in pkg.tiles),
                        "zip_bytes": pkg.zip_bytes,
                        "filename": f"chanssal_{selected_pattern.value}_{pkg.rows}x{pkg.cols}_{j_mode.value}.zip",
                    }
                except ValueError as err:
                    st.error(f"3D Joinery configuration error: {err}")

            saved_pkg = st.session_state.get("print3d_pkg")
            if saved_pkg:
                is_fresh_pkg = saved_pkg.get("config_key") == current_3d_key
                if is_fresh_pkg:
                    st.success(
                        f"Generated **{saved_pkg['tile_count']} modular STL tiles** "
                        f"({saved_pkg['rows']}×{saved_pkg['cols']} grid) — "
                        f"Watertight: **{saved_pkg['all_watertight']}**, "
                        f"All fit bed: **{saved_pkg['all_fit_bed']}**"
                    )
                else:
                    st.warning(
                        "Lattice or 3D print parameters changed since the last STL build. "
                        "Click **Generate Watertight Modular STL (.zip)** to rebuild matching tiles before downloading."
                    )
                st.download_button(
                    label=f"Download {saved_pkg['tile_count']} Modular STL Tiles (.zip + manifest)",
                    data=saved_pkg["zip_bytes"],
                    file_name=saved_pkg["filename"],
                    mime="application/zip",
                    use_container_width=True,
                    disabled=not is_fresh_pkg,
                )
        except ImportError:
            st.info(
                "3D printing STL export requires optional `[print3d]` packages "
                "(`pip install -e '.[print3d]'`: `trimesh`, `mapbox-earcut`, `manifold3d`)."
            )

    st.divider()

    # ------------------------------------------------------------------
    # View 3: Multi-Pattern Hybrid Discrete–Continuous Pareto Front
    # ------------------------------------------------------------------
    st.subheader("3. Multi-Pattern Hybrid Discrete–Continuous Pareto Front")
    st.caption(
        f"Active Glazing Preset: **{preset.name_en} ({preset.name_ko})** — "
        f"U_f={preset.u_f:.2f}, U_g={preset.u_g:.2f} W/(m²·K), ψ={preset.psi:.2f} W/(m·K)"
        + (" — **Thermal Inversion Active (U_g < U_f)**" if preset.has_thermal_inversion else "")
    )

    obj_labels = {
        "coupled_net_load": "Eaves-Coupled Net Thermal Load Q_net (Wh/m²·d) vs. Effective VLT",
        "u_w": "EN ISO 10077-1 U_w (W/m²·K) vs. Effective VLT",
    }
    objective_mode = st.selectbox(
        "Pareto Primary Thermal Objective",
        options=["coupled_net_load", "u_w"],
        format_func=lambda k: obj_labels[k],
        index=0,
    )
    if objective_mode == "u_w" and preset.has_thermal_inversion:
        st.info(
            "Thermal Inversion Note (U_g = 1.10 < U_f = 2.82 W/m²·K): Under U_w-only ranking, "
            "thinner/fewer bars reduce both U_w and wood blockage simultaneously, collapsing the front "
            "toward the minimum-wood corner. Switch to **Eaves-Coupled Net Thermal Load** to observe "
            "the summer cooling vs. winter daylight trade-off."
        )

    with st.form("pareto_form"):
        selected_patterns = st.multiselect(
            "Patterns to Compare on Pareto Front",
            options=list(PatternType),
            default=[PatternType.TTI_SAL, PatternType.A_JA_SAL, PatternType.JEONG_JA_SAL, PatternType.GWIGAP_SAL],
            format_func=lambda p: PATTERN_LABELS[p],
        )
        show_de_opt = st.checkbox(
            "Overlay Mixed-Integer Differential Evolution Optimal Point (★)",
            value=False,
        )
        run_pareto = st.form_submit_button("Run Multi-Pattern Pareto Optimization", type="primary")

    s_winter = active_eval.mean_winter_unshaded if active_eval else 1.0
    h_irr = active_eval.heating_irradiance_wh_m2 if active_eval else 0.0
    c_irr = active_eval.cooling_irradiance_wh_m2 if active_eval else 0.0

    pareto_context_key = (
        round(win_w, 4),
        round(y_sill, 4),
        round(y_head, 4),
        round(wall_az, 2),
        preset_key.value,
        int(frame_w_mm),
        round(w_cool, 3),
        round(w_heat, 3),
        round(s_winter, 4),
        round(h_irr, 1),
        round(c_irr, 1),
        objective_mode,
        tuple(p.value for p in selected_patterns),
        bool(show_de_opt),
    )

    if run_pareto:
        if not selected_patterns:
            st.warning("Select at least one pattern to compare on the Pareto front.")
        else:
            fig_p = go.Figure()
            for pat in selected_patterns:
                p_res = _cached_pareto(
                    pat.value,
                    win_w,
                    y_sill,
                    y_head,
                    wall_az,
                    preset_key.value,
                    s_winter,
                    h_irr,
                    c_irr,
                    frame_w_mm / 1000.0,
                    objective_mode,
                    w_cool,
                    w_heat,
                )
                front = p_res.pareto_front
                xs = [
                    c.u_w if objective_mode == "u_w" else c.net_daily_thermal_load_wh_m2
                    for c in front
                ]
                x_unit = "W/m²K" if objective_mode == "u_w" else "Wh/m²·d"
                x_label = "U_w" if objective_mode == "u_w" else "Q_net"
                fig_p.add_trace(
                    go.Scatter(
                        x=xs,
                        y=[c.effective_vlt * 100.0 for c in front],
                        mode="lines+markers",
                        name=PATTERN_LABELS[pat],
                        text=[
                            f"{pat.value} ({c.nx}x{c.ny}, w={c.bar_w*1000:.0f}mm, l_g={c.l_g:.1f}m, U_w={c.u_w:.2f})"
                            for c in front
                        ],
                        hovertemplate=(
                            f"%{{text}}<br>{x_label}: %{{x:.2f}} {x_unit}"
                            "<br>Eff. VLT: %{y:.1f}%<extra></extra>"
                        ),
                    )
                )
                if show_de_opt:
                    try:
                        de_cand = _cached_de_opt(
                            pat.value,
                            win_w,
                            y_sill,
                            y_head,
                            wall_az,
                            preset_key.value,
                            s_winter,
                            h_irr,
                            c_irr,
                            frame_w_mm / 1000.0,
                            objective_mode,
                            w_cool,
                            w_heat,
                        )
                        de_x = (
                            de_cand.u_w
                            if objective_mode == "u_w"
                            else de_cand.net_daily_thermal_load_wh_m2
                        )
                        fig_p.add_trace(
                            go.Scatter(
                                x=[de_x],
                                y=[de_cand.effective_vlt * 100.0],
                                mode="markers",
                                marker={"symbol": "star", "size": 14},
                                name=f"{pat.value} DE ★",
                                text=[
                                    f"{pat.value} DE ({de_cand.nx}x{de_cand.ny}, w={de_cand.bar_w*1000:.1f}mm)"
                                ],
                                hovertemplate=(
                                    f"%{{text}}<br>{x_label}: %{{x:.2f}} {x_unit}"
                                    "<br>Eff. VLT: %{y:.1f}%<extra></extra>"
                                ),
                            )
                        )
                    except RuntimeError:
                        pass

            title_obj = (
                "U_w" if objective_mode == "u_w" else "Coupled Net Thermal Load Q_net"
            )
            xaxis_title = (
                "EN ISO 10077-1 Thermal Transmittance U_w [W/(m²·K)] (Lower is better)"
                if objective_mode == "u_w"
                else "Eaves-Coupled Daily Net Thermal Load Q_net [Wh/(m²·day)] (Lower is better)"
            )
            fig_p.update_layout(
                title=f"Pareto Front: Minimize {title_obj} vs. Maximize Effective Daylight (τ_eff)",
                xaxis_title=xaxis_title,
                yaxis_title="Effective Daylight Transmittance τ_eff [%] (Higher is better)",
                height=420,
                margin={"l": 40, "r": 20, "t": 45, "b": 40},
            )
            st.session_state["pareto_state"] = {
                "context_key": pareto_context_key,
                "fig": fig_p,
            }

    saved_pareto = st.session_state.get("pareto_state")
    if saved_pareto is not None:
        if saved_pareto.get("context_key") == pareto_context_key:
            st.plotly_chart(saved_pareto["fig"], use_container_width=True)
        else:
            st.warning(
                "Site, window, glazing, pattern selection, or Pareto objective settings changed. "
                "Click **Run Multi-Pattern Pareto Optimization** to refresh the chart."
            )

    st.divider()

    # ------------------------------------------------------------------
    # View 4: Infiltration (ACH50) Sensitivity vs. Window Conduction
    # ------------------------------------------------------------------
    active_uw = metrics.u_w
    st.subheader("4. Infiltration (ACH50) Sensitivity vs. Window Conduction")
    st.caption(
        "Based on KIEAE blower-door field measurements of 16 Shin-Hanok houses "
        "(ACH50 = 8.42–78.38 h⁻¹). Conductive lattice optimization assumes airtight "
        "system framing (KS F 2292 Grade 1)."
    )
    inf_c1, inf_c2 = st.columns([1, 2])
    with inf_c1:
        room_vol = st.slider("Room Volume (m³)", min_value=15.0, max_value=80.0, value=31.1, step=0.5)
        delta_t = st.slider("Indoor–Outdoor ΔT (K)", min_value=5.0, max_value=35.0, value=22.4, step=0.5)
        custom_ach50 = st.slider("Target Site ACH50 (h⁻¹)", min_value=0.5, max_value=60.0, value=10.0, step=0.5)
    with inf_c2:
        inf_df = compute_infiltration_comparison(
            uw=active_uw,
            window_area=win_w * win_h,
            room_vol=room_vol,
            delta_t=delta_t,
            ach50_values=sorted({1.0, custom_ach50, 25.0, 45.0}),
        )
        fig_inf = go.Figure()
        labels = [f"ACH50={v:.1f}" for v in inf_df["ach50_h_inv"]]
        fig_inf.add_trace(
            go.Bar(x=labels, y=inf_df["conductive_loss_w"], name="Window Conduction (W)", marker_color="#2563EB")
        )
        fig_inf.add_trace(
            go.Bar(x=labels, y=inf_df["infiltration_loss_w"], name="Air Infiltration Leakage (W)", marker_color="#DC2626")
        )
        fig_inf.update_layout(
            barmode="group",
            title=f"Heat Loss Comparison at ΔT={delta_t:.1f} K (U_w={active_uw:.2f} W/m²K)",
            yaxis_title="Heat Loss (W)",
            height=340,
            margin={"l": 40, "r": 20, "t": 45, "b": 40},
        )
        st.plotly_chart(fig_inf, use_container_width=True)


# ---------------------------------------------------------------------------
# Main Application Entry Point
# ---------------------------------------------------------------------------


def main() -> None:
    st.set_page_config(
        page_title="ChanssalOpt — Parametric-Hanok Optimizer",
        layout="wide",
    )
    st.title("ChanssalOpt — Parametric-Hanok Architectural Optimization System")
    st.caption(
        "Closed-loop annual VSA/3D eaves shading + 11 authentic Korean traditional Changsal lattices "
        "(pmm/cmm/p4m/p6m) + EN ISO 10077-1 thermal Pareto optimization + true-mm SVG / multi-layer DXF / modular 3D STL export."
    )

    with st.sidebar:
        st.header("Site & Window Configuration")
        site_name = st.selectbox("Site Preset", options=list(SITE_PRESETS.keys()), index=0)
        default_lat, default_lon = SITE_PRESETS[site_name]
        if site_name == "Custom":
            lat = st.number_input("Latitude (°N)", min_value=-65.0, max_value=65.0, value=default_lat, step=0.1)
            lon = st.number_input("Longitude (°E)", min_value=-180.0, max_value=180.0, value=default_lon, step=0.1)
        else:
            lat, lon = default_lat, default_lon
            st.caption(f"Coordinates: {lat:.4f}°N, {lon:.4f}°E")

        wall_az = st.slider("Facade Azimuth (°; 180=South)", min_value=90.0, max_value=270.0, value=180.0, step=5.0)
        win_w = st.slider("Window Width (m)", min_value=0.6, max_value=3.0, value=1.0, step=0.1)
        y_sill = st.slider("Window Sill Height y_sill (m)", min_value=0.0, max_value=1.0, value=0.4, step=0.05)
        y_head = st.slider("Window Head Height y_head (m)", min_value=1.4, max_value=2.4, value=1.9, step=0.05)
        side_ext = st.slider("Side Eaves Extension (m)", min_value=0.0, max_value=1.0, value=0.3, step=0.05)
        pitch_deg = st.slider("Roof Drainage Pitch (°)", min_value=25.0, max_value=35.0, value=29.0, step=1.0)

        st.header("Solar & Thermal Settings")
        use_full_day = st.checkbox(
            "Full-Day Solar Window (06:00–18:00)",
            value=True,
            help="Captures East morning and West afternoon peaks; uncheck for 09:00–15:00 benchmark window.",
        )
        w_cool = st.slider("Cooling Penalty Weight (Jun–Sep / SH Dec–Mar)", min_value=0.2, max_value=2.0, value=1.0, step=0.05)
        w_heat = st.slider("Heating Benefit Weight (Nov–Feb / SH May–Aug)", min_value=0.2, max_value=2.0, value=0.65, step=0.05)
        preset_key = st.selectbox(
            "Glazing Preset",
            options=list(GlazingPresetKey),
            format_func=lambda k: f"{GLAZING_PRESETS[k].name_ko} ({GLAZING_PRESETS[k].name_en})",
            index=2,
        )

    render_macro_eaves_panel(
        lat,
        lon,
        win_w,
        y_sill,
        y_head,
        wall_az,
        side_ext,
        w_cool,
        w_heat,
        pitch_deg,
        use_full_day,
    )
    active_eval: AnnualSolarResult | None = st.session_state.get("active_eaves_eval")
    st.divider()
    render_micro_workspace_panel(
        win_w,
        y_sill,
        y_head,
        wall_az,
        preset_key,
        w_cool,
        w_heat,
        active_eval,
    )


if __name__ == "__main__":
    main()
