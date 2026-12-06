"""ChanssalOpt (Parametric-Hanok) Thin Streamlit Cockpit Dashboard.

Follows the Pure Generator, Thin UI discipline:
- Zero domain physics math is implemented here; all calculations delegate to
  ``src/parametric_hanok/{sun_eaves,lattice_symmetry,thermal_pareto,exporter,joinery_3d}.py``.
- Heavy pure-domain calls are memoized via ``@st.cache_data``.
- 4-Zone Single-Screen Cockpit:
  - Zone A (Left Sidebar): Site & Solar Time, Window & Lattice Quick Config,
    Target-Driven Optimization form.
  - Zone B (Top Telemetry Bar): 4-column live KPI metrics (Effective VLT,
    ISO 10077-1 U_w, Window Dimensions & Aspect Ratio, Solar Altitude & Shading %).
  - Zone C (Central Interactive Viewport): 4 Tabs — (1) 2.5D Indoor Sunlight &
    Lattice Shadow Projection, (2) 2D Elevation & Eaves Section, (3) Multi-Pattern
    Pareto Front & ACH50 Infiltration Analysis, (4) 3D Modular STL & CAD Export.
  - Zone D (Collapsible Detail Drawer): Fine lattice geometry, glazing/infiltration,
    and eaves/solar weight parameters.

Run locally with:
    streamlit run app.py
"""

from __future__ import annotations

import base64
import math
from pathlib import Path
import sys
from typing import Any

import plotly.graph_objects as go
from shapely.geometry import LineString, Polygon, box
from shapely.geometry.polygon import orient
import streamlit as st

_SRC_DIR = Path(__file__).resolve().parent / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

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
    compute_3d_shading_fraction,
    evaluate_annual_solar_load,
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
# Presets & Display Labels
# ---------------------------------------------------------------------------

SITE_PRESETS: dict[str, tuple[float, float]] = {
    "Seoul / Paju Hyeeumwonji (37.57°N)": (37.5665, 126.9780),
    "Jeju (33.50°N)": (33.4996, 126.5312),
    "Pyongyang (39.04°N)": (39.0392, 125.7625),
    "Helsinki (60.17°N)": (60.1699, 24.9384),
    "Custom": (37.5665, 126.9780),
}

