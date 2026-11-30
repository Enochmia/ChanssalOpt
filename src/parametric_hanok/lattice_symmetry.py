"""Micro-scale Korean traditional window lattice (*Changsal*) symmetry engine.

Implements the 6 structurally constructible Korean wallpaper symmetry groups
using exact 2D homogeneous affine transformation matrices and Shapely boolean
geometry (all spatial quantities in **meters**; CAD exporters convert to mm):

- ``pmm``: Tti-sal (띠살) / A-ja-sal (아자살) — orthogonal anisotropic rhythm
- ``cmm``: Yong-ja-sal (용자살) — centered rectangular orthogonal reflection
- ``p4``:  Wan-ja-sal (완자살 · 卍) — 90 deg chiral rotational interlocking bars
- ``p4m``: Jeong-ja-sal (정자살) & 45 deg Bit-sal (빗살) — 4-fold dihedral grid
- ``p6m``: Gwigap-sal (귀갑살 · 소슬빗살) — 60 deg hexagonal 3-way intersections
- ``p2``:  Modified Rotational Lattice (변형 회전살) — 180 deg rotational bars

4-Stage Computational Geometry Pipeline
---------------------------------------
1. **Affine Group Generation:** Apply 3x3 homogeneous rotation, reflection, and
   translation matrices to each group's fundamental domain centerlines.
2. **Duplicate Coincident Edge Removal:** Quantize segment endpoints to
   ``tol_mm`` (default 1e-4 mm = 1e-7 m), canonicalize endpoint order
   (``p0 < p1``), and remove duplicates so laser/CNC cutters never burn a path
   twice.
3. **Rectangular Frame Clipping & Connectivity Verification:** Clip centerlines
   to the inner *Ulgeomi* aperture via Shapely ``.intersection()`` and verify
   graph connectivity (zero floating segments).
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
    """Supported Korean traditional *Changsal* patterns mapped to 6 wallpaper groups."""

    TTI_SAL = "pmm"            # 띠살 / 아자살 (pmm)
    YONG_JA_SAL = "cmm"        # 용자살 (cmm)
    WAN_JA_SAL = "p4"          # 완자살 · 卍 (p4)
    JEONG_JA_SAL = "p4m"       # 정자살 (p4m orthogonal)
    BIT_SAL = "p4m_diag"       # 45° 빗살 (p4m diagonal)
    GWIGAP_SAL = "p6m"         # 귀갑살 · 소슬빗살 (p6m)
    ROTATIONAL_P2 = "p2"       # 변형 회전살 (p2)

    @property
    def wallpaper_group(self) -> str:
        """Return canonical IUCr wallpaper group symbol."""
        if self is PatternType.BIT_SAL:
            return "p4m"
        return self.value


WALLPAPER_SIX_CORE: tuple[PatternType, ...] = (
    PatternType.TTI_SAL,
    PatternType.YONG_JA_SAL,
    PatternType.WAN_JA_SAL,
    PatternType.JEONG_JA_SAL,
    PatternType.GWIGAP_SAL,
    PatternType.ROTATIONAL_P2,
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

    For rectangular/square groups (``pmm``, ``cmm``, ``p4``, ``p4m``, ``p2``),
    the unit cell is ``[0, 1] x [0, 1]`` centered at ``(0.5, 0.5)``.
    For hexagonal ``p6m``, the unit cell is centered at ``(0.0, 0.0)`` with
    lattice spacing ``a = 1.0`` (dual hexagon vertex radius ``1 / sqrt(3)``).
    """
    if pattern is PatternType.TTI_SAL:
        # pmm fundamental domain [0, 0.5]^2: continuous vertical stile + banded
        # horizontal rails creating classic Korean Tti-sal anisotropic rhythm.
        return [
            ((0.0, 0.0), (0.0, 0.5)),
            ((0.0, 0.0), (0.5, 0.0)),
            ((0.0, 0.20), (0.5, 0.20)),
        ]

    if pattern is PatternType.YONG_JA_SAL:
        # cmm fundamental domain: orthogonal perimeter + centered interlocking
        # Yong-ja sub-bars meeting cell center (0.5, 0.5) and edge midpoints.
        return [
            ((0.0, 0.0), (0.0, 0.5)),
            ((0.0, 0.0), (0.5, 0.0)),
            ((0.0, 0.25), (0.25, 0.25)),
            ((0.25, 0.25), (0.25, 0.5)),
            ((0.25, 0.25), (0.5, 0.25)),
            ((0.5, 0.25), (0.5, 0.5)),
        ]

    if pattern is PatternType.WAN_JA_SAL:
        # p4 chiral fundamental domain (strictly NO mirror symmetry):
        # Single interlocking swastika (卍) arm from center (0.5, 0.5) to the
        # right 2-fold midpoint (1.0, 0.5). Replicated by R0, R90, R180, R270,
        # all four arms connect seamlessly across adjacent tile midpoints.
        return [
            ((0.50, 0.50), (0.50, 0.75)),
            ((0.50, 0.75), (0.85, 0.75)),
            ((0.85, 0.75), (0.85, 0.50)),
            ((0.85, 0.50), (1.00, 0.50)),
        ]

    if pattern is PatternType.JEONG_JA_SAL:
        # p4m orthogonal square grid fundamental domain edge.
        return [
            ((1.0, 0.5), (1.0, 1.0)),
        ]

    if pattern is PatternType.BIT_SAL:
        # p4m 45-degree diagonal Bit-sal fundamental domain: cell boundary +
        # diagonal strut from center (0.5, 0.5) to corner (1.0, 1.0).
        return [
            ((1.0, 0.5), (1.0, 1.0)),
            ((0.5, 0.5), (1.0, 1.0)),
        ]

    if pattern is PatternType.GWIGAP_SAL:
        # p6m honeycomb (Gwigap-sal) fundamental domain: half-edge of regular
        # hexagon centered at (0, 0) with flat-to-flat spacing a = 1.0.
        h = 1.0 / (2.0 * math.sqrt(3.0))
        return [
            ((0.5, 0.0), (0.5, h)),
        ]

    if pattern is PatternType.ROTATIONAL_P2:
        # p2 strictly 180-deg rotational lattice (no mirror, no 4-fold):
        # Stepped S-bar connecting bottom/left frame edges through center.
        # Bottom rail is split at x=0.35 and x=0.65 so T-junctions share
        # exact vertices with the rotated twin cell above.
        return [
            ((0.00, 0.00), (0.00, 0.50)),
            ((0.00, 0.00), (0.35, 0.00)),
            ((0.35, 0.00), (0.65, 0.00)),
            ((0.65, 0.00), (1.00, 0.00)),
            ((0.35, 0.00), (0.35, 0.65)),
            ((0.35, 0.65), (0.50, 0.65)),
            ((0.50, 0.65), (0.50, 0.50)),
        ]

    raise ValueError(f"Unsupported pattern type: {pattern!r}")


