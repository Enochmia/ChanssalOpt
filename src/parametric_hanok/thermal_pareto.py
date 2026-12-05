"""Micro-scale EN ISO 10077-1 thermal physics, infiltration sensitivity, and Pareto engine.

Couples macro hourly eaves shading (``sun_eaves.py``) with micro Korean lattice
boolean geometry (``lattice_symmetry.py``) in a closed-loop optimization engine:

- **EN ISO 10077-1 Window Thermal Transmittance:**
  ``U_w = (A_g * U_g + A_f * U_f + l_g * psi) / (A_g + A_f)``
  Explicitly couples lattice boundary perimeter ``l_g`` to thermal transmittance.
- **3 Verified Glazing Presets (Capturing Thermal Inversion):**
  1. Traditional 1-ply Hanji (``U_g = 5.77 > U_f = 2.82`` — wood insulates better)
  2. Traditional 2-ply Hanji Double Window (``U_g = 2.83 ~= U_f = 2.82`` — neutral)
  3. Modern Shin-Hanok Low-E Double Glazing (``U_g = 1.10 < U_f = 2.82`` — thermal inversion)
- **Infiltration (``ACH50``) Sensitivity:**
  Quantifies conductive window loss vs. blower-door airtightness leakage loss
  (KIEAE Shin-Hanok field data: ``ACH50 = 8.42–78.38 h^-1``).
- **Hybrid Discrete–Continuous Pareto Front:**
  Enumerates integer grid divisions ``(nx, ny)`` combined with continuous bar
  width sweeps ``w in [w_min, w_max]`` (plus optional mixed-integer
  ``scipy.optimize.differential_evolution(..., integrality=[True, True, False])``),
  avoiding linear Bang-Bang extreme solutions and ``SLSQP`` step-function silent
  failures.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Sequence

import numpy as np
import pandas as pd
from scipy.optimize import brentq, differential_evolution

from parametric_hanok.lattice_symmetry import (
    LatticeGeometryResult,
    PatternType,
    build_lattice_geometry,
)
from parametric_hanok.sun_eaves import AnnualSolarResult, WindowGeom

# Air volumetric heat capacity constant: rho * c_p / 3600 ~= 0.33 Wh / (m^3 * K)
AIR_HEAT_CAPACITY_WH_M3K: float = 0.33
# KIEAE standard leakage divisor: ACH_natural ~= ACH50 / 20
KIEAE_ACH50_DIVISOR: float = 20.0
# Representative days per heating/cooling season (4 months each)
HEATING_REP_DAYS: int = 4
COOLING_REP_DAYS: int = 4
DEFAULT_HEATING_DELTA_T: float = 22.4


class GlazingPresetKey(str, Enum):
    """Supported Hanok glazing & framing material presets."""

    HANJI_1PLY = "hanji_1ply"
    HANJI_2PLY = "hanji_2ply"
    SHIN_HANOK_LOWE = "shin_hanok_lowe"


@dataclass(frozen=True)
class GlazingPreset:
    """Verified fenestration thermophysical parameters (SI units).

    References
    ----------
    - EN ISO 10077-1: R_si = 0.13, R_se = 0.04 m^2*K/W; l_g * psi glazing-bar bridge
    - UK BRE BR 443: Softwood pine frame lambda = 0.13 W/(m*K), 24 mm -> U_f = 2.82
    - MDPI Sustainability (2018) & BioResources (2018): Hanok window U_g, SHGC
    """

    key: GlazingPresetKey
    name_en: str
    name_ko: str
    u_f: float          # Frame / lattice wood U-value [W/(m^2*K)]
    u_g: float          # Glazing / Hanji center U-value [W/(m^2*K)]
    psi: float          # Linear thermal bridge transmittance [W/(m*K)]
    shgc: float         # Solar Heat Gain Coefficient [0, 1]
    vlt: float          # Visible Light Transmittance [0, 1]
    airtight_grade: str # Airtightness premise note

    @property
    def has_thermal_inversion(self) -> bool:
        """True when glazing insulates better than the pine wood lattice (U_g < U_f)."""
        return self.u_g < self.u_f


GLAZING_PRESETS: dict[GlazingPresetKey, GlazingPreset] = {
    GlazingPresetKey.HANJI_1PLY: GlazingPreset(
        key=GlazingPresetKey.HANJI_1PLY,
        name_en="Traditional 1-ply Hanji",
        name_ko="전통 1겹 한지 단창",
        u_f=2.82,
        u_g=5.77,
        psi=0.00,
        shgc=0.29,
        vlt=0.50,
        airtight_grade="Traditional timber sash (high infiltration risk unless weatherstripped)",
    ),
    GlazingPresetKey.HANJI_2PLY: GlazingPreset(
        key=GlazingPresetKey.HANJI_2PLY,
        name_en="Traditional 2-ply Hanji Double Window (20 mm air gap)",
        name_ko="전통 2겹 한지 이중창 (20 mm 공기층)",
        u_f=2.82,
        u_g=2.83,
        psi=0.02,
        shgc=0.22,
        vlt=0.35,
        airtight_grade="Double timber sash (moderate airtightness)",
    ),
    GlazingPresetKey.SHIN_HANOK_LOWE: GlazingPreset(
        key=GlazingPresetKey.SHIN_HANOK_LOWE,
        name_en="Modern Shin-Hanok Low-E Double Glazing",
        name_ko="신한옥 로이 복층 시스템창",
        u_f=2.82,
        u_g=1.10,
        psi=0.04,
        shgc=0.56,
        vlt=0.72,
        airtight_grade="KS F 2292 Grade 1 system window (airtight premise)",
    ),
}


def get_glazing_preset(key: GlazingPresetKey | str) -> GlazingPreset:
    """Look up a verified glazing preset by enum or string key."""
    enum_key = GlazingPresetKey(key) if isinstance(key, str) else key
    return GLAZING_PRESETS[enum_key]


@dataclass(frozen=True)
class ThermalMetrics:
    """EN ISO 10077-1 thermal & eaves-coupled optical metrics for one lattice."""

    preset_key: GlazingPresetKey
    u_w: float                                # Full ISO 10077-1 U_w [W/(m^2*K)]
    u_w_area_only: float                      # Naive area-weighted U_w (without l_g*psi)
    thermal_bridge_delta_u: float             # (l_g * psi) / A_tot [W/(m^2*K)]
    aperture_ratio: float                     # A_g / A_tot
    wood_ratio: float                         # A_f / A_tot
    effective_vlt: float                      # (A_g / A_tot) * VLT * S_avg
    effective_shgc: float                     # (A_g / A_tot) * SHGC * S_avg
    winter_solar_gain_wh: float               # Coupled winter transmitted solar gain [Wh]
    summer_solar_gain_wh: float               # Coupled summer transmitted solar gain [Wh]
    l_g: float                                # Wood-glazing boundary perimeter [m]
    winter_solar_gain_daily_wh_m2: float = 0.0
    summer_solar_gain_daily_wh_m2: float = 0.0
    net_daily_thermal_load_wh_m2: float = 0.0


@dataclass(frozen=True)
class ParetoCandidate:
    """Single evaluated design point in the discrete–continuous search space."""

    pattern: PatternType
    nx: int
    ny: int
    bar_w: float
    u_w: float
    u_w_area_only: float
    effective_vlt: float
    wood_ratio: float
    l_g: float
    winter_solar_gain_wh: float
    is_pareto_optimal: bool = False
    summer_solar_gain_wh: float = 0.0
    net_daily_thermal_load_wh_m2: float = 0.0


@dataclass(frozen=True)
class ParetoFrontResult:
    """Complete candidate grid and non-dominated Pareto front for one pattern."""

    pattern: PatternType
    preset: GlazingPreset
    all_candidates: tuple[ParetoCandidate, ...]
    pareto_front: tuple[ParetoCandidate, ...]
    summary_df: pd.DataFrame


def calculate_iso10077_uw(
    geom: LatticeGeometryResult,
    preset: GlazingPreset | GlazingPresetKey | str,
    shading: Optional[AnnualSolarResult] = None,
    *,
    delta_t_heating: float = DEFAULT_HEATING_DELTA_T,
    w_cool_penalty: float = 1.0,
    w_heat_benefit: float = 0.65,
) -> ThermalMetrics:
    """Compute EN ISO 10077-1 window transmittance ``U_w`` and eaves-coupled metrics.

    Formula:
        ``U_w = (A_g * U_g + A_f * U_f + l_g * psi) / (A_g + A_f)``

    If ``shading`` (from ``sun_eaves.evaluate_annual_solar_load``) is supplied,
    couples macro hourly unshaded fraction ``S_avg`` directly into effective
    visible light transmittance ``tau_eff = (A_g / A_tot) * VLT * S_avg``,
    winter/summer transmitted solar gains, and eaves-coupled net daily thermal
    load ``Q_net`` (Wh/m^2/day).
    """
    p = preset if isinstance(preset, GlazingPreset) else get_glazing_preset(preset)

    a_total = geom.A_g + geom.A_f
    if a_total <= 0.0:
        raise ValueError(f"Total window area must be positive, got {a_total}")

    u_area_only = (geom.A_g * p.u_g + geom.A_f * p.u_f) / a_total
    bridge_delta = (geom.l_g * p.psi) / a_total
    u_w = u_area_only + bridge_delta

    aperture_ratio = geom.A_g / a_total
    wood_ratio = geom.A_f / a_total
    winter_cond_daily_wh_m2 = u_w * delta_t_heating * 24.0

    if shading is not None:
        s_winter = float(np.clip(shading.mean_winter_unshaded, 0.0, 1.0))
        winter_gain = geom.A_g * p.shgc * shading.heating_irradiance_wh_m2
        summer_gain = geom.A_g * p.shgc * shading.cooling_irradiance_wh_m2
        i_heat_day = shading.heating_irradiance_wh_m2 / float(HEATING_REP_DAYS)
        i_cool_day = shading.cooling_irradiance_wh_m2 / float(COOLING_REP_DAYS)
        winter_gain_daily_wh_m2 = aperture_ratio * p.shgc * i_heat_day
        summer_gain_daily_wh_m2 = aperture_ratio * p.shgc * i_cool_day
    else:
        s_winter = 1.0
        winter_gain = 0.0
        summer_gain = 0.0
        winter_gain_daily_wh_m2 = 0.0
        summer_gain_daily_wh_m2 = 0.0

    net_daily_load = (
        winter_cond_daily_wh_m2
        - w_heat_benefit * winter_gain_daily_wh_m2
        + w_cool_penalty * summer_gain_daily_wh_m2
    )

    effective_vlt = aperture_ratio * p.vlt * s_winter
    effective_shgc = aperture_ratio * p.shgc * s_winter

    return ThermalMetrics(
        preset_key=p.key,
        u_w=float(u_w),
        u_w_area_only=float(u_area_only),
        thermal_bridge_delta_u=float(bridge_delta),
        aperture_ratio=float(aperture_ratio),
        wood_ratio=float(wood_ratio),
        effective_vlt=float(effective_vlt),
        effective_shgc=float(effective_shgc),
        winter_solar_gain_wh=float(winter_gain),
        summer_solar_gain_wh=float(summer_gain),
        l_g=float(geom.l_g),
        winter_solar_gain_daily_wh_m2=float(winter_gain_daily_wh_m2),
        summer_solar_gain_daily_wh_m2=float(summer_gain_daily_wh_m2),
        net_daily_thermal_load_wh_m2=float(net_daily_load),
    )


def compute_infiltration_comparison(
    uw: float,
    window_area: float,
    room_vol: float = 31.1,
    delta_t: float = 22.4,
    ach50_values: Sequence[float] = (1.0, 10.0, 25.0, 45.0),
) -> pd.DataFrame:
    """Compare conductive window heat loss against infiltration heat loss (W).

    Defaults reflect the audit benchmark for a standard Hanok bedroom in Seoul
    January (3.6 x 3.6 x 2.4 m = 31.1 m^3, Delta T = 22.4 K) across KIEAE
    blower-door airtightness regimes (``ACH50`` from KS F 2292 Grade 1 ~1.0 to
    leaky traditional joinery ~45 h^-1).
    """
    if uw < 0.0 or window_area <= 0.0 or room_vol <= 0.0 or delta_t < 0.0:
        raise ValueError("Physical parameters for heat-loss comparison must be valid")

    q_cond = uw * window_area * delta_t
    rows = []
    for ach50 in ach50_values:
        if ach50 < 0.0:
            raise ValueError(f"ACH50 must be non-negative, got {ach50}")
        ach_natural = ach50 / KIEAE_ACH50_DIVISOR
        q_inf = AIR_HEAT_CAPACITY_WH_M3K * room_vol * ach_natural * delta_t
        q_tot = q_cond + q_inf
        if q_cond > 0.0:
            ratio = q_inf / q_cond
        elif q_inf == 0.0:
            ratio = 0.0
        else:
            ratio = float("inf")
        rows.append(
            {
                "ach50_h_inv": float(ach50),
                "ach_natural_h_inv": float(ach_natural),
                "conductive_loss_w": float(q_cond),
                "infiltration_loss_w": float(q_inf),
                "total_loss_w": float(q_tot),
                "infiltration_to_conduction_ratio": float(ratio),
                "infiltration_share_pct": float(100.0 * q_inf / q_tot) if q_tot > 0.0 else 0.0,
            }
        )
    return pd.DataFrame(rows)


def extract_pareto_front(
    candidates: Sequence[ParetoCandidate],
    tol: float = 1e-9,
    objective_mode: str = "u_w",
) -> list[ParetoCandidate]:
    """Return non-dominated Pareto-optimal points (minimize thermal metric, maximize VLT).

    Parameters
    ----------
    objective_mode:
        ``"u_w"`` minimizes EN ISO 10077-1 ``U_w``; ``"coupled_net_load"``
        minimizes eaves-coupled daily net thermal load ``net_daily_thermal_load_wh_m2``.
    """
    if objective_mode not in ("u_w", "coupled_net_load"):
        raise ValueError(
            f"objective_mode must be 'u_w' or 'coupled_net_load', got {objective_mode!r}"
        )
    if not candidates:
        return []

    def _primary(c: ParetoCandidate) -> float:
        return c.u_w if objective_mode == "u_w" else c.net_daily_thermal_load_wh_m2

    # Sort by ascending primary thermal objective, then descending effective_vlt
    ordered = sorted(candidates, key=lambda c: (_primary(c), -c.effective_vlt))
    front: list[ParetoCandidate] = []
    best_vlt = -float("inf")

    for cand in ordered:
        if cand.effective_vlt > best_vlt + tol:
            front.append(
                ParetoCandidate(
                    pattern=cand.pattern,
                    nx=cand.nx,
                    ny=cand.ny,
                    bar_w=cand.bar_w,
                    u_w=cand.u_w,
                    u_w_area_only=cand.u_w_area_only,
                    effective_vlt=cand.effective_vlt,
                    wood_ratio=cand.wood_ratio,
                    l_g=cand.l_g,
                    winter_solar_gain_wh=cand.winter_solar_gain_wh,
                    is_pareto_optimal=True,
                    summer_solar_gain_wh=cand.summer_solar_gain_wh,
                    net_daily_thermal_load_wh_m2=cand.net_daily_thermal_load_wh_m2,
                )
            )
            best_vlt = cand.effective_vlt

    return front


def compute_pattern_pareto_front(
    pattern: PatternType | str,
    window: WindowGeom,
    preset: GlazingPreset | GlazingPresetKey | str,
    shading: Optional[AnnualSolarResult] = None,
    frame_w: float = 0.04,
    nx_values: Optional[Sequence[int]] = None,
    ny_values: Optional[Sequence[int]] = None,
    bar_w_values: Sequence[float] = (0.012, 0.016, 0.020, 0.026, 0.032),
    objective_mode: str = "u_w",
    delta_t_heating: float = DEFAULT_HEATING_DELTA_T,
    w_cool_penalty: float = 1.0,
    w_heat_benefit: float = 0.65,
) -> ParetoFrontResult:
    """Run hybrid discrete–continuous Pareto sweep over ``(nx, ny, bar_w)``.

    Avoids gradient-based ``SLSQP`` silent failure on integer step-function
    tilings and prevents linear Bang-Bang extreme solutions by enforcing
    structural stiffness bounds ``w in [w_min, w_max]`` (e.g. 12–32 mm) and
    computing the exact multi-objective Pareto front (``U_w`` or eaves-coupled
    net thermal load vs ``effective_vlt``).
    """
    if objective_mode not in ("u_w", "coupled_net_load"):
        raise ValueError(
            f"objective_mode must be 'u_w' or 'coupled_net_load', got {objective_mode!r}"
        )
    pat = PatternType(pattern) if isinstance(pattern, str) else pattern
    p = preset if isinstance(preset, GlazingPreset) else get_glazing_preset(preset)

    if nx_values is None:
        if pat is PatternType.WAN_JA_SAL:
            nx_values = (1, 2)
        elif pat in (PatternType.A_JA_SAL, PatternType.SUTDAE_SAL):
            nx_values = (1, 2, 3)
        elif pat is PatternType.YONG_JA_SAL:
            nx_values = (2, 3)
        else:
            nx_values = (3, 4, 5, 6)

    if ny_values is None:
        if pat in (PatternType.WAN_JA_SAL, PatternType.A_JA_SAL, PatternType.SUTDAE_SAL):
            ny_values = (2, 3, 4)
        elif pat is PatternType.YONG_JA_SAL:
            ny_values = (2, 3, 4)
        else:
            ny_values = (4, 6, 8)

    all_cands: list[ParetoCandidate] = []
    for nx in nx_values:
        for ny in ny_values:
            # For p6m hexagonal tiling, ny does not alter geometry; evaluate once per nx
            if pat.wallpaper_group == "p6m" and ny != ny_values[0]:
                continue
            for bar_w in bar_w_values:
                geom = build_lattice_geometry(
                    pattern=pat,
                    window_w=window.width,
                    window_h=window.height,
                    frame_w=frame_w,
                    nx=int(nx),
                    ny=int(ny),
                    bar_w=float(bar_w),
                )
                if not geom.is_connected or geom.A_g <= 0.0:
                    continue
                metrics = calculate_iso10077_uw(
                    geom,
                    p,
                    shading=shading,
                    delta_t_heating=delta_t_heating,
                    w_cool_penalty=w_cool_penalty,
                    w_heat_benefit=w_heat_benefit,
                )
                all_cands.append(
                    ParetoCandidate(
                        pattern=pat,
                        nx=int(nx),
                        ny=int(ny),
                        bar_w=float(bar_w),
                        u_w=metrics.u_w,
                        u_w_area_only=metrics.u_w_area_only,
                        effective_vlt=metrics.effective_vlt,
                        wood_ratio=metrics.wood_ratio,
                        l_g=metrics.l_g,
                        winter_solar_gain_wh=metrics.winter_solar_gain_wh,
                        is_pareto_optimal=False,
                        summer_solar_gain_wh=metrics.summer_solar_gain_wh,
                        net_daily_thermal_load_wh_m2=metrics.net_daily_thermal_load_wh_m2,
                    )
                )

    front = extract_pareto_front(all_cands, objective_mode=objective_mode)
    front_keys = {(c.nx, c.ny, c.bar_w) for c in front}

    annotated = tuple(
        ParetoCandidate(
            pattern=c.pattern,
            nx=c.nx,
            ny=c.ny,
            bar_w=c.bar_w,
            u_w=c.u_w,
            u_w_area_only=c.u_w_area_only,
            effective_vlt=c.effective_vlt,
            wood_ratio=c.wood_ratio,
            l_g=c.l_g,
            winter_solar_gain_wh=c.winter_solar_gain_wh,
            is_pareto_optimal=((c.nx, c.ny, c.bar_w) in front_keys),
            summer_solar_gain_wh=c.summer_solar_gain_wh,
            net_daily_thermal_load_wh_m2=c.net_daily_thermal_load_wh_m2,
        )
        for c in all_cands
    )

    summary_df = pd.DataFrame(
        [
            {
                "pattern": c.pattern.value,
                "nx": c.nx,
                "ny": c.ny,
                "bar_w_mm": c.bar_w * 1000.0,
                "u_w": c.u_w,
                "u_w_area_only": c.u_w_area_only,
                "effective_vlt": c.effective_vlt,
                "wood_ratio": c.wood_ratio,
                "l_g_m": c.l_g,
                "winter_solar_gain_wh": c.winter_solar_gain_wh,
                "summer_solar_gain_wh": c.summer_solar_gain_wh,
                "net_daily_thermal_load_wh_m2": c.net_daily_thermal_load_wh_m2,
                "is_pareto_optimal": c.is_pareto_optimal,
            }
            for c in annotated
        ]
    )

    return ParetoFrontResult(
        pattern=pat,
        preset=p,
        all_candidates=annotated,
        pareto_front=tuple(front),
        summary_df=summary_df,
    )


def solve_mixed_integer_de(
    pattern: PatternType | str,
    window: WindowGeom,
    preset: GlazingPreset | GlazingPresetKey | str,
    shading: Optional[AnnualSolarResult] = None,
    frame_w: float = 0.04,
    nx_bounds: tuple[int, int] = (2, 8),
    ny_bounds: tuple[int, int] = (2, 10),
    bar_w_bounds: tuple[float, float] = (0.012, 0.035),
    u_w_weight: float = 0.5,
    vlt_weight: float = 0.5,
    seed: int = 42,
    maxiter: int = 25,
    objective_mode: str = "u_w",
    delta_t_heating: float = DEFAULT_HEATING_DELTA_T,
    w_cool_penalty: float = 1.0,
    w_heat_benefit: float = 0.65,
) -> ParetoCandidate:
    """Mixed-integer scalarized search using SciPy ``differential_evolution``.

    Uses ``integrality=[True, True, False]`` for ``(nx, ny, bar_w)`` so integer
    tiling counts are handled natively without finite-difference gradient failure.
    """
    if objective_mode not in ("u_w", "coupled_net_load"):
        raise ValueError(
            f"objective_mode must be 'u_w' or 'coupled_net_load', got {objective_mode!r}"
        )
    pat = PatternType(pattern) if isinstance(pattern, str) else pattern
    p = preset if isinstance(preset, GlazingPreset) else get_glazing_preset(preset)

    u_ref = max(p.u_f, p.u_g)
    load_ref = max(p.u_f, p.u_g) * max(delta_t_heating, 1.0) * 24.0
    vlt_ref = max(p.vlt, 1e-6)

    def _obj(x: np.ndarray) -> float:
        nx = int(round(x[0]))
        ny = int(round(x[1]))
        bar_w = float(x[2])
        geom = build_lattice_geometry(
            pattern=pat,
            window_w=window.width,
            window_h=window.height,
            frame_w=frame_w,
            nx=nx,
            ny=ny,
            bar_w=bar_w,
        )
        if not geom.is_connected or geom.A_g <= 0.0:
            return 1e6
        m = calculate_iso10077_uw(
            geom,
            p,
            shading=shading,
            delta_t_heating=delta_t_heating,
            w_cool_penalty=w_cool_penalty,
            w_heat_benefit=w_heat_benefit,
        )
        if objective_mode == "coupled_net_load":
            return float(
                u_w_weight * (m.net_daily_thermal_load_wh_m2 / load_ref)
                - vlt_weight * (m.effective_vlt / vlt_ref)
            )
        return float(u_w_weight * (m.u_w / u_ref) - vlt_weight * (m.effective_vlt / vlt_ref))

    res = differential_evolution(
        _obj,
        bounds=[nx_bounds, ny_bounds, bar_w_bounds],
        integrality=[True, True, False],
        seed=seed,
        maxiter=maxiter,
        popsize=6,
        polish=False,
    )

    best_nx = int(round(res.x[0]))
    best_ny = int(round(res.x[1]))
    best_w = float(res.x[2])
    geom = build_lattice_geometry(
        pattern=pat,
        window_w=window.width,
        window_h=window.height,
        frame_w=frame_w,
        nx=best_nx,
        ny=best_ny,
        bar_w=best_w,
    )
    if not geom.is_connected or geom.A_g <= 0.0:
        raise RuntimeError(
            f"No feasible connected lattice design found for {pat.value} within bounds "
            f"nx={nx_bounds}, ny={ny_bounds}, bar_w={bar_w_bounds}"
        )
    m = calculate_iso10077_uw(
        geom,
        p,
        shading=shading,
        delta_t_heating=delta_t_heating,
        w_cool_penalty=w_cool_penalty,
        w_heat_benefit=w_heat_benefit,
    )
    return ParetoCandidate(
        pattern=pat,
        nx=best_nx,
        ny=best_ny,
        bar_w=best_w,
        u_w=m.u_w,
        u_w_area_only=m.u_w_area_only,
        effective_vlt=m.effective_vlt,
        wood_ratio=m.wood_ratio,
        l_g=m.l_g,
        winter_solar_gain_wh=m.winter_solar_gain_wh,
        is_pareto_optimal=True,
        summer_solar_gain_wh=m.summer_solar_gain_wh,
        net_daily_thermal_load_wh_m2=m.net_daily_thermal_load_wh_m2,
    )


def compare_patterns_at_matched_wood_ratio(
    patterns: Sequence[tuple[PatternType, int, int]],
    target_wood_ratio: float = 0.35,
    window_w: float = 1.0,
    window_h: float = 1.5,
    frame_w: float = 0.04,
    preset: GlazingPreset | GlazingPresetKey | str = GlazingPresetKey.SHIN_HANOK_LOWE,
    bar_w_bracket: tuple[float, float] = (0.004, 0.060),
) -> pd.DataFrame:
    """Calibrate ``bar_w`` via ``brentq`` so each pattern hits ``target_wood_ratio``.

    Demonstrates why EN ISO 10077-1 ``l_g * psi`` is essential: even when
    different patterns have the exact same wood area fraction (e.g. 35.0%),
    their full ``U_w`` values diverge sharply due to boundary perimeter ``l_g``.
    """
    p = preset if isinstance(preset, GlazingPreset) else get_glazing_preset(preset)
    rows = []
    for pat, nx, ny in patterns:
        def _residual(w: float) -> float:
            g = build_lattice_geometry(
                pattern=pat,
                window_w=window_w,
                window_h=window_h,
                frame_w=frame_w,
                nx=nx,
                ny=ny,
                bar_w=w,
            )
            return g.wood_ratio - target_wood_ratio

        r_lo = _residual(bar_w_bracket[0])
        r_hi = _residual(bar_w_bracket[1])
        if r_lo * r_hi > 0.0:
            raise ValueError(
                f"Target wood ratio {target_wood_ratio:.3f} is outside achievable range "
                f"[{r_lo + target_wood_ratio:.3f}, {r_hi + target_wood_ratio:.3f}] "
                f"for pattern {pat.value} ({nx}x{ny}) over bar_w_bracket={bar_w_bracket}"
            )
        w_sol = float(brentq(_residual, bar_w_bracket[0], bar_w_bracket[1], xtol=1e-5))
        geom = build_lattice_geometry(
            pattern=pat,
            window_w=window_w,
            window_h=window_h,
            frame_w=frame_w,
            nx=nx,
            ny=ny,
            bar_w=w_sol,
        )
        m = calculate_iso10077_uw(geom, p)
        rows.append(
            {
                "pattern": pat.value,
                "wallpaper_group": pat.wallpaper_group,
                "nx": nx,
                "ny": ny,
                "bar_w_mm": w_sol * 1000.0,
                "wood_ratio": geom.wood_ratio,
                "glazing_holes": len(geom.glazing_holes),
                "l_g_m": geom.l_g,
                "u_w_area_only": m.u_w_area_only,
                "u_w_iso10077": m.u_w,
                "thermal_bridge_delta_u": m.thermal_bridge_delta_u,
            }
        )
    return pd.DataFrame(rows)
