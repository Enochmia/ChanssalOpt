"""Micro-scale Korean traditional window lattice (*Changsal*) symmetry engine.

Implements 11 authentic Korean traditional *Changsal* geometric patterns using
exact 2D homogeneous affine transformation matrices and Shapely boolean
geometry (all spatial quantities in **meters**; CAD exporters convert to mm).
``get_point_group_matrices`` provides all 6 crystallographic point-group
generators (``p2``, ``p4``, ``pmm``, ``cmm``, ``p4m``, ``p6m``), while the 11
traditional Korean lattice drawings instantiate the 4 constructible reflection
groups (``pmm``, ``cmm``, ``p4m``, ``p6m``):

- ``TTI_SAL`` (띠살, ``pmm``): dense vertical stiles with banded horizontal rails
- ``A_JA_SAL`` (아자살 · 亞, ``pmm``): central square framed by 亞-shaped orthogonal bars
- ``JEONG_JA_SAL`` (정자살 · 井, ``p4m``): uniform orthogonal square grid
- ``BIT_SAL`` (빗살, ``p4m``): pure 45°/135° diagonal rhombus lattice (no orthogonal bars)
- ``GYEOKJA_BIT_SAL`` (격자빗살 · 격자교살, ``p4m``): orthogonal grid + 45°/135° diagonals
- ``YONG_JA_SAL`` (용자살 · 用, ``pmm``, CLI key ``"cmm"``): sparse open rectangular lattice for bright *Yeongchang*
- ``WAN_JA_SAL`` (완자살, ``p4m``, CLI key ``"p4"``): interlocking squares with mitered corner junctions
- ``GWIGAP_SAL`` (귀갑살, ``p6m``): 60° hexagonal tortoiseshell honeycomb
- ``SUTDAE_SAL`` (숫대살 · 줏대살, ``cmm``): woven counting-rod (*Sangaji*) orthogonal bars
- ``SOSEUL_TRI_SAL`` (세모솟을빗살, ``p6m``): 30°/150° diagonals + verticals at intersections
- ``SOSEUL_HEX_SAL`` (육모솟을빗살, ``p6m``): 30°/150° diagonals + verticals at midpoints

4-Stage Computational Geometry Pipeline
---------------------------------------
1. **Affine Group Generation:** Apply 3x3 homogeneous rotation, reflection, and
   translation matrices to each pattern's fundamental domain centerlines.
2. **Duplicate Coincident Edge Removal:** Quantize segment endpoints to
   ``tol_mm`` (default 1e-4 mm = 1e-7 m), canonicalize endpoint order
   (``p0 < p1``), and remove duplicates so laser/CNC cutters never burn a path
   twice.
3. **Rectangular Frame Clipping & Connectivity Verification:** Clip centerlines
   to the inner *Ulgeomi* aperture via Shapely ``.intersection()``, strip
   segments collinear with the outer frame boundary (preventing uneven frame
   notches), and verify graph connectivity (zero floating segments).
4. **Boolean Union & Physical Metrics:** Buffer centerlines by ``bar_w / 2``,
   merge with the outer frame ring via ``shapely.unary_union`` to eliminate
   double-counted ``bar_w^2`` intersection areas, and compute exact wood area
   ``A_f``, glazing aperture area ``A_g``, and wood–glazing boundary perimeter
   ``l_g`` for EN ISO 10077-1 thermal transmittance.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from enum import Enum
import math
from typing import Sequence

import numpy as np
from shapely.geometry import LineString, MultiLineString, Point, Polygon, box
from shapely.ops import unary_union


class PatternType(str, Enum):
    """Authentic Korean traditional *Changsal* patterns mapped to wallpaper groups."""

    TTI_SAL = "pmm"                     # 띠살 (pmm)
    A_JA_SAL = "pmm_aja"                # 아자살 · 亞 (pmm)
    JEONG_JA_SAL = "p4m"                # 정자살 · 井 (p4m)
    BIT_SAL = "p4m_diag"                # 빗살 · 순수 45°/135° (p4m)
    GYEOKJA_BIT_SAL = "p4m_grid_diag"   # 격자빗살 · 격자교살 (p4m)
    YONG_JA_SAL = "cmm"                 # 용자살 · 用 (pmm)
    WAN_JA_SAL = "p4"                   # 완자살 · 연귀짜임 겹사각형 (p4m)
    GWIGAP_SAL = "p6m"                  # 귀갑살 · 정육각 (p6m)
    SUTDAE_SAL = "cmm_sutdae"           # 숫대살 · 줏대살 (cmm)
    SOSEUL_TRI_SAL = "p6m_soseul_tri"   # 세모솟을빗살 (p6m)
    SOSEUL_HEX_SAL = "p6m_soseul_hex"   # 육모솟을빗살 (p6m)

    @property
    def wallpaper_group(self) -> str:
        """Return canonical IUCr wallpaper group symbol."""
        if self in (PatternType.TTI_SAL, PatternType.A_JA_SAL, PatternType.YONG_JA_SAL):
            return "pmm"
        if self is PatternType.SUTDAE_SAL:
            return "cmm"
        if self in (
            PatternType.JEONG_JA_SAL,
            PatternType.BIT_SAL,
            PatternType.GYEOKJA_BIT_SAL,
            PatternType.WAN_JA_SAL,
        ):
            return "p4m"
        if self in (
            PatternType.GWIGAP_SAL,
            PatternType.SOSEUL_TRI_SAL,
            PatternType.SOSEUL_HEX_SAL,
        ):
            return "p6m"
        return self.value


WALLPAPER_SIX_CORE: tuple[PatternType, ...] = (
    PatternType.TTI_SAL,
    PatternType.SUTDAE_SAL,
    PatternType.JEONG_JA_SAL,
    PatternType.BIT_SAL,
    PatternType.WAN_JA_SAL,
    PatternType.GWIGAP_SAL,
)

Segment2D = tuple[tuple[float, float], tuple[float, float]]


@dataclass(frozen=True)
class LatticeGeometryResult:
    """Verified boolean geometry and EN ISO 10077-1 metrics for a window lattice.

    All linear dimensions are in meters (m) and areas in square meters (m^2).
    """

    pattern: PatternType
    wallpaper_group: str
    window_w: float
    window_h: float
    frame_w: float
    nx: int
    ny: int
    bar_w: float
    outer_frame: Polygon
    inner_box: Polygon
    wood_polygon: Polygon
    glazing_holes: tuple[Polygon, ...]
    centerlines: tuple[LineString, ...]
    A_tot: float
    A_f: float
    A_g: float
    l_g: float
    wood_ratio: float
    is_connected: bool
    floating_component_count: int
    duplicate_edges_removed: int


# ---------------------------------------------------------------------------
# 2D Homogeneous Affine Transformation Matrices (3x3)
# ---------------------------------------------------------------------------


def mat_identity() -> np.ndarray:
    """Return 3x3 identity affine matrix."""
    return np.eye(3, dtype=float)


def mat_translate(dx: float, dy: float) -> np.ndarray:
    """Return 3x3 2D translation matrix."""
    return np.array(
        [[1.0, 0.0, dx], [0.0, 1.0, dy], [0.0, 0.0, 1.0]],
        dtype=float,
    )


def mat_scale(sx: float, sy: float) -> np.ndarray:
    """Return 3x3 2D scaling matrix."""
    return np.array(
        [[sx, 0.0, 0.0], [0.0, sy, 0.0], [0.0, 0.0, 1.0]],
        dtype=float,
    )


def mat_rotate(angle_deg: float, cx: float = 0.0, cy: float = 0.0) -> np.ndarray:
    """Return 3x3 counter-clockwise rotation matrix about ``(cx, cy)``."""
    norm_deg = angle_deg % 360.0
    if abs(norm_deg) < 1e-12 or abs(norm_deg - 360.0) < 1e-12:
        c, s = 1.0, 0.0
    elif abs(norm_deg - 90.0) < 1e-12:
        c, s = 0.0, 1.0
    elif abs(norm_deg - 180.0) < 1e-12:
        c, s = -1.0, 0.0
    elif abs(norm_deg - 270.0) < 1e-12:
        c, s = 0.0, -1.0
    else:
        rad = math.radians(angle_deg)
        c = math.cos(rad)
        s = math.sin(rad)
    rot = np.array(
        [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]],
        dtype=float,
    )
    if cx == 0.0 and cy == 0.0:
        return rot
    return mat_translate(cx, cy) @ rot @ mat_translate(-cx, -cy)


def mat_reflect_x(cx: float = 0.0) -> np.ndarray:
    """Return 3x3 reflection matrix across vertical line ``x = cx``."""
    ref = np.array(
        [[-1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        dtype=float,
    )
    if cx == 0.0:
        return ref
    return mat_translate(cx, 0.0) @ ref @ mat_translate(-cx, 0.0)


def mat_reflect_y(cy: float = 0.0) -> np.ndarray:
    """Return 3x3 reflection matrix across horizontal line ``y = cy``."""
    ref = np.array(
        [[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, 1.0]],
        dtype=float,
    )
    if cy == 0.0:
        return ref
    return mat_translate(0.0, cy) @ ref @ mat_translate(0.0, -cy)


def apply_affine_to_segments(
    segments: Sequence[Segment2D],
    matrix: np.ndarray,
) -> list[Segment2D]:
    """Apply a 3x3 homogeneous affine matrix to a sequence of 2D segments."""
    out: list[Segment2D] = []
    for (x0, y0), (x1, y1) in segments:
        p0 = matrix @ np.array([x0, y0, 1.0], dtype=float)
        p1 = matrix @ np.array([x1, y1, 1.0], dtype=float)
        out.append(((float(p0[0]), float(p0[1])), (float(p1[0]), float(p1[1]))))
    return out


# ---------------------------------------------------------------------------
# Stage 1: Wallpaper Group Point-Group Generators & Fundamental Domains
# ---------------------------------------------------------------------------


def get_point_group_matrices(
    group: str,
    cx: float = 0.5,
    cy: float = 0.5,
) -> list[np.ndarray]:
    """Return the point-group affine symmetry matrices for a wallpaper group.

    Parameters
    ----------
    group:
        One of ``pmm``, ``cmm``, ``p4``, ``p4m``, ``p6m``, ``p2``.
    cx, cy:
        Symmetry center of the unit cell (default ``(0.5, 0.5)`` for unit
        square; ``(0.0, 0.0)`` for hexagonal ``p6m``).
    """
    if group == "p2":
        return [mat_identity(), mat_rotate(180.0, cx, cy)]

    if group in ("pmm", "cmm"):
        return [
            mat_identity(),
            mat_reflect_x(cx),
            mat_reflect_y(cy),
            mat_rotate(180.0, cx, cy),
        ]

    if group == "p4":
        return [
            mat_rotate(angle, cx, cy)
            for angle in (0.0, 90.0, 180.0, 270.0)
        ]

    if group == "p4m":
        mx = mat_reflect_x(cx)
        mats: list[np.ndarray] = []
        for angle in (0.0, 90.0, 180.0, 270.0):
            r = mat_rotate(angle, cx, cy)
            mats.append(r)
            mats.append(r @ mx)
        return mats

    if group == "p6m":
        mx = mat_reflect_x(cx)
        mats = []
        for angle in (0.0, 60.0, 120.0, 180.0, 240.0, 300.0):
            r = mat_rotate(angle, cx, cy)
            mats.append(r)
            mats.append(r @ mx)
        return mats

    raise ValueError(f"Unsupported wallpaper group: {group!r}")


def _fundamental_domain_unit_segments(pattern: PatternType) -> list[Segment2D]:
    """Return fundamental-domain centerlines in canonical unit-cell coordinates.

    For rectangular/square patterns, the unit cell is ``[0, 1] x [0, 1]``
    centered at ``(0.5, 0.5)``.
    For hexagonal ``p6m`` patterns (``GWIGAP_SAL``, ``SOSEUL_TRI_SAL``,
    ``SOSEUL_HEX_SAL``), the unit cell is centered at ``(0.0, 0.0)`` with
    lattice spacing ``a = 1.0``.
    """
    if pattern is PatternType.TTI_SAL:
        # 띠살 (pmm): continuous vertical stiles + banded horizontal rails.
        return [
            ((0.0, 0.0), (0.0, 0.5)),
            ((0.0, 0.0), (0.5, 0.0)),
            ((0.0, 0.20), (0.5, 0.20)),
        ]

    if pattern is PatternType.A_JA_SAL:
        # 아자살 · 亞 (pmm): exact 5x7 integer-grid fundamental quadrant [0,0.5]^2.
        # Central 3x3 open square [1/5,4/5] x [2/7,5/7], three 1x1 boxes above
        # and below, side 1x1 square flanked by 1x2 vertical slots, and double
        # horizontal bridge rectangles connecting stacked 亞 motifs.
        return [
            ((0.0, 0.0), (0.5, 0.0)),
            ((0.0, 1.0 / 7.0), (0.5, 1.0 / 7.0)),
            ((1.0 / 5.0, 2.0 / 7.0), (0.5, 2.0 / 7.0)),
            ((0.0, 3.0 / 7.0), (1.0 / 5.0, 3.0 / 7.0)),
            ((0.0, 0.0), (0.0, 0.5)),
            ((1.0 / 5.0, 1.0 / 7.0), (1.0 / 5.0, 0.5)),
            ((2.0 / 5.0, 0.0), (2.0 / 5.0, 2.0 / 7.0)),
        ]

    if pattern is PatternType.JEONG_JA_SAL:
        # 정자살 · 井 (p4m): uniform orthogonal square grid.
        return [
            ((1.0, 0.5), (1.0, 1.0)),
        ]

    if pattern is PatternType.BIT_SAL:
        # 빗살 · 교살 (p4m): pure 45° / 135° diagonal rhombus lattice (NO
        # orthogonal horizontal/vertical crossbars).
        return [
            ((0.5, 0.5), (1.0, 1.0)),
        ]

    if pattern is PatternType.GYEOKJA_BIT_SAL:
        # 격자빗살 · 격자교살 (p4m): orthogonal grid + 45° / 135° diagonals.
        return [
            ((1.0, 0.5), (1.0, 1.0)),
            ((0.5, 0.5), (1.0, 1.0)),
        ]

    if pattern is PatternType.YONG_JA_SAL:
        # 용자살 · 用 (pmm): simple, open orthogonal grid with minimal bars
        # for maximum daylight transmittance (traditionally used in Yeongchang).
        return [
            ((0.0, 0.0), (0.0, 0.5)),
            ((0.0, 0.0), (0.5, 0.0)),
        ]

    if pattern is PatternType.WAN_JA_SAL:
        # 완자살 (p4m): exact 8x8 integer-grid traditional Korean interlocking-
        # square lattice ("사각형의 네 귀를 다른 사각형의 변으로 물려놓은 형식").
        # Quadrant [0, 0.5]^2 mirrored/rotated across (0.5, 0.5):
        # - Central cross (x=4/8, y=4/8) inside central + opening
        # - Interlocking square at [2/8, 6/8]^2 with four 1x1 mitered corners
        # - Interrupted frame rails at 3/8, 5/8 creating four L-shaped channels
        # - Outer continuous rails at 1/8, 7/8 and seam rails at 0, 1.
        return [
            ((0.0, 0.0), (0.0, 0.5)),
            ((0.0, 0.0), (0.5, 0.0)),
            ((0.125, 0.0), (0.125, 0.5)),
            ((0.0, 0.125), (0.5, 0.125)),
            ((0.25, 0.25), (0.25, 0.5)),
            ((0.25, 0.25), (0.5, 0.25)),
            ((0.375, 0.0), (0.375, 0.375)),
            ((0.0, 0.375), (0.375, 0.375)),
            ((0.5, 0.0), (0.5, 0.5)),
            ((0.0, 0.5), (0.5, 0.5)),
        ]

    if pattern is PatternType.GWIGAP_SAL:
        # 귀갑살 (p6m): regular hexagonal tortoiseshell honeycomb centered at
        # (0, 0) with flat-to-flat spacing a = 1.0.
        h = 1.0 / (2.0 * math.sqrt(3.0))
        return [
            ((0.5, 0.0), (0.5, h)),
        ]

    if pattern is PatternType.SOSEUL_TRI_SAL:
        # 세모솟을빗살 (p6m): 30° / 150° diagonals + vertical bars passing
        # through every diagonal intersection (equilateral triangle lattice).
        return [
            ((0.0, 0.0), (0.0, 0.5)),
        ]

    if pattern is PatternType.SOSEUL_HEX_SAL:
        # 육모솟을빗살 (p6m): 30° / 150° diagonals + vertical bars passing
        # through midpoints between diagonal intersections (trihexagonal).
        r = math.sqrt(3.0) / 4.0
        return [
            ((r, 0.0), (r, 0.5)),
        ]

    if pattern is PatternType.SUTDAE_SAL:
        # 숫대살 · 줏대살 (cmm): 4x4 woven counting-rod (산가지) unit cell
        # alternating 3x1 horizontal and 1x3 vertical bars around 1x1 squares.
        segs: list[Segment2D] = []
        for iy, xs in ((0, (1, 2, 3)), (1, (1, 2, 3)), (2, (0, 1, 3)), (3, (0, 1, 3))):
            y = iy / 4.0
            for ix in xs:
                segs.append(((ix / 4.0, y), ((ix + 1) / 4.0, y)))
        for ix, ys in ((0, (0, 1, 3)), (1, (0, 1, 3)), (2, (1, 2, 3)), (3, (1, 2, 3))):
            x = ix / 4.0
            for iy in ys:
                segs.append(((x, iy / 4.0), (x, (iy + 1) / 4.0)))
        return segs

    raise ValueError(f"Unsupported pattern type: {pattern!r}")


def _generate_unit_cell_segments(pattern: PatternType) -> list[Segment2D]:
    """Generate one complete unit cell by applying point-group matrices."""
    fd = _fundamental_domain_unit_segments(pattern)

    # SUTDAE_SAL already defines its complete periodic [0, 1]^2 woven cell
    if pattern is PatternType.SUTDAE_SAL:
        return list(fd)

    group = pattern.wallpaper_group
    if group == "p6m":
        mats = get_point_group_matrices("p6m", cx=0.0, cy=0.0)
    elif pattern is PatternType.WAN_JA_SAL:
        # Fundamental quadrant [0, 0.5]^2 already has diagonal symmetry; pmm
        # reflection generates the complete p4m-symmetric 8x8 unit cell cleanly.
        mats = get_point_group_matrices("pmm", cx=0.5, cy=0.5)
    else:
        mats = get_point_group_matrices(group, cx=0.5, cy=0.5)

    cell_segs: list[Segment2D] = []
    for mat in mats:
        cell_segs.extend(apply_affine_to_segments(fd, mat))

    return cell_segs


# ---------------------------------------------------------------------------
# Stage 2: Duplicate Coincident Edge Removal
# ---------------------------------------------------------------------------


def _quantize_point(x: float, y: float, tol_m: float) -> tuple[int, int]:
    return (int(round(x / tol_m)), int(round(y / tol_m)))


def deduplicate_edges(
    lines: Sequence[LineString],
    tol_mm: float = 1e-4,
) -> list[LineString]:
    """Remove duplicate coincident and zero-length line segments.

    Quantizes both endpoints at ``tol_mm`` (millimeters, converted to meters
    internally as ``tol_mm * 1e-3``), canonicalizes endpoint ordering so
    ``(p0, p1)`` and ``(p1, p0)`` hash identically, and returns unique
    non-degenerate ``LineString`` centerlines.
    """
    if tol_mm <= 0.0:
        raise ValueError(f"tol_mm must be positive, got {tol_mm}")
    tol_m = tol_mm * 1e-3

    seen: set[tuple[tuple[int, int], tuple[int, int]]] = set()
    unique: list[LineString] = []

    for line in lines:
        if line.is_empty or line.length <= tol_m:
            continue
        coords = list(line.coords)
        for idx in range(len(coords) - 1):
            p0 = (float(coords[idx][0]), float(coords[idx][1]))
            p1 = (float(coords[idx + 1][0]), float(coords[idx + 1][1]))
            q0 = _quantize_point(p0[0], p0[1], tol_m)
            q1 = _quantize_point(p1[0], p1[1], tol_m)
            if q0 == q1:
                continue
            key = (q0, q1) if q0 < q1 else (q1, q0)
            if key not in seen:
                seen.add(key)
                unique.append(LineString([p0, p1]))

    return unique


# ---------------------------------------------------------------------------
# Stage 1 + 2 + 3: Centerline Tiling, Clipping & Connectivity Verification
# ---------------------------------------------------------------------------


def _extract_linestrings(geom) -> list[LineString]:
    """Flatten Shapely intersection output into individual ``LineString``s."""
    if geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom]
    if isinstance(geom, MultiLineString):
        return list(geom.geoms)
    if hasattr(geom, "geoms"):
        out: list[LineString] = []
        for g in geom.geoms:
            out.extend(_extract_linestrings(g))
        return out
    return []


def _lies_on_rect_boundary(
    line: LineString,
    ox: float,
    oy: float,
    inner_w: float,
    inner_h: float,
    tol: float = 1e-8,
) -> bool:
    """Return True if an entire LineString lies collinearly along the frame inner edge."""
    coords = list(line.coords)
    if len(coords) < 2:
        return True
    xs = [float(c[0]) for c in coords]
    ys = [float(c[1]) for c in coords]
    x_max = ox + inner_w
    y_max = oy + inner_h
    return (
        all(abs(x - ox) <= tol for x in xs)
        or all(abs(x - x_max) <= tol for x in xs)
        or all(abs(y - oy) <= tol for y in ys)
        or all(abs(y - y_max) <= tol for y in ys)
    )


def _generate_clipped_centerlines_raw(
    pattern: PatternType | str,
    inner_box: tuple[float, float],
    nx: int,
    ny: int,
    origin: tuple[float, float] = (0.0, 0.0),
) -> list[LineString]:
    """Generate tiled and clipped (pre-deduplication) lattice centerlines in meters."""
    pat = PatternType(pattern) if isinstance(pattern, str) else pattern
    inner_w, inner_h = float(inner_box[0]), float(inner_box[1])
    if inner_w <= 0.0 or inner_h <= 0.0:
        raise ValueError(f"inner_box dimensions must be positive, got {inner_box}")
    if nx < 1 or ny < 1:
        raise ValueError(f"nx and ny must be >= 1, got ({nx}, {ny})")

    ox, oy = float(origin[0]), float(origin[1])
    clip_rect = box(ox, oy, ox + inner_w, oy + inner_h)
    unit_segs = _generate_unit_cell_segments(pat)

    raw_lines: list[LineString] = []

    if pat is PatternType.GWIGAP_SAL:
        # Hexagonal lattice basis vectors scaled to fit ~nx columns across inner_w
        a = inner_w / float(nx)
        a1 = (a, 0.0)
        a2 = (0.5 * a, 0.5 * math.sqrt(3.0) * a)
        scale_mat = mat_scale(a, a)
        scaled_unit = apply_affine_to_segments(unit_segs, scale_mat)

        # Conservative index bounds covering the full rectangle with margin
        j_min = -2
        j_max = int(math.ceil(inner_h / a2[1])) + 2
        i_min = -int(math.ceil(j_max * 0.5)) - 2
        i_max = nx + 3

        for j in range(j_min, j_max + 1):
            for i in range(i_min, i_max + 1):
                tx = ox + i * a1[0] + j * a2[0]
                ty = oy + i * a1[1] + j * a2[1]
                # Quick bounding-box reject before affine transform
                if (
                    tx + a < ox - a
                    or tx - a > ox + inner_w + a
                    or ty + a < oy - a
                    or ty - a > oy + inner_h + a
                ):
                    continue
                t_mat = mat_translate(tx, ty)
                for p0, p1 in apply_affine_to_segments(scaled_unit, t_mat):
                    raw_lines.append(LineString([p0, p1]))
    elif pat in (PatternType.SOSEUL_TRI_SAL, PatternType.SOSEUL_HEX_SAL):
        # Vertical-aligned hexagonal basis: vertical bars at 90 deg, diagonals at
        # 30 deg & 150 deg, with column pitch dx = inner_w / nx.
        dx = inner_w / float(nx)
        a = 2.0 * dx / math.sqrt(3.0)
        a1 = (dx, 0.5 * a)
        a2 = (0.0, a)
        scale_mat = mat_scale(a, a)
        scaled_unit = apply_affine_to_segments(unit_segs, scale_mat)

        j_min = -int(math.ceil(nx * 0.5)) - 2
        j_max = int(math.ceil(inner_h / a)) + 2
        for i in range(-2, nx + 3):
            for j in range(j_min, j_max + 1):
                tx = ox + i * a1[0] + j * a2[0]
                ty = oy + i * a1[1] + j * a2[1]
                if (
                    tx + a < ox - a
                    or tx - a > ox + inner_w + a
                    or ty + a < oy - a
                    or ty - a > oy + inner_h + a
                ):
                    continue
                t_mat = mat_translate(tx, ty)
                for p0, p1 in apply_affine_to_segments(scaled_unit, t_mat):
                    raw_lines.append(LineString([p0, p1]))
    else:
        eff_nx = max(2, nx) if pat is PatternType.YONG_JA_SAL else nx
        eff_ny = max(2, ny) if pat is PatternType.YONG_JA_SAL else ny
        cell_w = inner_w / float(eff_nx)
        cell_h = inner_h / float(eff_ny)
        scale_mat = mat_scale(cell_w, cell_h)
        scaled_unit = apply_affine_to_segments(unit_segs, scale_mat)

        for j in range(eff_ny):
            for i in range(eff_nx):
                t_mat = mat_translate(ox + i * cell_w, oy + j * cell_h)
                for p0, p1 in apply_affine_to_segments(scaled_unit, t_mat):
                    raw_lines.append(LineString([p0, p1]))

    # Clip all segments strictly to the interior opening rectangle and exclude
    # segments collinear with the Ulgeomi frame boundary (prevents uneven notches).
    clipped: list[LineString] = []
    for line in raw_lines:
        inter = line.intersection(clip_rect)
        for seg in _extract_linestrings(inter):
            if not _lies_on_rect_boundary(seg, ox, oy, inner_w, inner_h):
                clipped.append(seg)
    return clipped


def generate_lattice_centerlines(
    pattern: PatternType | str,
    inner_box: tuple[float, float],
    nx: int,
    ny: int,
    origin: tuple[float, float] = (0.0, 0.0),
    tol_mm: float = 1e-4,
) -> list[LineString]:
    """Generate tiled, clipped, and deduplicated lattice centerlines in meters.

    Parameters
    ----------
    pattern:
        ``PatternType`` enum or its string value (e.g. ``"pmm"``, ``"p6m"``).
    inner_box:
        ``(inner_w, inner_h)`` interior window opening dimensions in meters.
    nx, ny:
        Positive integer cell divisions along x and y.
    origin:
        Bottom-left ``(x0, y0)`` origin of the interior opening in meters.
    tol_mm:
        Endpoint quantization tolerance in millimeters for edge deduplication.
    """
    clipped = _generate_clipped_centerlines_raw(
        pattern=pattern, inner_box=inner_box, nx=nx, ny=ny, origin=origin
    )
    return deduplicate_edges(clipped, tol_mm=tol_mm)


def verify_centerline_connectivity(
    centerlines: Sequence[LineString],
    inner_rect: Polygon,
    tol_m: float = 1e-5,
) -> tuple[bool, int]:
    """Verify that every centerline component connects to the outer frame.

    Returns ``(is_connected, floating_component_count)``.
    """
    if not centerlines:
        return True, 0

    # Node all T-junctions and X-crossings so intersecting centerlines share
    # explicit graph vertices before running BFS connectivity.
    noded_lines = _extract_linestrings(unary_union(list(centerlines)))
    if not noded_lines:
        return True, 0

    boundary = inner_rect.boundary
    adj: dict[tuple[int, int], set[tuple[int, int]]] = defaultdict(set)
    node_coords: dict[tuple[int, int], tuple[float, float]] = {}

    for line in noded_lines:
        coords = list(line.coords)
        for idx in range(len(coords) - 1):
            p0 = (float(coords[idx][0]), float(coords[idx][1]))
            p1 = (float(coords[idx + 1][0]), float(coords[idx + 1][1]))
            k0 = _quantize_point(p0[0], p0[1], tol_m)
            k1 = _quantize_point(p1[0], p1[1], tol_m)
            if k0 == k1:
                continue
            adj[k0].add(k1)
            adj[k1].add(k0)
            node_coords[k0] = p0
            node_coords[k1] = p1

    visited: set[tuple[int, int]] = set()
    floating = 0

    for node in adj:
        if node in visited:
            continue
        comp_touches_frame = False
        queue: deque[tuple[int, int]] = deque([node])
        visited.add(node)
        while queue:
            cur = queue.popleft()
            if not comp_touches_frame:
                pt_x, pt_y = node_coords[cur]
                if boundary.distance(Point(pt_x, pt_y)) <= tol_m * 10.0:
                    comp_touches_frame = True
            for nxt in adj[cur]:
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        if not comp_touches_frame:
            floating += 1

    return (floating == 0), floating


# ---------------------------------------------------------------------------
# Stage 4: Boolean Union & EN ISO 10077-1 Physical Metric Extraction
# ---------------------------------------------------------------------------


def build_lattice_geometry(
    pattern: PatternType | str,
    window_w: float = 1.0,
    window_h: float = 1.5,
    frame_w: float = 0.04,
    nx: int = 4,
    ny: int = 6,
    bar_w: float = 0.018,
    tol_mm: float = 1e-4,
) -> LatticeGeometryResult:
    """Execute the full 4-stage computational geometry pipeline for a window lattice.

    Parameters
    ----------
    pattern:
        ``PatternType`` enum or string value (``pmm``, ``pmm_aja``, ``p4m``,
        ``p4m_diag``, ``p4m_grid_diag``, ``cmm``, ``p4``, ``p6m``,
        ``cmm_sutdae``, ``p6m_soseul_tri``, ``p6m_soseul_hex``).
    window_w, window_h:
        Total outer window dimensions in meters (e.g. 1.0 m x 1.5 m).
    frame_w:
        Outer *Ulgeomi* stile/rail width in meters (e.g. 0.04 m = 40 mm).
    nx, ny:
        Integer unit-cell counts along x and y.
    bar_w:
        Interior wooden lattice bar width in meters (e.g. 0.018 m = 18 mm).
    tol_mm:
        Endpoint deduplication tolerance in millimeters (default 1e-4 mm).

    Returns
    -------
    LatticeGeometryResult
        Includes exact ``wood_polygon``, ``glazing_holes``, deduplicated
        ``centerlines``, ``A_f``, ``A_g``, wood–glazing boundary perimeter
        ``l_g``, and connectivity flags.
    """
    pat = PatternType(pattern) if isinstance(pattern, str) else pattern
    if window_w <= 0.0 or window_h <= 0.0:
        raise ValueError("window_w and window_h must be positive")
    if frame_w <= 0.0:
        raise ValueError("frame_w must be positive")
    if 2.0 * frame_w >= window_w or 2.0 * frame_w >= window_h:
        raise ValueError("frame_w too large for window dimensions")
    if bar_w <= 0.0:
        raise ValueError("bar_w must be positive")

    outer_rect = box(0.0, 0.0, window_w, window_h)
    inner_rect = box(frame_w, frame_w, window_w - frame_w, window_h - frame_w)
    frame_ring = outer_rect.difference(inner_rect)

    inner_w = window_w - 2.0 * frame_w
    inner_h = window_h - 2.0 * frame_w

    # Generate clipped centerlines and compute exact duplicate count
    raw_clipped = _generate_clipped_centerlines_raw(
        pattern=pat,
        inner_box=(inner_w, inner_h),
        nx=nx,
        ny=ny,
        origin=(frame_w, frame_w),
    )
    centerlines = deduplicate_edges(raw_clipped, tol_mm=tol_mm)
    dup_removed = max(0, len(raw_clipped) - len(centerlines))

    line_connected, floating_count = verify_centerline_connectivity(
        centerlines, inner_rect
    )

    # Stage 4: Buffer centerlines by bar_w / 2 and boolean-union with frame ring
    buffered_bars = [
        line.buffer(bar_w * 0.5, cap_style="square", join_style="mitre")
        for line in centerlines
    ]
    raw_wood = unary_union([frame_ring, *buffered_bars]).intersection(outer_rect)

    # Clean tiny numerical slivers if any
    if not raw_wood.is_valid:
        raw_wood = raw_wood.buffer(0.0)

    poly_connected = raw_wood.geom_type == "Polygon"
    is_connected = bool(line_connected and poly_connected)

    # Extract glazing aperture polygons = outer_rect \ raw_wood
    glazing_diff = outer_rect.difference(raw_wood)
    holes: list[Polygon] = []
    if not glazing_diff.is_empty:
        if glazing_diff.geom_type == "Polygon":
            holes = [glazing_diff]
        elif hasattr(glazing_diff, "geoms"):
            holes = [g for g in glazing_diff.geoms if g.geom_type == "Polygon" and g.area > 1e-10]

    a_tot = float(outer_rect.area)
    a_f = float(raw_wood.area)
    a_g = float(sum(h.area for h in holes))
    # Exact wood-glazing boundary perimeter l_g = sum of interior aperture perimeters
    l_g = float(sum(h.exterior.length for h in holes))

    return LatticeGeometryResult(
        pattern=pat,
        wallpaper_group=pat.wallpaper_group,
        window_w=window_w,
        window_h=window_h,
        frame_w=frame_w,
        nx=nx,
        ny=ny,
        bar_w=bar_w,
        outer_frame=outer_rect,
        inner_box=inner_rect,
        wood_polygon=raw_wood,
        glazing_holes=tuple(holes),
        centerlines=tuple(centerlines),
        A_tot=a_tot,
        A_f=a_f,
        A_g=a_g,
        l_g=l_g,
        wood_ratio=a_f / a_tot,
        is_connected=is_connected,
        floating_component_count=floating_count,
        duplicate_edges_removed=dup_removed,
    )