def _generate_unit_cell_segments(pattern: PatternType) -> list[Segment2D]:
    """Generate one complete unit cell by applying point-group matrices."""
    fd = _fundamental_domain_unit_segments(pattern)
    group = pattern.wallpaper_group

    if group == "p6m":
        mats = get_point_group_matrices("p6m", cx=0.0, cy=0.0)
    else:
        mats = get_point_group_matrices(group, cx=0.5, cy=0.5)

    cell_segs: list[Segment2D] = []
    for mat in mats:
        cell_segs.extend(apply_affine_to_segments(fd, mat))

    # cmm also carries a centered lattice translation (0.5, 0.5)
    if group == "cmm":
        centered_motif: list[Segment2D] = [
            ((0.5, 0.0), (0.5, 0.25)),
            ((0.0, 0.5), (0.25, 0.5)),
        ]
        for mat in mats:
            cell_segs.extend(apply_affine_to_segments(centered_motif, mat))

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

    if pat.wallpaper_group == "p6m":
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
    else:
        cell_w = inner_w / float(nx)
        cell_h = inner_h / float(ny)
        scale_mat = mat_scale(cell_w, cell_h)
        scaled_unit = apply_affine_to_segments(unit_segs, scale_mat)

        for j in range(ny):
            for i in range(nx):
                t_mat = mat_translate(ox + i * cell_w, oy + j * cell_h)
                for p0, p1 in apply_affine_to_segments(scaled_unit, t_mat):
                    raw_lines.append(LineString([p0, p1]))

    # Clip all segments strictly to the interior opening rectangle
    clipped: list[LineString] = []
    for line in raw_lines:
        inter = line.intersection(clip_rect)
        clipped.extend(_extract_linestrings(inter))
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

    boundary = inner_rect.boundary
    adj: dict[tuple[int, int], set[tuple[int, int]]] = defaultdict(set)
    node_coords: dict[tuple[int, int], tuple[float, float]] = {}

    for line in centerlines:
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
        ``PatternType`` enum or string value (``pmm``, ``cmm``, ``p4``, ``p4m``,
        ``p4m_diag``, ``p6m``, ``p2``).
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