SEASON_PRESETS: dict[str, tuple[int, str]] = {
    "Summer Solstice (하지 · 6/21)": (6, "Jun 21"),
    "Aug 15 Thermal Lag (폭염 · 8/15)": (8, "Aug 15"),
    "Equinox (추분 · 9/23)": (9, "Sep 23"),
    "Winter Solstice (동지 · 12/21)": (12, "Dec 21"),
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

_CORE_OPT_PATTERNS: tuple[PatternType, ...] = (
    PatternType.TTI_SAL,
    PatternType.A_JA_SAL,
    PatternType.JEONG_JA_SAL,
    PatternType.GWIGAP_SAL,
)


# ---------------------------------------------------------------------------
# Strict Session State Initialization & Two-Way Binding Callbacks
# ---------------------------------------------------------------------------


def init_session_state() -> None:
    """Initialize all widget state keys explicitly and apply pending optimizations."""
    defaults: dict[str, Any] = {
        # Zone A.1: Site & Solar Time
        "site_name": "Seoul / Paju Hyeeumwonji (37.57°N)",
        "custom_lat": 37.5665,
        "custom_lon": 126.9780,
        "wall_az": 180.0,
        "sim_season": "Equinox (추분 · 9/23)",
        "sim_hour": 12,
        # Zone A.2: Window & Lattice Quick Config
        "pattern": PatternType.TTI_SAL,
        "win_w": 1.0,
        "win_h": 1.5,
        # Zone A.3: Target-Driven Optimization
        "opt_max_uw": 2.50,
        "opt_min_vlt_pct": 45.0,
        "opt_scope": "핵심 4대 문양 (띠살·아자살·정자살·귀갑살)",
        "opt_applied_banner": None,
        # Zone D: Detail Tuning Drawer
        "nx": PATTERN_DEFAULT_CELLS[PatternType.TTI_SAL][0],
        "ny": PATTERN_DEFAULT_CELLS[PatternType.TTI_SAL][1],
        "bar_w_mm": 18,
        "frame_w_mm": 40,
        "bar_depth_mm": 16,
        "preset_key": GlazingPresetKey.SHIN_HANOK_LOWE,
        "custom_ach50": 10.0,
        "room_vol": 31.1,
        "delta_t": 22.4,
        "eaves_manual": False,
        "eaves_projection": 1.11,
        "eaves_clearance": 0.30,
        "y_sill": 0.40,
        "side_ext": 0.30,
        "pitch_deg": 29.0,
        "use_full_day": True,
        "w_cool": 1.0,
        "w_heat": 0.65,
        # Tab 2 / Tab 3 / Tab 4 Interactive Controls
        "show_cl": False,
        "laser_mode": False,
        "pareto_obj_mode": "coupled_net_load",
        "pareto_patterns": list(_CORE_OPT_PATTERNS),
        "show_de_opt": False,
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val

    pending = st.session_state.pop("_pending_opt_apply", None)
    if isinstance(pending, dict):
        for key, val in pending.items():
            st.session_state[key] = val


def _on_pattern_change() -> None:
    """Reset (nx, ny) safely to traditional defaults when pattern changes."""
    pat = st.session_state["pattern"]
    def_nx, def_ny, _, _ = PATTERN_DEFAULT_CELLS[pat]
    st.session_state["nx"] = def_nx
    st.session_state["ny"] = def_ny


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
def _cached_manual_eaves_eval(
    lat: float,
    lon: float,
    win_w: float,
    y_sill: float,
    y_head: float,
    wall_az: float,
    eaves_proj: float,
    eaves_clear: float,
    side_ext: float,
    w_cool: float,
    w_heat: float,
    use_full_day: bool = True,
) -> AnnualSolarResult:
    win = WindowGeom(width=win_w, y_sill=y_sill, y_head=y_head, wall_azimuth=wall_az)
    eaves = EavesGeom(
        projection=eaves_proj,
        clearance=eaves_clear,
        side_left=side_ext,
        side_right=side_ext,
    )
    solar_df = _cached_solar_table(lat, lon, wall_az, use_full_day=use_full_day)
    return evaluate_annual_solar_load(
        eaves=eaves,
        window=win,
        solar_df=solar_df,
        w_cool=w_cool,
        w_heat=w_heat,
        southern_hemisphere=(lat < 0.0),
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
# Pure 2.5D Affine Shadow Projection & Ear-Clipping Helpers
# ---------------------------------------------------------------------------


def _extract_solar_instant(
    lat: float,
    lon: float,
    wall_azimuth: float,
    month: int,
    hour: int,
) -> tuple[float, float]:
    """Read (altitude_deg, rel_azimuth_deg) from cached pvlib solar table."""
    solar_df = _cached_solar_table(lat, lon, wall_azimuth, use_full_day=True)
    row = solar_df[(solar_df["month"] == month) & (solar_df["hour"] == hour)]
    if row.empty:
        return -10.0, 180.0
    return float(row["altitude_deg"].iloc[0]), float(row["rel_azimuth_deg"].iloc[0])


def _triangulate_polygon_2d(
    ring_xy: list[tuple[float, float]],
) -> tuple[list[float], list[float], list[int], list[int], list[int]]:
    """Triangulate a simple 2D polygon ring via ear-clipping (pure Python)."""
    pts: list[tuple[float, float]] = []
    for x, y in ring_xy:
        if not pts or math.hypot(x - pts[-1][0], y - pts[-1][1]) > 1e-9:
            pts.append((float(x), float(y)))
    if len(pts) >= 2 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 1e-9:
        pts.pop()
    if len(pts) < 3:
        return [], [], [], [], []

    # Ensure CCW winding
    area2 = sum(
        pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
        for i in range(len(pts))
    )
    if area2 < 0.0:
        pts.reverse()

    def _cross(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def _point_in_tri(
        p: tuple[float, float],
        a: tuple[float, float],
        b: tuple[float, float],
        c: tuple[float, float],
    ) -> bool:
        c1 = _cross(a, b, p)
        c2 = _cross(b, c, p)
        c3 = _cross(c, a, p)
        return c1 >= -1e-12 and c2 >= -1e-12 and c3 >= -1e-12

    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    tris_i: list[int] = []
    tris_j: list[int] = []
    tris_k: list[int] = []

    remaining = list(range(len(pts)))
    max_iters = len(remaining) * len(remaining) + 10
    iters = 0
    while len(remaining) > 3 and iters < max_iters:
        iters += 1
        ear_found = False
        n = len(remaining)
        for pos in range(n):
            i_prev = remaining[(pos - 1) % n]
            i_curr = remaining[pos]
            i_next = remaining[(pos + 1) % n]
            a, b, c = pts[i_prev], pts[i_curr], pts[i_next]
            cr = _cross(a, b, c)
            if cr <= 1e-12:
                continue
            has_inside = False
            for other in remaining:
                if other in (i_prev, i_curr, i_next):
                    continue
                if _point_in_tri(pts[other], a, b, c):
                    has_inside = True
                    break
            if not has_inside:
                tris_i.append(i_prev)
                tris_j.append(i_curr)
                tris_k.append(i_next)
                remaining.pop(pos)
                ear_found = True
                break
        if not ear_found:
            # Remove nearly-collinear vertices if any stalled ear detection
            pruned = False
            for pos in range(len(remaining)):
                i_prev = remaining[(pos - 1) % len(remaining)]
                i_curr = remaining[pos]
                i_next = remaining[(pos + 1) % len(remaining)]
                if abs(_cross(pts[i_prev], pts[i_curr], pts[i_next])) <= 1e-9:
                    remaining.pop(pos)
                    pruned = True
                    break
            if not pruned:
                break

    if len(remaining) == 3:
        tris_i.append(remaining[0])
        tris_j.append(remaining[1])
        tris_k.append(remaining[2])

    return xs, ys, tris_i, tris_j, tris_k


def _extract_poly_list(geom) -> list[Polygon]:
    if geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom] if geom.area > 1e-6 else []
    if hasattr(geom, "geoms"):
        out: list[Polygon] = []
        for g in geom.geoms:
            out.extend(_extract_poly_list(g))
        return out
    return []


def _extract_line_list(geom) -> list[LineString]:
    if geom.is_empty:
        return []
    if geom.geom_type == "LineString":
        return [geom] if geom.length > 1e-6 else []
    if hasattr(geom, "geoms"):
        out: list[LineString] = []
        for g in geom.geoms:
            out.extend(_extract_line_list(g))
        return out
    return []


def project_lattice_shadows_to_floor(
    geom: LatticeGeometryResult,
    window: WindowGeom,
    eaves: EavesGeom,
    altitude_deg: float,
    rel_azimuth_deg: float,
    room_x_bounds: tuple[float, float],
    room_depth: float,
) -> dict[str, Any]:
    """Project unshaded facade aperture and lattice bars onto the interior floor (z=0).

    Coordinate convention inside the 2.5D room:
    - ``x``: along facade [room_x_min, room_x_max] (window occupies [0, window.width])
    - ``y``: inward depth into interior room [0, room_depth] (facade at y=0)
    - ``z``: height above floor [0, room_height] (floor at z=0)
    """
    if altitude_deg <= 2.0 or abs(rel_azimuth_deg) >= 90.0 - 1e-6:
        return {
            "has_direct_sun": False,
            "reason": "직사광선 미유입 (음영 상태 — 태양 고도 ≤ 2° 또는 벽면 배후)",
            "sunlit_floor_polys": [],
            "shadow_lines_xyz": ([], [], []),
            "ray_lines_xyz": ([], [], []),
        }

    alpha_rad = math.radians(altitude_deg)
    gamma_rad = math.radians(rel_azimuth_deg)
    tan_alpha = max(math.tan(alpha_rad), 1e-4)
    cos_gamma = math.cos(gamma_rad)
    tan_vsa = tan_alpha / cos_gamma

    y_e = eaves.eaves_height(window)
    z_shadow = y_e - eaves.projection * tan_vsa
    dx_eaves = eaves.projection * math.tan(gamma_rad)

    win_aperture = box(
        geom.frame_w,
        window.y_sill + geom.frame_w,
        window.width - geom.frame_w,
        window.y_head - geom.frame_w,
    )
    if eaves.projection > 0.0:
        x0 = -eaves.side_left
        x1 = window.width + eaves.side_right
        eaves_shadow = Polygon(
            [
                (x0, y_e),
                (x1, y_e),
                (x1 + dx_eaves, z_shadow),
                (x0 + dx_eaves, z_shadow),
            ]
        )
        sunlit_aperture = win_aperture.difference(eaves_shadow)
    else:
        sunlit_aperture = win_aperture

    sunlit_polys = _extract_poly_list(sunlit_aperture)
    if not sunlit_polys:
        return {
            "has_direct_sun": False,
            "reason": "직사광선 미유입 (처마에 의한 100% 음영 상태)",
            "sunlit_floor_polys": [],
            "shadow_lines_xyz": ([], [], []),
            "ray_lines_xyz": ([], [], []),
        }

    sx_factor = math.sin(gamma_rad) / tan_alpha
    sy_factor = cos_gamma / tan_alpha

    def _proj_pt(xw: float, zw: float) -> tuple[float, float]:
        return (xw + zw * sx_factor, zw * sy_factor)

    floor_rect = box(room_x_bounds[0], 0.0, room_x_bounds[1], room_depth)

    # Project sunlit aperture polygons onto floor and clip to room floor bounds
    floor_sunlit_polys: list[Polygon] = []
    for sp in sunlit_polys:
        proj_ring = [_proj_pt(float(x), float(z)) for x, z in sp.exterior.coords]
        p_floor = Polygon(proj_ring)
        if not p_floor.is_valid:
            p_floor = p_floor.buffer(0.0)
        clipped_floor = p_floor.intersection(floor_rect)
        floor_sunlit_polys.extend(_extract_poly_list(clipped_floor))

    if not floor_sunlit_polys:
        return {
            "has_direct_sun": False,
            "reason": "실내 바닥 투영 영역이 방 경계 밖입니다",
            "sunlit_floor_polys": [],
            "shadow_lines_xyz": ([], [], []),
            "ray_lines_xyz": ([], [], []),
        }

    # Clip lattice centerlines to the sunlit portion of the window, then project onto floor
    sunlit_union_buf = sunlit_aperture.buffer(1e-6)
    sh_x: list[float | None] = []
    sh_y: list[float | None] = []
    sh_z: list[float | None] = []

    for line in geom.centerlines:
        win_line = LineString(
            [(float(pt[0]), window.y_sill + float(pt[1])) for pt in line.coords]
        )
        lit_parts = _extract_line_list(win_line.intersection(sunlit_union_buf))
        for part in lit_parts:
            coords = list(part.coords)
            if len(coords) < 2:
                continue
            proj_line = LineString([_proj_pt(float(cx), float(cz)) for cx, cz in coords])
            for fp in _extract_line_list(proj_line.intersection(floor_rect)):
                fcoords = list(fp.coords)
                for px, py in fcoords:
                    sh_x.append(float(px))
                    sh_y.append(float(py))
                    sh_z.append(0.008)
                sh_x.append(None)
                sh_y.append(None)
                sh_z.append(None)

    # Subtle sunbeam guide rays from sunlit window corners to floor
    ray_x: list[float | None] = []
    ray_y: list[float | None] = []
    ray_z: list[float | None] = []
    for sp in sunlit_polys[:2]:
        ext_coords = list(sp.exterior.coords[:-1])
        step = max(1, len(ext_coords) // 4)
        for wx, wz in ext_coords[::step]:
            fx, fy = _proj_pt(float(wx), float(wz))
            if room_x_bounds[0] - 0.5 <= fx <= room_x_bounds[1] + 0.5 and 0.0 <= fy <= room_depth + 0.5:
                ray_x.extend([float(wx), fx, None])
                ray_y.extend([0.0, fy, None])
                ray_z.extend([float(wz), 0.008, None])

    return {
        "has_direct_sun": True,
        "reason": "",
        "sunlit_floor_polys": floor_sunlit_polys,
        "shadow_lines_xyz": (sh_x, sh_y, sh_z),
        "ray_lines_xyz": (ray_x, ray_y, ray_z),
    }


def _add_mesh_quad(
    fig: go.Figure,
    corners: list[tuple[float, float, float]],
    color: str,
    opacity: float = 1.0,
    name: str = "",
) -> None:
    """Add a solid rectangular quad face via Plotly go.Mesh3d."""
    fig.add_trace(
        go.Mesh3d(
            x=[p[0] for p in corners],
            y=[p[1] for p in corners],
            z=[p[2] for p in corners],
            i=[0, 0],
            j=[1, 2],
            k=[2, 3],
            color=color,
            opacity=opacity,
            flatshading=True,
            hoverinfo="skip",
            showlegend=bool(name),
            name=name,
        )
    )


def render_25d_room_shadow_view(
    geom: LatticeGeometryResult,
    window: WindowGeom,
    eaves: EavesGeom,
    altitude_deg: float,
    rel_azimuth_deg: float,
    pitch_deg: float,
    season_label: str,
    hour: int,
) -> go.Figure:
    """Render an interactive 2.5D Hanok room with real-time floor shadow projection."""
    w = window.width
    h = window.height
    x_pad = max(0.85, 0.45 * w)
    room_x_min = -x_pad
    room_x_max = w + x_pad
    room_depth = max(3.6, 1.85 * h)
    y_e = eaves.eaves_height(window)
    roof_top_z = y_e + eaves.projection * math.tan(math.radians(pitch_deg))
    room_height = max(y_e + 0.65, 2.75)

    fig = go.Figure()

    # 1. Floor (z = 0, warm timber Maru) & Back / Left Hanji-plaster walls
    _add_mesh_quad(
        fig,
        [
            (room_x_min, 0.0, 0.0),
            (room_x_max, 0.0, 0.0),
            (room_x_max, room_depth, 0.0),
            (room_x_min, room_depth, 0.0),
        ],
        color="#E8D8BC",
        opacity=1.0,
    )
    _add_mesh_quad(
        fig,
        [
            (room_x_min, room_depth, 0.0),
            (room_x_max, room_depth, 0.0),
            (room_x_max, room_depth, room_height),
            (room_x_min, room_depth, room_height),
        ],
        color="#FAF6EE",
        opacity=0.98,
    )
    _add_mesh_quad(
        fig,
        [
            (room_x_min, 0.0, 0.0),
            (room_x_min, room_depth, 0.0),
            (room_x_min, room_depth, room_height),
            (room_x_min, 0.0, room_height),
        ],
        color="#F2EADF",
        opacity=0.95,
    )

    # 2. Facade Wall (y = 0) segmented cleanly around the open window aperture
    if window.y_sill > 1e-4:
        _add_mesh_quad(
            fig,
            [
                (room_x_min, 0.0, 0.0),
                (room_x_max, 0.0, 0.0),
                (room_x_max, 0.0, window.y_sill),
                (room_x_min, 0.0, window.y_sill),
            ],
            color="#EFE6D5",
            opacity=0.86,
        )
    if room_height > window.y_head + 1e-4:
        _add_mesh_quad(
            fig,
            [
                (room_x_min, 0.0, window.y_head),
                (room_x_max, 0.0, window.y_head),
                (room_x_max, 0.0, room_height),
                (room_x_min, 0.0, room_height),
            ],
            color="#EFE6D5",
            opacity=0.86,
        )
    _add_mesh_quad(
        fig,
        [
            (room_x_min, 0.0, window.y_sill),
            (0.0, 0.0, window.y_sill),
            (0.0, 0.0, window.y_head),
            (room_x_min, 0.0, window.y_head),
        ],
        color="#EFE6D5",
        opacity=0.86,
    )
    _add_mesh_quad(
        fig,
        [
            (w, 0.0, window.y_sill),
            (room_x_max, 0.0, window.y_sill),
            (room_x_max, 0.0, window.y_head),
            (w, 0.0, window.y_head),
        ],
        color="#EFE6D5",
        opacity=0.86,
    )

    # 3. Exterior Hanok Eaves Roof Canopy (y in [-L_e, 0])
    ex0 = -eaves.side_left
    ex1 = w + eaves.side_right
    _add_mesh_quad(
        fig,
        [
            (ex0, -eaves.projection, y_e),
            (ex1, -eaves.projection, y_e),
            (ex1, 0.0, roof_top_z),
            (ex0, 0.0, roof_top_z),
        ],
        color="#5C4033",
        opacity=0.92,
        name=f"처마 지붕 (L_e={eaves.projection:.2f}m)",
    )
    fig.add_trace(
        go.Scatter3d(
            x=[ex0, ex1, ex1, ex0, ex0],
            y=[-eaves.projection, -eaves.projection, 0.0, 0.0, -eaves.projection],
            z=[y_e, y_e, roof_top_z, roof_top_z, y_e],
            mode="lines",
            line={"color": "#3B2316", "width": 5},
            showlegend=False,
            hoverinfo="skip",
        )
    )

    # 4. Window Ulgeomi Frame & Changsal Lattice Lines on Facade (y = 0.01)
    lat_x: list[float | None] = [
        0.0, w, w, 0.0, 0.0, None,
        geom.frame_w, w - geom.frame_w, w - geom.frame_w, geom.frame_w, geom.frame_w, None,
    ]
    lat_y: list[float | None] = [0.01] * 11 + [None]
    lat_z: list[float | None] = [
        window.y_sill, window.y_sill, window.y_head, window.y_head, window.y_sill, None,
        window.y_sill + geom.frame_w, window.y_sill + geom.frame_w,
        window.y_head - geom.frame_w, window.y_head - geom.frame_w,
        window.y_sill + geom.frame_w, None,
    ]
    for line in geom.centerlines:
        for px, py in line.coords:
            lat_x.append(float(px))
            lat_y.append(0.01)
            lat_z.append(window.y_sill + float(py))
        lat_x.append(None)
        lat_y.append(None)
        lat_z.append(None)

    fig.add_trace(
        go.Scatter3d(
            x=lat_x,
            y=lat_y,
            z=lat_z,
            mode="lines",
            line={"color": "#6B3E26", "width": 4},
            name="전통 창살 (Changsal)",
            hoverinfo="skip",
        )
    )

    # 5. Floor Sunlight Patch + Lattice Shadow Projection
    proj = project_lattice_shadows_to_floor(
        geom=geom,
        window=window,
        eaves=eaves,
        altitude_deg=altitude_deg,
        rel_azimuth_deg=rel_azimuth_deg,
        room_x_bounds=(room_x_min, room_x_max),
        room_depth=room_depth,
    )

    if proj["has_direct_sun"]:
        all_vx: list[float] = []
        all_vy: list[float] = []
        all_vz: list[float] = []
        all_ti: list[int] = []
        all_tj: list[int] = []
        all_tk: list[int] = []
        v_offset = 0
        for poly in proj["sunlit_floor_polys"]:
            ccw_poly = orient(poly, sign=1.0)
            ring = [(float(px), float(py)) for px, py in ccw_poly.exterior.coords]
            tx, ty, ti, tj, tk = _triangulate_polygon_2d(ring)
            if tx and ti:
                all_vx.extend(tx)
                all_vy.extend(ty)
                all_vz.extend([0.004] * len(tx))
                all_ti.extend(idx + v_offset for idx in ti)
                all_tj.extend(idx + v_offset for idx in tj)
                all_tk.extend(idx + v_offset for idx in tk)
                v_offset += len(tx)

        if all_vx and all_ti:
            fig.add_trace(
                go.Mesh3d(
                    x=all_vx,
                    y=all_vy,
                    z=all_vz,
                    i=all_ti,
                    j=all_tj,
                    k=all_tk,
                    color="#FFD666",
                    opacity=0.55,
                    flatshading=True,
                    name="실내 직달 일사 영역 (Sunlit Patch)",
                    showlegend=True,
                    hoverinfo="skip",
                )
            )

        sh_x, sh_y, sh_z = proj["shadow_lines_xyz"]
        if sh_x:
            fig.add_trace(
                go.Scatter3d(
                    x=sh_x,
                    y=sh_y,
                    z=sh_z,
                    mode="lines",
                    line={"color": "rgba(44, 38, 33, 0.72)", "width": 3},
                    name="창살 바닥 그림자 (Lattice Shadow)",
                    hoverinfo="skip",
                )
            )

        ray_x, ray_y, ray_z = proj["ray_lines_xyz"]
        if ray_x:
            fig.add_trace(
                go.Scatter3d(
                    x=ray_x,
                    y=ray_y,
                    z=ray_z,
                    mode="lines",
                    line={"color": "rgba(217, 119, 6, 0.45)", "width": 2, "dash": "dot"},
                    name="태양 광선 가이드 (Solar Rays)",
                    hoverinfo="skip",
                )
            )
    else:
        fig.add_annotation(
            x=0.5,
            y=0.5,
            xref="paper",
            yref="paper",
            text=proj["reason"],
            showarrow=False,
            font={"size": 15, "color": "#7C2D12"},
            bgcolor="rgba(255, 251, 235, 0.92)",
            bordercolor="#D97706",
            borderwidth=1,
            borderpad=8,
        )

    fig.update_layout(
        title=f"2.5D 실내 채광 및 창살 그림자 투영 ({season_label} {hour:02d}:00 · α={altitude_deg:.1f}°, γ={rel_azimuth_deg:+.1f}°)",
        height=540,
        margin={"l": 10, "r": 10, "t": 45, "b": 10},
        legend={"orientation": "h", "y": -0.02, "x": 0.0},
        scene={
            "aspectmode": "data",
            "xaxis": {"title": "창폭 방향 X (m)", "showgrid": True, "backgroundcolor": "#FAFAFA"},
            "yaxis": {"title": "실내 깊이 Y (m)", "showgrid": True, "backgroundcolor": "#FAFAFA"},
            "zaxis": {"title": "높이 Z (m)", "showgrid": True, "backgroundcolor": "#FAFAFA"},
            "camera": {"eye": {"x": 1.65, "y": 1.55, "z": 1.15}},
        },
    )
    return fig


# ---------------------------------------------------------------------------
# 2D Chart Builders (Tab 2 & Tab 3)
# ---------------------------------------------------------------------------


def _build_eaves_cross_section_fig(
    window: WindowGeom,
    opt_eaves: EavesGeom,
    base_eaves: EavesGeom,
    lat: float,
    pitch_deg: float,
) -> go.Figure:
    fig = go.Figure()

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

    rx, ry = generate_roof_profile_curve(opt_eaves, window, pitch_deg=pitch_deg)
    fig.add_trace(
        go.Scatter(
            x=rx,
            y=ry,
            mode="lines",
            line={"color": "#B45309", "width": 4},
            name=f"Active Eaves (L_e={opt_eaves.projection:.2f} m)",
        )
    )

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
        yaxis_title="Height above Floor z (m)",
        yaxis={"scaleanchor": "x", "scaleratio": 1},
        height=390,
        margin={"l": 40, "r": 20, "t": 45, "b": 40},
        legend={"orientation": "h", "y": -0.28},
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
            name="Active Eaves (Unshaded Direct)",
            marker_color="#B45309",
        )
    )
    fig.update_layout(
        title=f"Monthly Unshaded Direct POA Irradiance ({hours_label})",
        xaxis_title="Month",
        yaxis_title="Direct POA Irradiance (Wh/m²·day)",
        barmode="group",
        xaxis={"dtick": 1},
        height=340,
        margin={"l": 40, "r": 20, "t": 45, "b": 40},
        legend={"orientation": "h", "y": -0.25},
    )
    return fig


# ---------------------------------------------------------------------------
# Isolated Cockpit Fragment (Zones B + C + D)
# ---------------------------------------------------------------------------


@st.fragment
def render_cockpit_workspace(
    lat: float,
    lon: float,
    wall_az: float,
    sim_season: str,
    sim_hour: int,
    selected_pattern: PatternType,
    win_w: float,
    win_h: float,
) -> None:
    """Zones B, C, and D isolated inside one @st.fragment for responsive tuning."""
    banner = st.session_state.pop("opt_applied_banner", None)
    if banner:
        kind, msg = banner
        if kind == "success":
            st.success(msg)
        else:
            st.info(msg)

    # Read current Zone D settings (before Zone D widgets render below)
    def_nx, def_ny, min_nx, min_ny = PATTERN_DEFAULT_CELLS[selected_pattern]
    st.session_state["nx"] = min(max(int(st.session_state["nx"]), min_nx), 10)
    st.session_state["ny"] = min(max(int(st.session_state["ny"]), min_ny), 12)

    nx = int(st.session_state["nx"])
    ny = int(st.session_state["ny"])
    bar_w_mm = int(st.session_state["bar_w_mm"])
    frame_w_mm = int(st.session_state["frame_w_mm"])
    bar_depth_mm = int(st.session_state["bar_depth_mm"])
    preset_key: GlazingPresetKey = st.session_state["preset_key"]
    preset = GLAZING_PRESETS[preset_key]

    y_sill = float(st.session_state["y_sill"])
    y_head = y_sill + win_h
    side_ext = float(st.session_state["side_ext"])
    pitch_deg = float(st.session_state["pitch_deg"])
    use_full_day = bool(st.session_state["use_full_day"])
    w_cool = float(st.session_state["w_cool"])
    w_heat = float(st.session_state["w_heat"])
    eaves_manual = bool(st.session_state["eaves_manual"])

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

    if eaves_manual:
        active_eaves = EavesGeom(
            projection=float(st.session_state["eaves_projection"]),
            clearance=float(st.session_state["eaves_clearance"]),
            side_left=side_ext,
            side_right=side_ext,
        )
        active_eval = _cached_manual_eaves_eval(
            lat,
            lon,
            win_w,
            y_sill,
            y_head,
            wall_az,
            active_eaves.projection,
            active_eaves.clearance,
            side_ext,
            w_cool,
            w_heat,
            use_full_day=use_full_day,
        )
    else:
        active_eaves = opt_res.optimal_eaves
        active_eval = opt_res.evaluation

    win = WindowGeom(width=win_w, y_sill=y_sill, y_head=y_head, wall_azimuth=wall_az)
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

    season_month, season_short = SEASON_PRESETS[sim_season]
    alt_deg, rel_az_deg = _extract_solar_instant(lat, lon, wall_az, season_month, sim_hour)
    inst_shading_frac = compute_3d_shading_fraction(active_eaves, win, alt_deg, rel_az_deg)

    # ------------------------------------------------------------------
    # Zone B: Top KPI Telemetry Bar (Always Visible)
    # ------------------------------------------------------------------
    k1, k2, k3, k4 = st.columns(4)
    k1.metric(
        "채광률 / 유효 투과율 (Eff. VLT)",
        f"{metrics.effective_vlt * 100:.1f}%",
        delta=f"개구율 {metrics.aperture_ratio * 100:.1f}% · 목재비 {geom.wood_ratio * 100:.1f}%",
        delta_color="off",
    )
    k2.metric(
        "단열 성능 (ISO 10077-1 U_w)",
        f"{metrics.u_w:.2f} W/m²K",
        delta=f"+{metrics.thermal_bridge_delta_u:.2f} 열교 (l_g={geom.l_g:.1f} m)",
        delta_color="inverse",
    )
    k3.metric(
        "창 크기 및 비례 (W × H)",
        f"{win_w * 1000:.0f} × {win_h * 1000:.0f} mm",
        delta=f"비례 {win_w / win_h:.2f}:1 · 창살 깊이 {bar_depth_mm} mm",
        delta_color="off",
    )
    k4.metric(
        "태양 고도 / 직사광 차폐율",
        f"{max(alt_deg, 0.0):.1f}° | {inst_shading_frac * 100:.1f}%",
        delta=f"방위 {rel_az_deg:+.1f}° · 처마 L_e={active_eaves.projection:.2f} m",
        delta_color="off",
    )

    # ------------------------------------------------------------------
    # Zone C: Central Interactive Simulation Viewport (4 Tabs)
    # ------------------------------------------------------------------
    tab1, tab2, tab3, tab4 = st.tabs(
        [
            "☀️ 2.5D 실내 채광·그림자",
            "📐 입면도 및 처마 단면",
            "📊 채광-단열 파레토 & 침기",
            "🪵 결구 3D 및 내보내기",
        ]
    )

    with tab1:
        fig_25d = render_25d_room_shadow_view(
            geom=geom,
            window=win,
            eaves=active_eaves,
            altitude_deg=alt_deg,
            rel_azimuth_deg=rel_az_deg,
            pitch_deg=pitch_deg,
            season_label=season_short,
            hour=sim_hour,
        )
        st.plotly_chart(fig_25d, use_container_width=True)

        peak_label = "Feb 15 정오 노출" if lat < 0.0 else "Aug 15 정오 노출"
        t1, t2, t3, t4 = st.columns(4)
        t1.metric("겨울 일사 획득 (Winter)", f"{metrics.winter_solar_gain_daily_wh_m2:.0f} Wh/m²·d")
        t2.metric("여름 일사 부하 (Summer)", f"{metrics.summer_solar_gain_daily_wh_m2:.0f} Wh/m²·d")
        t3.metric("결합 순열부하 Q_net", f"{metrics.net_daily_thermal_load_wh_m2:.0f} Wh/m²·d")
        t4.metric(
            peak_label,
            f"{active_eval.aug15_noon_unshaded * 100:.1f}%",
            delta=f"{(active_eval.aug15_noon_unshaded - opt_res.solstice_baseline_eval.aug15_noon_unshaded) * 100:+.1f}% vs 동지·하지안",
            delta_color="inverse",
        )

    with tab2:
        hours_label = "06:00–18:00" if use_full_day else "09:00–15:00"
        col_2d_l, col_2d_r = st.columns([1.05, 1.15])
        with col_2d_l:
            ctrl_a, ctrl_b = st.columns(2)
            with ctrl_a:
                show_cl = st.checkbox("중심선 표시 (Centerlines)", key="show_cl")
            with ctrl_b:
                laser_mode = st.checkbox("레이저 절단선 (0.1 mm)", key="laser_mode")
            svg_str = render_svg_string(geom, show_centerlines=show_cl, laser_cut_mode=laser_mode)
            b64 = base64.b64encode(svg_str.encode("utf-8")).decode("ascii")
            st.markdown(
                f'<div style="text-align:center; padding:8px; border:1px solid #e5e7eb; border-radius:8px; background:#fafafa;">'
                f'<img src="data:image/svg+xml;base64,{b64}" style="max-width:100%; max-height:360px;" alt="Hanok Lattice SVG"/>'
                f"</div>",
                unsafe_allow_html=True,
            )
        with col_2d_r:
            st.plotly_chart(
                _build_eaves_cross_section_fig(
                    win, active_eaves, opt_res.solstice_baseline_eaves, lat, pitch_deg
                ),
                use_container_width=True,
            )

        st.plotly_chart(
            _build_monthly_solar_fig(
                active_eval, opt_res.solstice_baseline_eval, hours_label=hours_label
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

    with tab3:
        st.caption(
            f"활성 창호 프리셋: **{preset.name_ko} ({preset.name_en})** — "
            f"U_f={preset.u_f:.2f}, U_g={preset.u_g:.2f} W/(m²·K), ψ={preset.psi:.2f} W/(m·K)"
            + (" — **단열 역전 활성 (U_g < U_f)**" if preset.has_thermal_inversion else "")
        )
        obj_labels = {
            "coupled_net_load": "처마 결합 순열부하 Q_net (Wh/m²·d) vs. 유효 채광률 (τ_eff)",
            "u_w": "EN ISO 10077-1 열관류율 U_w (W/m²·K) vs. 유효 채광률 (τ_eff)",
        }
        objective_mode = st.selectbox(
            "파레토 주 열성능 목적함수",
            options=["coupled_net_load", "u_w"],
            format_func=lambda k: obj_labels[k],
            key="pareto_obj_mode",
        )
        if objective_mode == "u_w" and preset.has_thermal_inversion:
            st.info(
                "단열 역전(U_g=1.10 < U_f=2.82): U_w 단독 비교에서는 살대가 적을수록 단열과 채광이 모두 유리해져 단일 꼭짓점으로 수렴합니다. "
                "**처마 결합 순열부하 Q_net** 모드에서 여름 과열 vs 겨울 채광 트레이드오프를 확인할 수 있습니다."
            )

        with st.form("pareto_compare_form"):
            selected_patterns = st.multiselect(
                "비교할 전통 창살 문양",
                options=list(PatternType),
                format_func=lambda p: PATTERN_LABELS[p],
                key="pareto_patterns",
            )
            show_de_opt = st.checkbox(
                "혼합정수 진화 최적화(DE) 최적해 (★) 함께 표시",
                key="show_de_opt",
            )
            run_pareto = st.form_submit_button("다중 문양 파레토 프런트 계산", type="primary")

        pareto_context_key = (
            round(win_w, 4),
            round(y_sill, 4),
            round(y_head, 4),
            round(wall_az, 2),
            preset_key.value,
            int(frame_w_mm),
            round(w_cool, 3),
            round(w_heat, 3),
            round(active_eval.mean_winter_unshaded, 4),
            round(active_eval.heating_irradiance_wh_m2, 1),
            round(active_eval.cooling_irradiance_wh_m2, 1),
            objective_mode,
            tuple(p.value for p in selected_patterns),
            bool(show_de_opt),
        )

        if run_pareto:
            if not selected_patterns:
                st.warning("파레토 비교를 위해 최소 1개 이상의 문양을 선택해 주세요.")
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
                        active_eval.mean_winter_unshaded,
                        active_eval.heating_irradiance_wh_m2,
                        active_eval.cooling_irradiance_wh_m2,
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
                                active_eval.mean_winter_unshaded,
                                active_eval.heating_irradiance_wh_m2,
                                active_eval.cooling_irradiance_wh_m2,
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

                title_obj = "U_w" if objective_mode == "u_w" else "Coupled Net Load Q_net"
                xaxis_title = (
                    "EN ISO 10077-1 Thermal Transmittance U_w [W/(m²·K)] (Lower is better)"
                    if objective_mode == "u_w"
                    else "Eaves-Coupled Daily Net Thermal Load Q_net [Wh/(m²·day)] (Lower is better)"
                )
                fig_p.update_layout(
                    title=f"Pareto Front: Minimize {title_obj} vs. Maximize Effective Daylight (τ_eff)",
                    xaxis_title=xaxis_title,
                    yaxis_title="Effective Daylight Transmittance τ_eff [%] (Higher is better)",
                    height=380,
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
                    "조건이 변경되었습니다. **다중 문양 파레토 프런트 계산** 버튼을 눌러 그래프를 갱신해 주세요."
                )

        # Infiltration Sensitivity Chart inside Tab 3
        custom_ach50 = float(st.session_state["custom_ach50"])
        room_vol = float(st.session_state["room_vol"])
        delta_t = float(st.session_state["delta_t"])
        inf_df = compute_infiltration_comparison(
            uw=metrics.u_w,
            window_area=win_w * win_h,
            room_vol=room_vol,
            delta_t=delta_t,
            ach50_values=sorted({1.0, custom_ach50, 25.0, 45.0}),
        )
        fig_inf = go.Figure()
        labels = [f"ACH50={v:.1f}" for v in inf_df["ach50_h_inv"]]
        fig_inf.add_trace(
            go.Bar(x=labels, y=inf_df["conductive_loss_w"], name="창호 전도 손실 (W)", marker_color="#2563EB")
        )
        fig_inf.add_trace(
            go.Bar(x=labels, y=inf_df["infiltration_loss_w"], name="기밀 누기(침기) 손실 (W)", marker_color="#DC2626")
        )
        fig_inf.update_layout(
            barmode="group",
            title=f"침기(ACH50) vs 창호 전도 열손실 비교 (ΔT={delta_t:.1f} K, U_w={metrics.u_w:.2f} W/m²K)",
            yaxis_title="Heat Loss (W)",
            height=300,
            margin={"l": 40, "r": 20, "t": 45, "b": 40},
        )
        st.plotly_chart(fig_inf, use_container_width=True)

    with tab4:
        svg_dl_str = render_svg_string(geom, show_centerlines=False, laser_cut_mode=False)
        svg_laser_str = render_svg_string(geom, show_centerlines=False, laser_cut_mode=True)
        dl1, dl2, dl3 = st.columns(3)
        dl1.download_button(
            label="Download True-mm SVG",
            data=svg_dl_str.encode("utf-8"),
            file_name=f"chanssal_{selected_pattern.value}_{nx}x{ny}.svg",
            mime="image/svg+xml",
            use_container_width=True,
        )
        dl2.download_button(
            label="Download Laser-Cut SVG (0.1mm)",
            data=svg_laser_str.encode("utf-8"),
            file_name=f"chanssal_{selected_pattern.value}_{nx}x{ny}_laser.svg",
            mime="image/svg+xml",
            use_container_width=True,
        )
        dl3.download_button(
            label="Download Multi-Layer DXF",
            data=export_dxf_bytes(geom),
            file_name=f"chanssal_{selected_pattern.value}_{nx}x{ny}.dxf",
            mime="application/dxf",
            use_container_width=True,
        )

        st.markdown("#### 3D Printing Modular Joinery Export (STL `.zip` — 접착제 없는 주먹장 / 반턱 결구)")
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
            bed_choice = st.selectbox("3D 프린터 베드 규격", list(p_presets.keys()), index=0, key="print3d_bed_choice")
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
                    "전통 결구 방식 (Joinery Mode)",
                    options=[JoineryMode.SLIDING_DOVETAIL, JoineryMode.HALFLAP_DOVETAIL],
                    format_func=lambda m: (
                        "Sliding Dovetail (주먹장 — 0° overhang)"
                        if m is JoineryMode.SLIDING_DOVETAIL
                        else "Half-Lap Dovetail (반턱 + 주먹장 Z-lock)"
                    ),
                )
                scale_3d = pc2.slider("출력 축척 (Scale)", min_value=0.15, max_value=1.0, value=0.25, step=0.05)
                depth_mm = pc3.slider("압출 두께 (Depth mm)", min_value=8.0, max_value=30.0, value=float(bar_depth_mm), step=1.0)
                clearance_mm = pc3.slider("FDM 공차 (Clearance mm)", min_value=0.10, max_value=0.40, value=0.22, step=0.02)
                gen_stl = st.form_submit_button("모듈형 Watertight STL (.zip) 생성")

            current_3d_key = (
                selected_pattern.value,
                round(win_w, 4),
                round(win_h, 4),
                frame_w_mm,
                nx,
                ny,
                bar_w_mm,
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
                        "창살 또는 3D 프린터 파라미터가 변경되었습니다. **모듈형 Watertight STL (.zip) 생성**을 다시 눌러 최신 타일을 생성하세요."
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

    # ------------------------------------------------------------------
    # Zone D: Collapsible Detail Tuning Drawer (3 Columns)
    # ------------------------------------------------------------------
    with st.expander("⚙️ 세부 형상 및 단열·처마 상세 설정 (Detail Tuning Drawer)", expanded=False):
        d1, d2, d3 = st.columns(3)

        with d1:
            st.markdown("**1. 창살 세부 기하 (Lattice Fine Geometry)**")
            is_hex = selected_pattern.wallpaper_group == "p6m"
            st.slider(
                "Horizontal Cells (nx)",
                min_value=min_nx,
                max_value=10,
                step=1,
                key="nx",
            )
            st.slider(
                "Vertical Cells (ny)",
                min_value=min_ny,
                max_value=12,
                step=1,
                key="ny",
                disabled=is_hex,
                help=(
                    "Hexagonal/triangular (p6m) lattices tile isotropically from nx; vertical rows adjust automatically."
                    if is_hex
                    else None
                ),
            )
            if is_hex:
                st.caption("ℹ 육각/삼각(`p6m`) 문양은 `nx` 기준으로 등방성 타일링됩니다.")
            st.slider("창살 폭 bar_w (mm)", min_value=12, max_value=35, step=1, key="bar_w_mm")
            st.slider("외곽 울거미 폭 (mm)", min_value=25, max_value=60, step=5, key="frame_w_mm")
            st.slider("창살 깊이 bar_depth (mm)", min_value=8, max_value=30, step=1, key="bar_depth_mm")

        with d2:
            st.markdown("**2. 창호 물성 및 기밀 (Glazing & Infiltration)**")
            st.selectbox(
                "창호·한지 프리셋",
                options=list(GlazingPresetKey),
                format_func=lambda k: f"{GLAZING_PRESETS[k].name_ko} ({GLAZING_PRESETS[k].name_en})",
                key="preset_key",
            )
            st.slider("목표 기밀성 ACH50 (h⁻¹)", min_value=0.5, max_value=60.0, step=0.5, key="custom_ach50")
            st.slider("실내 체적 Room Vol (m³)", min_value=15.0, max_value=80.0, step=0.5, key="room_vol")
            st.slider("실내외 온도차 ΔT (K)", min_value=5.0, max_value=35.0, step=0.5, key="delta_t")

        with d3:
            st.markdown("**3. 처마 및 일사 가중치 (Eaves & Solar Weights)**")
            manual_on = st.checkbox("수동 처마 오버라이드 (Manual Eaves)", key="eaves_manual")
            if not manual_on:
                st.caption(
                    f"자동 최적화 처마 적용 중: L_e={opt_res.optimal_eaves.projection:.2f} m, "
                    f"g={opt_res.optimal_eaves.clearance:.2f} m"
                )
            st.slider(
                "처마 내밀기 L_e (m)",
                min_value=0.30,
                max_value=2.50,
                step=0.05,
                key="eaves_projection",
                disabled=not manual_on,
            )
            st.slider(
                "처마 여유고 g (m)",
                min_value=0.10,
                max_value=0.80,
                step=0.05,
                key="eaves_clearance",
                disabled=not manual_on,
            )
            st.slider("창대 높이 y_sill (m)", min_value=0.0, max_value=0.9, step=0.05, key="y_sill")
            st.slider("측면 처마 여유폭 (m)", min_value=0.0, max_value=1.0, step=0.05, key="side_ext")
            st.slider("지붕 물매 (°)", min_value=25.0, max_value=35.0, step=1.0, key="pitch_deg")
            st.checkbox(
                "전일 일사 창 (06:00–18:00)",
                key="use_full_day",
                help="동·서향 오전/오후 피크를 포함합니다. 해제 시 09:00–15:00 기준선으로 계산합니다.",
            )
            st.slider("여름 냉방 가중치 w_cool", min_value=0.2, max_value=2.0, step=0.05, key="w_cool")
            st.slider("겨울 난방 가중치 w_heat", min_value=0.2, max_value=2.0, step=0.05, key="w_heat")


# ---------------------------------------------------------------------------
# Main Application Entry Point (Zone A Sidebar + Fragment Cockpit)
# ---------------------------------------------------------------------------


def main() -> None:
    st.set_page_config(
        page_title="ChanssalOpt — Parametric-Hanok Cockpit",
        layout="wide",
    )
    init_session_state()

    st.title("ChanssalOpt — Parametric-Hanok Architectural Optimization Cockpit")
    st.caption(
        "Closed-loop annual VSA/3D eaves shading + 2.5D real-time room shadow projection + "
        "11 Korean Changsal lattices (pmm/cmm/p4m/p6m) + EN ISO 10077-1 Pareto & CAD/3D STL export."
    )

    with st.sidebar:
        st.subheader("1. 위치 및 시간 (Site & Solar Time)")
        site_name = st.selectbox("대지 프리셋", options=list(SITE_PRESETS.keys()), key="site_name")
        default_lat, default_lon = SITE_PRESETS[site_name]
        if site_name == "Custom":
            lat = float(
                st.number_input(
                    "Latitude (°N)",
                    min_value=-65.0,
                    max_value=65.0,
                    step=0.1,
                    key="custom_lat",
                )
            )
            lon = float(
                st.number_input(
                    "Longitude (°E)",
                    min_value=-180.0,
                    max_value=180.0,
                    step=0.1,
                    key="custom_lon",
                )
            )
        else:
            lat, lon = default_lat, default_lon
            st.caption(f"좌표: {lat:.4f}°N, {lon:.4f}°E")

        wall_az = float(
            st.slider(
                "외벽 방위각 (°; 180=정남)",
                min_value=90.0,
                max_value=270.0,
                step=5.0,
                key="wall_az",
            )
        )
        sim_season = str(
            st.radio(
                "시뮬레이션 절기",
                options=list(SEASON_PRESETS.keys()),
                key="sim_season",
            )
        )
        sim_hour = int(
            st.slider(
                "태양 시각 (Hour)",
                min_value=8,
                max_value=16,
                step=1,
                key="sim_hour",
            )
        )

        st.divider()
        st.subheader("2. 창호 및 창살 기본 설정")
        selected_pattern: PatternType = st.selectbox(
            "전통 창살 문양 (Pattern)",
            options=list(PatternType),
            format_func=lambda p: PATTERN_LABELS[p],
            key="pattern",
            on_change=_on_pattern_change,
        )
        win_w = float(
            st.slider("창 너비 W (m)", min_value=0.6, max_value=2.4, step=0.1, key="win_w")
        )
        win_h = float(
            st.slider("창 높이 H (m)", min_value=0.8, max_value=2.4, step=0.1, key="win_h")
        )

        st.divider()
        st.subheader("3. 목표 기반 자동 최적화")
        with st.form("pareto_opt_form"):
            max_uw = float(
                st.number_input(
                    "목표 상한 U_w (W/m²K)",
                    min_value=1.0,
                    max_value=6.0,
                    step=0.1,
                    key="opt_max_uw",
                )
            )
            min_vlt_pct = float(
                st.number_input(
                    "최소 유효 채광률 (%)",
                    min_value=5.0,
                    max_value=80.0,
                    step=2.5,
                    key="opt_min_vlt_pct",
                )
            )
            opt_scope = str(
                st.radio(
                    "탐색 범위",
                    options=[
                        "핵심 4대 문양 (띠살·아자살·정자살·귀갑살)",
                        "현재 선택 문양 내부",
                    ],
                    key="opt_scope",
                )
            )
            run_target_opt = st.form_submit_button("최적 창살/처마 탐색 실행", type="primary")

        if run_target_opt:
            y_sill = float(st.session_state["y_sill"])
            y_head = y_sill + win_h
            side_ext = float(st.session_state["side_ext"])
            w_cool = float(st.session_state["w_cool"])
            w_heat = float(st.session_state["w_heat"])
            use_full_day = bool(st.session_state["use_full_day"])
            frame_w_mm = int(st.session_state["frame_w_mm"])
            preset_key: GlazingPresetKey = st.session_state["preset_key"]

            opt_eaves_res = _cached_eaves_opt(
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
            ev = opt_eaves_res.evaluation
            scope_patterns = (
                list(_CORE_OPT_PATTERNS)
                if opt_scope.startswith("핵심")
                else [selected_pattern]
            )
            pool: list[ParetoCandidate] = []
            for pat in scope_patterns:
                p_res = _cached_pareto(
                    pat.value,
                    win_w,
                    y_sill,
                    y_head,
                    wall_az,
                    preset_key.value,
                    ev.mean_winter_unshaded,
                    ev.heating_irradiance_wh_m2,
                    ev.cooling_irradiance_wh_m2,
                    frame_w_mm / 1000.0,
                    "coupled_net_load",
                    w_cool,
                    w_heat,
                )
                pool.extend(p_res.all_candidates)

            feasible = [
                c
                for c in pool
                if c.u_w <= max_uw and (c.effective_vlt * 100.0) >= min_vlt_pct
            ]
            if feasible:
                best = min(feasible, key=lambda c: c.net_daily_thermal_load_wh_m2)
                banner_kind = "success"
                banner_msg = (
                    f"목표 조건 충족 최적해 적용 완료: **{PATTERN_LABELS[best.pattern]}** "
                    f"({best.nx}×{best.ny}, 살대 {best.bar_w * 1000:.0f} mm) — "
                    f"U_w={best.u_w:.2f} W/m²K, 유효 채광={best.effective_vlt * 100:.1f}%, "
                    f"처마 L_e={opt_eaves_res.optimal_eaves.projection:.2f} m"
                )
            elif pool:
                best = min(
                    pool,
                    key=lambda c: (
                        max(0.0, c.u_w - max_uw) / max(max_uw, 0.1)
                        + max(0.0, min_vlt_pct / 100.0 - c.effective_vlt) / 0.5,
                        c.net_daily_thermal_load_wh_m2,
                    ),
                )
                banner_kind = "info"
                banner_msg = (
                    f"제약을 동시 충족하는 해가 없어 최근접 타협안을 적용했습니다: **{PATTERN_LABELS[best.pattern]}** "
                    f"({best.nx}×{best.ny}, 살대 {best.bar_w * 1000:.0f} mm) — "
                    f"U_w={best.u_w:.2f} W/m²K, 유효 채광={best.effective_vlt * 100:.1f}%"
                )
            else:
                best = None

            if best is not None:
                st.session_state["_pending_opt_apply"] = {
                    "pattern": best.pattern,
                    "nx": int(best.nx),
                    "ny": int(best.ny),
                    "bar_w_mm": int(round(best.bar_w * 1000.0)),
                    "eaves_manual": False,
                    "eaves_projection": round(float(opt_eaves_res.optimal_eaves.projection), 2),
                    "eaves_clearance": round(float(opt_eaves_res.optimal_eaves.clearance), 2),
                    "opt_applied_banner": (banner_kind, banner_msg),
                }
                st.rerun()

    render_cockpit_workspace(
        lat=lat,
        lon=lon,
        wall_az=wall_az,
        sim_season=sim_season,
        sim_hour=sim_hour,
        selected_pattern=selected_pattern,
        win_w=win_w,
        win_h=win_h,
    )


if __name__ == "__main__":
    main()
