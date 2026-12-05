"""Macro-scale annual solar shading and Hanok eaves optimization engine.

Implements:
- 12-month hourly (09:00–15:00) NREL SPA solar position & Ineichen clear-sky
  Plane-of-Array (POA) irradiance via ``pvlib`` (BSD-3-Clause).
- Exact Vertical Shadow Angle (VSA) and 3D finite-width side-spilling polygon
  shading via ``Shapely`` (BSD-3-Clause; GEOS LGPL-2.1).
- Continuous multi-start optimization of eaves projection (L_e) and clearance
  (g = y_e - y_head) capturing Korea's August thermal lag.
- 2-day solstice-noon closed-form baseline for quantitative benchmarking.
- Reference catenary/quadratic roof drainage curve (visual/drainage metric
  only; mathematically non-optimizable for direct shading since dJ/dk == 0).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Optional, Sequence

import numpy as np
import pandas as pd
import pvlib
from scipy.optimize import minimize
from shapely.geometry import Polygon, box

# Representative days per month:
# - Jun 21 (Summer Solstice), Dec 21 (Winter Solstice)
# - Mar 21 & Sep 23 (Equinoxes), Aug 15 (Peak Korean heatwave / thermal lag)
# - 15th for remaining months
REPRESENTATIVE_MONTH_DAYS: tuple[tuple[int, int], ...] = (
    (1, 15),
    (2, 15),
    (3, 21),
    (4, 15),
    (5, 15),
    (6, 21),
    (7, 15),
    (8, 15),
    (9, 23),
    (10, 15),
    (11, 15),
    (12, 21),
)

COOLING_MONTHS: frozenset[int] = frozenset({6, 7, 8, 9})
HEATING_MONTHS: frozenset[int] = frozenset({11, 12, 1, 2})
FULL_DAY_HOURS: tuple[int, ...] = tuple(range(6, 19))  # 06:00–18:00 (captures East/West peaks)
SOUTH_COOLING_MONTHS: frozenset[int] = frozenset({12, 1, 2, 3})
SOUTH_HEATING_MONTHS: frozenset[int] = frozenset({5, 6, 7, 8})

_AZIMUTH_SINGULARITY_EPS_DEG: float = 1e-6


@dataclass(frozen=True)
class WindowGeom:
    """Facade window aperture geometry in local wall coordinates (meters).

    Local wall coordinate convention (standing outside facing the facade):
    - ``x``: horizontal along facade [0, width] (for a South wall, +x is East)
    - ``y``: vertical upwards from floor [y_sill, y_head]
    - ``wall_azimuth``: compass azimuth of outward wall normal in degrees
      (0 = North, 90 = East, 180 = South, 270 = West).
    """

    width: float = 2.0
    y_sill: float = 0.4
    y_head: float = 2.0
    wall_azimuth: float = 180.0

    def __post_init__(self) -> None:
        if self.width <= 0.0:
            raise ValueError(f"window width must be positive, got {self.width}")
        if self.y_sill < 0.0:
            raise ValueError(f"y_sill must be non-negative, got {self.y_sill}")
        if self.y_head <= self.y_sill:
            raise ValueError(
                f"y_head ({self.y_head}) must exceed y_sill ({self.y_sill})"
            )

    @property
    def height(self) -> float:
        """Window opening height in meters."""
        return self.y_head - self.y_sill

    @property
    def area(self) -> float:
        """Window opening area in square meters."""
        return self.width * self.height


@dataclass(frozen=True)
class EavesGeom:
    """Hanok eaves overhang geometry (meters).

    Parameters
    ----------
    projection:
        Horizontal eaves projection ``L_e`` measured outward from wall plane.
    clearance:
        Vertical clearance ``g = y_e - y_head`` between eaves tip and window head.
    side_left:
        Lateral eaves extension beyond left edge of window (West edge for South wall).
    side_right:
        Lateral eaves extension beyond right edge of window (East edge for South wall).
    """

    projection: float
    clearance: float = 0.3
    side_left: float = 0.3
    side_right: float = 0.3

    def __post_init__(self) -> None:
        if self.projection < 0.0:
            raise ValueError(
                f"eaves projection must be non-negative, got {self.projection}"
            )
        if self.clearance < 0.0:
            raise ValueError(
                f"eaves clearance must be non-negative, got {self.clearance}"
            )
        if self.side_left < 0.0 or self.side_right < 0.0:
            raise ValueError("side eaves extensions must be non-negative")

    def eaves_height(self, window: WindowGeom) -> float:
        """Return absolute height ``y_e`` of the eaves tip above floor (m)."""
        return window.y_head + self.clearance


@dataclass(frozen=True)
class EavesBounds:
    """Search bounds for continuous eaves optimization (meters)."""

    projection: tuple[float, float] = (0.30, 2.50)
    clearance: tuple[float, float] = (0.10, 0.80)

    def __post_init__(self) -> None:
        p_lo, p_hi = self.projection
        c_lo, c_hi = self.clearance
        if p_lo < 0.0 or p_lo > p_hi:
            raise ValueError(f"Invalid projection bounds: {self.projection}")
        if c_lo < 0.0 or c_lo > c_hi:
            raise ValueError(f"Invalid clearance bounds: {self.clearance}")


@dataclass(frozen=True)
class AnnualSolarResult:
    """Aggregated annual hourly shading and irradiance metrics for an eaves design."""

    hourly_df: pd.DataFrame
    monthly_summary: pd.DataFrame
    cooling_irradiance_wh_m2: float
    heating_irradiance_wh_m2: float
    objective_value: float
    mean_summer_unshaded: float
    mean_winter_unshaded: float
    aug15_noon_unshaded: float


@dataclass(frozen=True)
class EavesOptResult:
    """Result of annual eaves optimization alongside the 2-day solstice baseline."""

    optimal_eaves: EavesGeom
    evaluation: AnnualSolarResult
    solstice_baseline_eaves: EavesGeom
    solstice_baseline_eval: AnnualSolarResult
    success: bool
    message: str
    nfev: int


def _resolve_timezone(lat: float, lon: float, tz: Optional[str] = None) -> str:
    """Resolve IANA timezone string from coordinates or fixed UTC offset."""
    if tz is not None:
        return tz
    # Use KST (Asia/Seoul, UTC+9) for Korean Peninsula coordinates
    if 33.0 <= lat <= 43.5 and 124.0 <= lon <= 132.0:
        return "Asia/Seoul"
    offset_hours = int(round(lon / 15.0))
    if offset_hours == 0:
        return "UTC"
    # IANA Etc/GMT uses POSIX inverted signs (Etc/GMT-2 == UTC+02:00)
    if offset_hours > 0:
        return f"Etc/GMT-{offset_hours}"
    return f"Etc/GMT+{-offset_hours}"


def normalize_relative_azimuth(sun_azimuth_deg: float, wall_azimuth_deg: float) -> float:
    """Return relative solar azimuth gamma = sun_az - wall_az wrapped to [-180, 180)."""
    return ((sun_azimuth_deg - wall_azimuth_deg + 180.0) % 360.0) - 180.0


def get_annual_solar_table(
    lat: float,
    lon: float,
    year: int = 2026,
    wall_azimuth: float = 180.0,
    hours: Sequence[int] = (9, 10, 11, 12, 13, 14, 15),
    tz: Optional[str] = None,
    altitude_m: float = 50.0,
) -> pd.DataFrame:
    """Compute 12-month representative-day hourly solar vectors & clear-sky POA irradiance.

    Uses ``pvlib`` NREL SPA for solar position and Ineichen clear-sky model for
    direct/diffuse irradiance projected onto a vertical facade (tilt = 90 deg).

    Parameters
    ----------
    lat, lon:
        Site latitude and longitude in decimal degrees.
    year:
        Calendar year for ephemeris evaluation (default: 2026).
    wall_azimuth:
        Facade outward normal azimuth in degrees (180.0 = South).
    hours:
        Local clock hours to sample on each representative day (default: 09–15h).
    tz:
        Optional IANA timezone string. Defaults to ``Asia/Seoul`` on the Korean
        peninsula or fixed ``round(lon / 15)`` UTC offset elsewhere.
    altitude_m:
        Site elevation above sea level in meters.

    Returns
    -------
    pd.DataFrame
        Columns: ``month``, ``day``, ``hour``, ``altitude_deg``, ``zenith_deg``,
        ``azimuth_deg``, ``rel_azimuth_deg``, ``dni``, ``ghi``, ``dhi``,
        ``poa_direct``, ``poa_diffuse``, ``poa_global``.
    """
    if not (-90.0 <= lat <= 90.0):
        raise ValueError(f"latitude must be within [-90, 90], got {lat}")
    if not (-180.0 <= lon <= 180.0):
        raise ValueError(f"longitude must be within [-180, 180], got {lon}")

    tz_obj = _resolve_timezone(lat, lon, tz=tz)
    timestamps = [
        pd.Timestamp(year=year, month=m, day=d, hour=h, minute=0, tz=tz_obj)
        for m, d in REPRESENTATIVE_MONTH_DAYS
        for h in hours
    ]
    times = pd.DatetimeIndex(timestamps)

    loc = pvlib.location.Location(
        latitude=lat, longitude=lon, tz=tz_obj, altitude=altitude_m
    )
    solpos = loc.get_solarposition(times)
    try:
        clearsky = loc.get_clearsky(times, model="ineichen")
    except ImportError:
        # Fallback when optional PyTables backend is absent in older pvlib
        clearsky = loc.get_clearsky(times, model="ineichen", linke_turbidity=3.0)

    poa = pvlib.irradiance.get_total_irradiance(
        surface_tilt=90.0,
        surface_azimuth=wall_azimuth,
        solar_zenith=solpos["apparent_zenith"],
        solar_azimuth=solpos["azimuth"],
        dni=clearsky["dni"],
        ghi=clearsky["ghi"],
        dhi=clearsky["dhi"],
    )

    rel_az = ((solpos["azimuth"].to_numpy() - wall_azimuth + 180.0) % 360.0) - 180.0

    def _clean_irr(arr) -> np.ndarray:
        return np.maximum(np.nan_to_num(np.asarray(arr, dtype=float), nan=0.0, posinf=0.0, neginf=0.0), 0.0)

    df = pd.DataFrame(
        {
            "month": times.month,
            "day": times.day,
            "hour": times.hour,
            "altitude_deg": solpos["apparent_elevation"].to_numpy(),
            "zenith_deg": solpos["apparent_zenith"].to_numpy(),
            "azimuth_deg": solpos["azimuth"].to_numpy(),
            "rel_azimuth_deg": rel_az,
            "dni": _clean_irr(clearsky["dni"].to_numpy()),
            "ghi": _clean_irr(clearsky["ghi"].to_numpy()),
            "dhi": _clean_irr(clearsky["dhi"].to_numpy()),
            "poa_direct": _clean_irr(poa["poa_direct"].to_numpy()),
            "poa_diffuse": _clean_irr(poa["poa_diffuse"].to_numpy()),
            "poa_global": _clean_irr(poa["poa_global"].to_numpy()),
        },
        index=times,
    )
    return df


def compute_vsa_deg(altitude_deg: float, rel_azimuth_deg: float) -> Optional[float]:
    """Compute Vertical Shadow Angle (VSA / profile angle) in degrees.

    Returns ``None`` when the sun is at/below the horizon or behind/parallel to
    the facade (``|rel_azimuth_deg| >= 90 - eps``), avoiding ``cos(90 deg) == 0``.
    """
    if altitude_deg <= 0.0:
        return None
    if abs(rel_azimuth_deg) >= 90.0 - _AZIMUTH_SINGULARITY_EPS_DEG:
        return None
    if altitude_deg >= 90.0 - _AZIMUTH_SINGULARITY_EPS_DEG:
        return 90.0

    alpha_rad = math.radians(altitude_deg)
    gamma_rad = math.radians(rel_azimuth_deg)
    tan_vsa = math.tan(alpha_rad) / math.cos(gamma_rad)
    return math.degrees(math.atan(tan_vsa))


def compute_2d_vsa_shading_fraction(
    eaves: EavesGeom,
    window: WindowGeom,
    altitude_deg: float,
    rel_azimuth_deg: float,
) -> float:
    """Compute infinite-width 2D VSA shaded fraction in [0.0, 1.0].

    Useful for comparing infinite-width VSA shading against 3D finite-width
    side-spilling shading.
    """
    if altitude_deg <= 0.0 or abs(rel_azimuth_deg) >= 90.0 - _AZIMUTH_SINGULARITY_EPS_DEG:
        return 1.0
    if eaves.projection <= 0.0:
        return 0.0
    if altitude_deg >= 90.0 - _AZIMUTH_SINGULARITY_EPS_DEG:
        return 1.0

    alpha_rad = math.radians(altitude_deg)
    gamma_rad = math.radians(rel_azimuth_deg)
    tan_vsa = math.tan(alpha_rad) / math.cos(gamma_rad)

    y_e = eaves.eaves_height(window)
    y_shadow = y_e - eaves.projection * tan_vsa

    if y_shadow <= window.y_sill:
        return 1.0
    if y_shadow >= window.y_head:
        return 0.0
    return float((window.y_head - y_shadow) / window.height)


def compute_3d_shading_fraction(
    eaves: EavesGeom,
    window: WindowGeom,
    altitude_deg: float,
    rel_azimuth_deg: float,
) -> float:
    """Compute exact 3D finite-width shaded area fraction on the window aperture.

    Projects the rectangular horizontal eaves canopy
    ``[-side_left, width + side_right] x {y_e} x [0, L_e]`` onto the facade
    plane ``z = 0`` as a parallelogram and intersects it with the window
    aperture rectangle ``[0, width] x [y_sill, y_head]`` via Shapely.

    Guards against division-by-zero singularities at ``|rel_azimuth_deg| == 90``
    and zenith ``altitude_deg == 90``, returning ``1.0`` (no direct sunlight
    entering) when the sun is below the horizon, directly overhead, or behind
    the facade.
    """
    if altitude_deg <= 0.0 or abs(rel_azimuth_deg) >= 90.0 - _AZIMUTH_SINGULARITY_EPS_DEG:
        return 1.0
    if eaves.projection <= 0.0:
        return 0.0
    if altitude_deg >= 90.0 - _AZIMUTH_SINGULARITY_EPS_DEG:
        return 1.0

    alpha_rad = math.radians(altitude_deg)
    gamma_rad = math.radians(rel_azimuth_deg)
    cos_g = math.cos(gamma_rad)
    tan_vsa = math.tan(alpha_rad) / cos_g

    y_e = eaves.eaves_height(window)
    y_shadow = y_e - eaves.projection * tan_vsa
    dx = eaves.projection * math.tan(gamma_rad)

    x0 = -eaves.side_left
    x1 = window.width + eaves.side_right

    shadow_poly = Polygon(
        [
            (x0, y_e),
            (x1, y_e),
            (x1 + dx, y_shadow),
            (x0 + dx, y_shadow),
        ]
    )
    window_box = box(0.0, window.y_sill, window.width, window.y_head)
    shaded_area = shadow_poly.intersection(window_box).area
    return float(np.clip(shaded_area / window.area, 0.0, 1.0))


def solstice_closed_form_eaves(
    lat: float,
    window: WindowGeom,
    fixed_clearance: Optional[float] = 0.3,
    side_left: float = 0.3,
    side_right: float = 0.3,
) -> EavesGeom:
    """Compute the naive 2-day solstice-noon closed-form eaves baseline.

    Uses Cooper (1969) solstice declinations (automatically inverting summer
    and winter declination signs in the Southern Hemisphere ``lat < 0``).
    If ``fixed_clearance`` is given, solves for the minimum projection ``L_e``
    that achieves 100% shading at summer solstice noon. If ``fixed_clearance``
    is ``None``, solves the 2-equation closed-form system for both ``L_e`` and
    ``y_e`` (100% shaded at summer noon, 100% exposed at winter noon).
    """
    decl_summer = 23.45 if lat >= 0.0 else -23.45
    decl_winter = -decl_summer
    alpha_summer = 90.0 - abs(lat - decl_summer)
    alpha_winter = 90.0 - abs(lat - decl_winter)

    if alpha_summer <= 0.0 or alpha_winter <= 0.0:
        raise ValueError(
            f"Solstice noon altitude non-positive at latitude {lat} deg"
        )

    # Guard overhead summer zenith (|lat| == 23.45 deg -> alpha_summer == 90 deg)
    if alpha_summer >= 90.0 - _AZIMUTH_SINGULARITY_EPS_DEG:
        return EavesGeom(
            projection=0.0,
            clearance=fixed_clearance if fixed_clearance is not None else 0.3,
            side_left=side_left,
            side_right=side_right,
        )

    tan_s = math.tan(math.radians(alpha_summer))
    tan_w = math.tan(math.radians(alpha_winter))

    if fixed_clearance is not None:
        y_e = window.y_head + fixed_clearance
        l_e = (y_e - window.y_sill) / tan_s
        return EavesGeom(
            projection=max(l_e, 0.0),
            clearance=fixed_clearance,
            side_left=side_left,
            side_right=side_right,
        )

    if tan_s <= tan_w:
        raise ValueError("Summer altitude must exceed winter altitude")
    l_e = (window.y_head - window.y_sill) / (tan_s - tan_w)
    y_e = window.y_head + l_e * tan_w
    return EavesGeom(
        projection=max(l_e, 0.0),
        clearance=max(y_e - window.y_head, 0.0),
        side_left=side_left,
        side_right=side_right,
    )


def evaluate_annual_solar_load(
    eaves: EavesGeom,
    window: WindowGeom,
    solar_df: pd.DataFrame,
    w_cool: float = 1.0,
    w_heat: float = 0.65,
    southern_hemisphere: bool = False,
) -> AnnualSolarResult:
    """Evaluate hourly 3D shading and weighted annual cooling/heating irradiance.

    Objective minimized by ``optimize_eaves``:
        ``J(L_e, g) = w_cool * sum_{cooling}(I_unshaded) - w_heat * sum_{heating}(I_unshaded)``
    where cooling/heating months automatically flip for Southern Hemisphere sites.
    """
    alts = solar_df["altitude_deg"].to_numpy()
    rel_azs = solar_df["rel_azimuth_deg"].to_numpy()
    poa_dir = solar_df["poa_direct"].to_numpy()

    shaded = np.array(
        [
            compute_3d_shading_fraction(eaves, window, float(a), float(g))
            for a, g in zip(alts, rel_azs)
        ],
        dtype=float,
    )
    unshaded = 1.0 - shaded
    unshaded_poa = poa_dir * unshaded

    result_df = solar_df.copy()
    result_df["shaded_fraction"] = shaded
    result_df["unshaded_fraction"] = unshaded
    result_df["unshaded_poa_direct"] = unshaded_poa

    cool_months = SOUTH_COOLING_MONTHS if southern_hemisphere else COOLING_MONTHS
    heat_months = SOUTH_HEATING_MONTHS if southern_hemisphere else HEATING_MONTHS

    months = result_df["month"].to_numpy()
    cool_mask = np.isin(months, list(cool_months))
    heat_mask = np.isin(months, list(heat_months))
    sunlit_mask = (alts > 0.0) & (np.abs(rel_azs) < 90.0 - _AZIMUTH_SINGULARITY_EPS_DEG)

    cooling_irr = float(np.sum(unshaded_poa[cool_mask]))
    heating_irr = float(np.sum(unshaded_poa[heat_mask]))
    obj_val = float(w_cool * cooling_irr - w_heat * heating_irr)

    cool_sunlit = cool_mask & sunlit_mask
    heat_sunlit = heat_mask & sunlit_mask
    mean_summer_unshaded = (
        float(np.mean(unshaded[cool_sunlit])) if np.any(cool_sunlit) else 0.0
    )
    mean_winter_unshaded = (
        float(np.mean(unshaded[heat_sunlit])) if np.any(heat_sunlit) else 0.0
    )

    peak_lag_month = 2 if southern_hemisphere else 8
    aug_noon = result_df[(result_df["month"] == peak_lag_month) & (result_df["hour"] == 12)]
    aug15_noon_unshaded = (
        float(aug_noon["unshaded_fraction"].iloc[0]) if len(aug_noon) > 0 else 0.0
    )

    monthly_summary = (
        result_df.groupby("month", as_index=False)
        .agg(
            mean_shaded_fraction=("shaded_fraction", "mean"),
            mean_unshaded_fraction=("unshaded_fraction", "mean"),
            total_poa_direct_wh_m2=("poa_direct", "sum"),
            unshaded_poa_direct_wh_m2=("unshaded_poa_direct", "sum"),
        )
    )

    return AnnualSolarResult(
        hourly_df=result_df,
        monthly_summary=monthly_summary,
        cooling_irradiance_wh_m2=cooling_irr,
        heating_irradiance_wh_m2=heating_irr,
        objective_value=obj_val,
        mean_summer_unshaded=mean_summer_unshaded,
        mean_winter_unshaded=mean_winter_unshaded,
        aug15_noon_unshaded=aug15_noon_unshaded,
    )


def optimize_eaves(
    window: WindowGeom,
    solar_df: pd.DataFrame,
    bounds: Optional[EavesBounds] = None,
    w_cool: float = 1.0,
    w_heat: float = 0.65,
    side_left: float = 0.3,
    side_right: float = 0.3,
    lat_for_baseline: float = 37.5665,
) -> EavesOptResult:
    """Optimize eaves projection ``L_e`` and vertical clearance ``g`` via SciPy.

    Uses multi-start bounded Powell search over the piecewise-smooth annual
    3D shading integral (no closed-form solution exists). Also evaluates the
    2-day solstice-noon closed-form baseline for direct quantitative comparison.
    """
    eb = bounds or EavesBounds()
    scipy_bounds = [eb.projection, eb.clearance]
    southern_hemi = lat_for_baseline < 0.0
    cool_months = SOUTH_COOLING_MONTHS if southern_hemi else COOLING_MONTHS
    heat_months = SOUTH_HEATING_MONTHS if southern_hemi else HEATING_MONTHS

    # Pre-extract numpy arrays for fast inner-loop evaluation
    alts = solar_df["altitude_deg"].to_numpy()
    rel_azs = solar_df["rel_azimuth_deg"].to_numpy()
    poa_dir = solar_df["poa_direct"].to_numpy()
    months = solar_df["month"].to_numpy()

    cool_idx = np.where(np.isin(months, list(cool_months)))[0]
    heat_idx = np.where(np.isin(months, list(heat_months)))[0]
    active_idx = np.concatenate([cool_idx, heat_idx])
    weights = np.concatenate(
        [
            np.full(len(cool_idx), w_cool, dtype=float),
            np.full(len(heat_idx), -w_heat, dtype=float),
        ]
    )

    active_alts = alts[active_idx]
    active_rel_azs = rel_azs[active_idx]
    active_poa = poa_dir[active_idx]
    window_box = box(0.0, window.y_sill, window.width, window.y_head)
    win_area = window.area
    x0 = -side_left
    x1 = window.width + side_right

    # Precompute trig terms for active sunlit timestamps
    valid_mask = (
        (active_alts > 0.0)
        & (active_alts < 90.0 - _AZIMUTH_SINGULARITY_EPS_DEG)
        & (np.abs(active_rel_azs) < 90.0 - _AZIMUTH_SINGULARITY_EPS_DEG)
        & (active_poa > 0.0)
    )

    try:
        baseline_eaves = solstice_closed_form_eaves(
            lat=lat_for_baseline,
            window=window,
            fixed_clearance=0.3,
            side_left=side_left,
            side_right=side_right,
        )
    except ValueError:
        baseline_eaves = EavesGeom(
            projection=eb.projection[0],
            clearance=min(max(0.3, eb.clearance[0]), eb.clearance[1]),
            side_left=side_left,
            side_right=side_right,
        )
    baseline_eval = evaluate_annual_solar_load(
        baseline_eaves,
        window,
        solar_df,
        w_cool=w_cool,
        w_heat=w_heat,
        southern_hemisphere=southern_hemi,
    )

    if not np.any(valid_mask):
        return EavesOptResult(
            optimal_eaves=baseline_eaves,
            evaluation=baseline_eval,
            solstice_baseline_eaves=baseline_eaves,
            solstice_baseline_eval=baseline_eval,
            success=False,
            message="No sunlit direct-beam hours on facade; optimization skipped.",
            nfev=0,
        )

    v_tan_vsa = np.tan(np.radians(active_alts[valid_mask])) / np.cos(
        np.radians(active_rel_azs[valid_mask])
    )
    v_tan_gamma = np.tan(np.radians(active_rel_azs[valid_mask]))
    v_w_poa = weights[valid_mask] * active_poa[valid_mask]

    def _objective(x: np.ndarray) -> float:
        l_e = float(np.clip(x[0], eb.projection[0], eb.projection[1]))
        g = float(np.clip(x[1], eb.clearance[0], eb.clearance[1]))
        y_e = window.y_head + g

        total = 0.0
        for tan_vsa, tan_g, w_poa in zip(v_tan_vsa, v_tan_gamma, v_w_poa):
            y_sh = y_e - l_e * tan_vsa
            dx = l_e * tan_g
            poly = Polygon([(x0, y_e), (x1, y_e), (x1 + dx, y_sh), (x0 + dx, y_sh)])
            shaded_frac = poly.intersection(window_box).area / win_area
            unshaded_frac = max(0.0, min(1.0, 1.0 - shaded_frac))
            total += w_poa * unshaded_frac
        return float(total)

    starts = [
        (0.6, 0.2),
        (1.0, 0.3),
        (1.5, 0.5),
    ]
    best_res = None
    total_nfev = 0
    for s_l, s_g in starts:
        x_init = np.array(
            [
                np.clip(s_l, eb.projection[0], eb.projection[1]),
                np.clip(s_g, eb.clearance[0], eb.clearance[1]),
            ],
            dtype=float,
        )
        res = minimize(
            _objective,
            x0=x_init,
            method="Powell",
            bounds=scipy_bounds,
            options={"xtol": 1e-3, "ftol": 1e-2, "maxiter": 200},
        )
        total_nfev += int(res.nfev)
        if best_res is None or res.fun < best_res.fun:
            best_res = res

    assert best_res is not None
    opt_eaves = EavesGeom(
        projection=float(best_res.x[0]),
        clearance=float(best_res.x[1]),
        side_left=side_left,
        side_right=side_right,
    )
    opt_eval = evaluate_annual_solar_load(
        opt_eaves,
        window,
        solar_df,
        w_cool=w_cool,
        w_heat=w_heat,
        southern_hemisphere=southern_hemi,
    )

    return EavesOptResult(
        optimal_eaves=opt_eaves,
        evaluation=opt_eval,
        solstice_baseline_eaves=baseline_eaves,
        solstice_baseline_eval=baseline_eval,
        success=bool(best_res.success),
        message=str(best_res.message),
        nfev=total_nfev,
    )


def generate_roof_profile_curve(
    eaves: EavesGeom,
    window: WindowGeom,
    pitch_deg: float = 29.0,
    sag_ratio: float = 0.08,
    n_points: int = 50,
) -> tuple[np.ndarray, np.ndarray]:
    """Generate a monotonically descending concave-upward Hanok roof profile.

    Architectural reference & rainwater drainage visualization ONLY (traditional
    *mulmae* pitch 25–35 deg, avg 29 deg). Because ``dy/dx <= 0`` across
    ``[0, L_e]``, this curvature has zero effect on direct beam shadow position
    (``dJ/dk == 0``) and is intentionally excluded from optimization variables.

    Returns
    -------
    tuple[np.ndarray, np.ndarray]
        ``(x_coords, y_coords)`` from wall junction ``x = 0`` to eaves tip
        ``x = L_e`` in meters.
    """
    if not (10.0 <= pitch_deg <= 60.0):
        raise ValueError(f"pitch_deg must be in [10, 60], got {pitch_deg}")
    if not (0.0 <= sag_ratio <= 0.25):
        raise ValueError(f"sag_ratio must be in [0, 0.25], got {sag_ratio}")
    if n_points < 2:
        raise ValueError("n_points must be >= 2")

    l_e = eaves.projection
    y_e = eaves.eaves_height(window)
    y_top = y_e + l_e * math.tan(math.radians(pitch_deg))

    # Quadratic Bézier from P0=(0, y_top) to P2=(L_e, y_e) with control point P1
    # lowered by sag_ratio * (y_top - y_e) while keeping dy/dx <= 0 everywhere.
    t = np.linspace(0.0, 1.0, n_points)
    p0 = np.array([0.0, y_top])
    p2 = np.array([l_e, y_e])
    mid_y = 0.5 * (y_top + y_e) - sag_ratio * (y_top - y_e)
    # Clamp control point y >= y_e so derivative stays monotonically non-positive
    p1 = np.array([0.5 * l_e, max(mid_y, y_e)])

    pts = (
        ((1.0 - t) ** 2)[:, None] * p0
        + (2.0 * (1.0 - t) * t)[:, None] * p1
        + (t ** 2)[:, None] * p2
    )
    return pts[:, 0], pts[:, 1]
