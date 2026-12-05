"""Modular 3D-printable traditional Korean joinery STL engine (Phase 2).

Enables desktop FDM 3D printing of Hanok window lattices (*Changsal*) on
arbitrary printer bed sizes (including small 180 x 180 mm beds) with
adhesive-free assembly via traditional Korean joinery:

- **Jumeokjang (주먹장, Dovetail):** Trapezoidal wedge tenon/mortise along
  every internal module seam locks X/Y tension without glue.
- **Banteok (반턱맞춤, Half-Lap Z-Lock):** Optional 2-layer Z-interlocking
  shoulder prevents vertical slip in addition to X/Y dovetail locking.

All spatial dimensions inside this module are in **millimeters (mm)**.
Consumes ``LatticeGeometryResult`` from ``lattice_symmetry.py`` strictly as
read-only input (zero impact on core MVP modules).

Permissive License Stack (MIT-compatible)
-----------------------------------------
- ``trimesh`` (MIT): 3D mesh extrusion & binary STL export
- ``mapbox-earcut`` (ISC): 2D polygon-with-holes triangulation (``engine="earcut"``)
- ``manifold3d`` (Apache-2.0): Watertight 3D boolean union (``engine="manifold"``)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import io
import json
import math
from pathlib import Path
from typing import Optional
import zipfile

import numpy as np
from shapely import affinity
from shapely.geometry import Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
import trimesh

from parametric_hanok.lattice_symmetry import LatticeGeometryResult

M_TO_MM: float = 1000.0
_ROOT_OVERLAP_MM: float = 0.1
_Z_UNION_OVERLAP_MM: float = 0.02


class JoineryMode(str, Enum):
    """Traditional Korean modular joinery lock mode for 3D printing."""

    SLIDING_DOVETAIL = "sliding_dovetail"  # Full-height zero-overhang Jumeokjang
    HALFLAP_DOVETAIL = "halflap_dovetail"  # 2-layer Banteok + Jumeokjang Z-lock


@dataclass(frozen=True)
class PrinterSpec:
    """Target FDM 3D printer build-volume and nozzle parameters (mm)."""

    bed_x_mm: float = 180.0
    bed_y_mm: float = 180.0
    bed_z_mm: float = 180.0
    bed_margin_mm: float = 5.0
    nozzle_mm: float = 0.4

    def __post_init__(self) -> None:
        if self.bed_x_mm <= 0.0 or self.bed_y_mm <= 0.0 or self.bed_z_mm <= 0.0:
            raise ValueError("Printer bed dimensions must be positive")
        if self.bed_margin_mm < 0.0:
            raise ValueError("bed_margin_mm must be non-negative")
        if self.nozzle_mm <= 0.0:
            raise ValueError("nozzle_mm must be positive")


@dataclass(frozen=True)
class JoinerySpec:
    """Traditional Korean joinery and FDM clearance parameters (mm)."""

    mode: JoineryMode = JoineryMode.SLIDING_DOVETAIL
    depth_mm: float = 16.0
    rib_width_mm: float = 10.0
    clearance_mm: float = 0.22
    dovetail_depth_mm: float = 6.0
    dovetail_neck_mm: float = 5.0
    dovetail_head_mm: float = 8.5
    joint_spacing_mm: float = 55.0
    scale_factor: float = 1.0

    def __post_init__(self) -> None:
        if self.depth_mm < 6.0:
            raise ValueError(f"depth_mm must be >= 6.0 mm, got {self.depth_mm}")
        if self.rib_width_mm < 6.0:
            raise ValueError(f"rib_width_mm must be >= 6.0 mm, got {self.rib_width_mm}")
        if not (0.05 <= self.clearance_mm <= 0.60):
            raise ValueError(
                f"clearance_mm must be within [0.05, 0.60] mm, got {self.clearance_mm}"
            )
        if not (3.0 <= self.dovetail_depth_mm <= 15.0):
            raise ValueError(
                f"dovetail_depth_mm must be within [3.0, 15.0] mm, got {self.dovetail_depth_mm}"
            )
        if self.dovetail_neck_mm < 3.0:
            raise ValueError(
                f"dovetail_neck_mm must be >= 3.0 mm, got {self.dovetail_neck_mm}"
            )
        if self.dovetail_head_mm <= self.dovetail_neck_mm + 0.5:
            raise ValueError(
                f"dovetail_head_mm ({self.dovetail_head_mm}) must exceed "
                f"dovetail_neck_mm ({self.dovetail_neck_mm}) by > 0.5 mm for wedge lock"
            )
        if self.joint_spacing_mm <= self.dovetail_head_mm + 2.0:
            raise ValueError("joint_spacing_mm must exceed dovetail_head_mm + 2.0 mm")
        if self.scale_factor <= 0.0:
            raise ValueError(f"scale_factor must be positive, got {self.scale_factor}")


@dataclass(frozen=True)
class ModuleTileSpec:
    """Grid coordinate, millimeter bounding box, and seam parity for one module tile."""

    row: int
    col: int
    tile_id: str
    x_min_mm: float
    x_max_mm: float
    y_min_mm: float
    y_max_mm: float
    seams: dict[str, str]  # {"east", "west", "north", "south"} -> "none"|"male"|"female"

    @property
    def width_mm(self) -> float:
        return self.x_max_mm - self.x_min_mm

    @property
    def height_mm(self) -> float:
        return self.y_max_mm - self.y_min_mm


@dataclass(frozen=True)
class JoineryModuleMesh:
    """Extruded, bed-aligned watertight 3D mesh and binary STL payload for one tile."""

    spec: ModuleTileSpec
    mesh: trimesh.Trimesh
    stl_bytes: bytes
    bbox_mm: tuple[float, float, float]
    is_watertight: bool
    volume_mm3: float
    fits_bed: bool


@dataclass(frozen=True)
class ModularPrintPackage:
    """Complete modular 3D-printable STL package with JSON assembly manifest."""

    tiles: tuple[JoineryModuleMesh, ...]
    rows: int
    cols: int
    printer: PrinterSpec
    joinery: JoinerySpec
    manifest: dict
    zip_bytes: bytes


# ---------------------------------------------------------------------------
# Stage 1: Bed-Aware Modular Tiling
# ---------------------------------------------------------------------------


def compute_tile_grid(
    window_w_m: float,
    window_h_m: float,
    printer: PrinterSpec,
    joinery: JoinerySpec,
) -> tuple[list[ModuleTileSpec], int, int]:
    """Compute bed-aware ``(rows, cols)`` modular tile grid with deterministic seam parity.

    Reserves bed margins plus outward dovetail (and half-lap lip if enabled)
    protrusions so every extruded tile fits strictly inside
    ``[0, bed_x_mm] x [0, bed_y_mm] x [0, bed_z_mm]``.
    """
    if window_w_m <= 0.0 or window_h_m <= 0.0:
        raise ValueError("window dimensions must be positive")
    if joinery.depth_mm > printer.bed_z_mm - printer.bed_margin_mm:
        raise ValueError(
            f"joinery depth ({joinery.depth_mm} mm) exceeds usable bed Z "
            f"({printer.bed_z_mm - printer.bed_margin_mm} mm)"
        )

    w_mm = window_w_m * M_TO_MM * joinery.scale_factor
    h_mm = window_h_m * M_TO_MM * joinery.scale_factor

    # Reserve protrusion allowance:
    # - SLIDING_DOVETAIL: male tenon protrudes +d on east/north -> +d max
    # - HALFLAP_DOVETAIL: male tenon (+d) + opposite female lip (+0.5*d) -> +1.5*d max
    protrusion = (
        joinery.dovetail_depth_mm
        if joinery.mode is JoineryMode.SLIDING_DOVETAIL
        else 1.5 * joinery.dovetail_depth_mm
    )
    max_body_x = printer.bed_x_mm - 2.0 * printer.bed_margin_mm - protrusion
    max_body_y = printer.bed_y_mm - 2.0 * printer.bed_margin_mm - protrusion

    min_body = max(2.0 * joinery.rib_width_mm, 2.0 * (joinery.dovetail_depth_mm + 4.0))
    if max_body_x <= min_body or max_body_y <= min_body:
        raise ValueError(
            f"Printer bed ({printer.bed_x_mm}x{printer.bed_y_mm} mm) too small for "
            f"joinery ribs and dovetail protrusions (usable body {max_body_x:.1f}x{max_body_y:.1f} mm)"
        )

    cols = max(1, int(math.ceil(w_mm / max_body_x)))
    rows = max(1, int(math.ceil(h_mm / max_body_y)))

    dx = w_mm / float(cols)
    dy = h_mm / float(rows)

    female_rib = max(
        0.5 * joinery.rib_width_mm,
        joinery.dovetail_depth_mm + joinery.clearance_mm + 3.0 * printer.nozzle_mm,
    )
    min_tile_span = (
        2.0 * female_rib
        + joinery.dovetail_head_mm
        + 2.0 * joinery.clearance_mm
        + 2.0
    )
    if (cols > 1 and dx <= min_tile_span) or (rows > 1 and dy <= min_tile_span):
        raise ValueError(
            f"Scaled tile span ({dx:.1f}x{dy:.1f} mm) is too small to accommodate "
            f"opposing joinery ribs/mortises (minimum {min_tile_span:.1f} mm). "
            f"Increase scale_factor or reduce dovetail_depth_mm."
        )

    tiles: list[ModuleTileSpec] = []
    for r in range(rows):
        for c in range(cols):
            seams = {
                "east": "male" if c < cols - 1 else "none",
                "west": "female" if c > 0 else "none",
                "north": "male" if r < rows - 1 else "none",
                "south": "female" if r > 0 else "none",
            }
            tiles.append(
                ModuleTileSpec(
                    row=r,
                    col=c,
                    tile_id=f"R{r}_C{c}",
                    x_min_mm=c * dx,
                    x_max_mm=(c + 1) * dx,
                    y_min_mm=r * dy,
                    y_max_mm=(r + 1) * dy,
                    seams=seams,
                )
            )
    return tiles, rows, cols


# ---------------------------------------------------------------------------
# Stage 2 & 3: Connecting Sub-Frame Ribs + Traditional Dovetail / Half-Lap 2D
# ---------------------------------------------------------------------------


def compute_seam_joint_positions(
    seam_start_mm: float,
    seam_end_mm: float,
    joinery: JoinerySpec,
) -> list[float]:
    """Compute uniform joint center coordinates along an internal seam."""
    length = seam_end_mm - seam_start_mm
    margin = max(joinery.rib_width_mm, joinery.dovetail_head_mm)
    usable = length - 2.0 * margin
    if usable <= 0.0:
        return [0.5 * (seam_start_mm + seam_end_mm)]

    count = max(1, int(math.floor(usable / joinery.joint_spacing_mm)))
    if count == 1:
        return [0.5 * (seam_start_mm + seam_end_mm)]

    step = usable / float(count)
    return [seam_start_mm + margin + (i + 0.5) * step for i in range(count)]


def build_dovetail_tenon_polygon(
    seam: str,
    seam_coord_mm: float,
    center_u_mm: float,
    joinery: JoinerySpec,
) -> Polygon:
    """Build a Male *Jumeokjang* dovetail tenon 2D polygon in global mm coordinates."""
    n2 = 0.5 * joinery.dovetail_neck_mm
    h2 = 0.5 * joinery.dovetail_head_mm
    d = joinery.dovetail_depth_mm
    ov = _ROOT_OVERLAP_MM

    if seam == "east":
        x = seam_coord_mm
        return Polygon(
            [
                (x - ov, center_u_mm - n2),
                (x, center_u_mm - n2),
                (x + d, center_u_mm - h2),
                (x + d, center_u_mm + h2),
                (x, center_u_mm + n2),
                (x - ov, center_u_mm + n2),
            ]
        )
    if seam == "north":
        y = seam_coord_mm
        return Polygon(
            [
                (center_u_mm - n2, y - ov),
                (center_u_mm - n2, y),
                (center_u_mm - h2, y + d),
                (center_u_mm + h2, y + d),
                (center_u_mm + n2, y),
                (center_u_mm + n2, y - ov),
            ]
        )
    raise ValueError(f"Male tenon only expected on east/north seams, got {seam!r}")


def build_dovetail_mortise_polygon(
    seam: str,
    seam_coord_mm: float,
    center_u_mm: float,
    joinery: JoinerySpec,
) -> Polygon:
    """Build a clearance-expanded Female *Jumeokjang* mortise cutout in global mm."""
    c = joinery.clearance_mm
    n2 = 0.5 * joinery.dovetail_neck_mm + c
    h2 = 0.5 * joinery.dovetail_head_mm + c
    d = joinery.dovetail_depth_mm + c
    ov = _ROOT_OVERLAP_MM

    if seam == "west":
        x = seam_coord_mm
        return Polygon(
            [
                (x - ov, center_u_mm - n2),
                (x, center_u_mm - n2),
                (x + d, center_u_mm - h2),
                (x + d, center_u_mm + h2),
                (x, center_u_mm + n2),
                (x - ov, center_u_mm + n2),
            ]
        )
    if seam == "south":
        y = seam_coord_mm
        return Polygon(
            [
                (center_u_mm - n2, y - ov),
                (center_u_mm - n2, y),
                (center_u_mm - h2, y + d),
                (center_u_mm + h2, y + d),
                (center_u_mm + n2, y),
                (center_u_mm + n2, y - ov),
            ]
        )
    raise ValueError(f"Female mortise only expected on west/south seams, got {seam!r}")


def _clean_polygon(geom) -> Polygon:
    """Repair minor topology artifacts after boolean operations."""
    if not geom.is_valid:
        geom = geom.buffer(0.0)
    return geom


def build_tile_2d_layers(
    wood_poly_mm: Polygon,
    tile: ModuleTileSpec,
    joinery: JoinerySpec,
    nozzle_mm: float = 0.4,
) -> tuple[Polygon, Optional[Polygon]]:
    """Build 2D Shapely layer polygon(s) for one module tile in global mm coordinates.

    Returns ``(bottom_poly, top_poly)``. For ``SLIDING_DOVETAIL``, ``top_poly``
    is ``None`` (single full-height extrusion). For ``HALFLAP_DOVETAIL``,
    ``bottom_poly`` is extruded over ``[0, D/2]`` and ``top_poly`` over
    ``[D/2, D]`` to form a traditional *Banteok* Z-locking shoulder.
    """
    x0, x1 = tile.x_min_mm, tile.x_max_mm
    y0, y1 = tile.y_min_mm, tile.y_max_mm
    tile_box = box(x0, y0, x1, y1)

    clipped = wood_poly_mm.intersection(tile_box)

    # Stage 2: Universal connecting sub-frame ribs along all interior seams.
    # Female seams require enough rib depth to hold the mortise + 3 nozzle walls.
    # In HALFLAP_DOVETAIL, male seams also require >= step + 3 nozzle walls so the
    # top-layer recess never severs the connecting rib.
    step = 0.5 * joinery.dovetail_depth_mm
    min_wall = 3.0 * nozzle_mm
    male_rib = (
        max(0.5 * joinery.rib_width_mm, step + min_wall)
        if joinery.mode is JoineryMode.HALFLAP_DOVETAIL
        else 0.5 * joinery.rib_width_mm
    )
    female_rib = max(
        0.5 * joinery.rib_width_mm,
        joinery.dovetail_depth_mm + joinery.clearance_mm + min_wall,
    )
    rib_parts = [clipped]
    if tile.seams["east"] != "none":
        w_r = male_rib if tile.seams["east"] == "male" else female_rib
        rib_parts.append(box(x1 - w_r, y0, x1, y1))
    if tile.seams["west"] != "none":
        w_r = male_rib if tile.seams["west"] == "male" else female_rib
        rib_parts.append(box(x0, y0, x0 + w_r, y1))
    if tile.seams["north"] != "none":
        w_r = male_rib if tile.seams["north"] == "male" else female_rib
        rib_parts.append(box(x0, y1 - w_r, x1, y1))
    if tile.seams["south"] != "none":
        w_r = male_rib if tile.seams["south"] == "male" else female_rib
        rib_parts.append(box(x0, y0, x1, y0 + w_r))

    base_poly = _clean_polygon(unary_union(rib_parts))

    # Single-tile fast path: no internal seams -> single full-height extrusion
    if all(role == "none" for role in tile.seams.values()):
        return base_poly, None

    # Stage 3: Apply Jumeokjang dovetail tenons (male) and mortises (female)
    tenons: list[Polygon] = []
    mortises: list[Polygon] = []

    if tile.seams["east"] == "male":
        for u in compute_seam_joint_positions(y0, y1, joinery):
            tenons.append(build_dovetail_tenon_polygon("east", x1, u, joinery))
    if tile.seams["west"] == "female":
        for u in compute_seam_joint_positions(y0, y1, joinery):
            mortises.append(build_dovetail_mortise_polygon("west", x0, u, joinery))
    if tile.seams["north"] == "male":
        for u in compute_seam_joint_positions(x0, x1, joinery):
            tenons.append(build_dovetail_tenon_polygon("north", y1, u, joinery))
    if tile.seams["south"] == "female":
        for u in compute_seam_joint_positions(x0, x1, joinery):
            mortises.append(build_dovetail_mortise_polygon("south", y0, u, joinery))

    bot_poly = base_poly
    if tenons:
        bot_poly = _clean_polygon(unary_union([bot_poly, *tenons]))
    if mortises:
        bot_poly = _clean_polygon(bot_poly.difference(unary_union(mortises)))

    if joinery.mode is JoineryMode.SLIDING_DOVETAIL:
        return bot_poly, None

    # HALFLAP_DOVETAIL: Top layer [D/2, D] forms interlocking Banteok Z-lock shoulder.
    # Apply corner setback (corner_pad = step + clearance_mm) so lips/recesses on
    # perpendicular seams never collide at 4-tile interior intersections.
    lip = max(0.5, step - joinery.clearance_mm)
    corner_pad = step + joinery.clearance_mm
    top_poly = base_poly

    recesses: list[Polygon] = []
    lips: list[Polygon] = []
    if tile.seams["east"] == "male" and (y1 - y0) > 2.0 * corner_pad:
        recesses.append(
            box(x1 - step, y0 + corner_pad, x1 + _ROOT_OVERLAP_MM, y1 - corner_pad)
        )
    if tile.seams["north"] == "male" and (x1 - x0) > 2.0 * corner_pad:
        recesses.append(
            box(x0 + corner_pad, y1 - step, x1 - corner_pad, y1 + _ROOT_OVERLAP_MM)
        )
    if tile.seams["west"] == "female" and (y1 - y0) > 2.0 * (corner_pad + joinery.clearance_mm):
        lips.append(
            box(
                x0 - lip,
                y0 + corner_pad + joinery.clearance_mm,
                x0 + _ROOT_OVERLAP_MM,
                y1 - corner_pad - joinery.clearance_mm,
            )
        )
    if tile.seams["south"] == "female" and (x1 - x0) > 2.0 * (corner_pad + joinery.clearance_mm):
        lips.append(
            box(
                x0 + corner_pad + joinery.clearance_mm,
                y0 - lip,
                x1 - corner_pad - joinery.clearance_mm,
                y0 + _ROOT_OVERLAP_MM,
            )
        )

    if lips:
        top_poly = _clean_polygon(unary_union([top_poly, *lips]))
    if recesses:
        top_poly = _clean_polygon(top_poly.difference(unary_union(recesses)))

    return bot_poly, top_poly


# ---------------------------------------------------------------------------
# Stage 4: Watertight 3D Extrusion, Bed Alignment & ZIP Packaging
# ---------------------------------------------------------------------------


def _ensure_watertight(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """Validate vertices/faces and repair winding normals on a Trimesh."""
    mesh.process(validate=True)
    if not mesh.is_volume:
        trimesh.repair.fix_normals(mesh)
    return mesh


def _extrude_single_polygon(poly: Polygon, height_mm: float) -> trimesh.Trimesh:
    """Extrude a single Shapely Polygon into a watertight positive-volume Trimesh."""
    p = orient(poly, sign=1.0)
    simplified = p.simplify(1e-6, preserve_topology=True)
    if simplified.is_valid and not simplified.is_empty and simplified.geom_type == "Polygon":
        p = orient(simplified, sign=1.0)

    # Primary: native manifold3d CrossSection extrusion (guaranteed 2-manifold)
    try:
        import manifold3d

        contours = [np.asarray(p.exterior.coords[:-1], dtype=np.float64)]
        for interior in p.interiors:
            ring = np.asarray(interior.coords[:-1], dtype=np.float64)
            if len(ring) >= 3:
                contours.append(ring)

        cs = manifold3d.CrossSection(contours)
        if hasattr(cs, "extrude"):
            solid = cs.extrude(float(height_mm))
        else:
            solid = manifold3d.Manifold.extrude(cs, float(height_mm))
        m_mesh = solid.to_mesh()
        verts = np.asarray(m_mesh.vert_properties[:, :3], dtype=np.float64)
        faces = np.asarray(m_mesh.tri_verts, dtype=np.int64)
        if len(verts) > 0 and len(faces) > 0:
            mesh = _ensure_watertight(
                trimesh.Trimesh(vertices=verts, faces=faces, process=True, validate=True)
            )
            if mesh.is_watertight and mesh.is_volume:
                return mesh
    except Exception:
        pass

    # Fallback: trimesh polygon extrusion with manifold then earcut
    last_mesh: Optional[trimesh.Trimesh] = None
    for engine in ("manifold", "earcut"):
        try:
            mesh = _ensure_watertight(
                trimesh.creation.extrude_polygon(p, height=height_mm, engine=engine)
            )
            last_mesh = mesh
            if mesh.is_watertight and mesh.is_volume:
                return mesh
        except Exception:
            continue

    if last_mesh is not None:
        return last_mesh
    return _ensure_watertight(
        trimesh.creation.extrude_polygon(p, height=height_mm, engine="earcut")
    )


def _collect_polygons(geom) -> list[Polygon]:
    """Recursively collect non-degenerate Shapely Polygons from arbitrary geometries."""
    if geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom] if geom.area > 1e-4 else []
    if hasattr(geom, "geoms"):
        out: list[Polygon] = []
        for g in geom.geoms:
            out.extend(_collect_polygons(g))
        return out
    return []


def _extrude_shapely_geometry(geom, height_mm: float) -> trimesh.Trimesh:
    """Extrude a Shapely Polygon or MultiPolygon into a watertight Trimesh."""
    polys = _collect_polygons(geom)

    if not polys:
        raise ValueError("Cannot extrude empty 2D geometry")

    meshes = [_extrude_single_polygon(p, height_mm=height_mm) for p in polys]
    if len(meshes) == 1:
        return meshes[0]
    return _ensure_watertight(trimesh.boolean.union(meshes, engine="manifold"))


def extrude_tile_mesh(
    tile: ModuleTileSpec,
    bot_poly: Polygon,
    top_poly: Optional[Polygon],
    printer: PrinterSpec,
    joinery: JoinerySpec,
) -> JoineryModuleMesh:
    """Extrude 2D tile layer(s) into a bed-aligned watertight binary STL mesh."""
    if top_poly is None:
        mesh = _extrude_shapely_geometry(bot_poly, height_mm=joinery.depth_mm)
    else:
        half_d = 0.5 * joinery.depth_mm
        # Reserve symmetric vertical Z-clearance across EVERY mating half-lap seam
        # (including middle tiles with both female west/south and male east/north):
        # - bottom slab [0, D/2 - c_z/2] carries male tenons & female mortises
        # - middle slab [D/2 - c_z/2, D/2 + c_z/2] keeps only shared body/ribs (bot ∩ top)
        # - top slab [D/2 + c_z/2, D] carries female upper lips & male recesses
        z_clear = min(0.20, joinery.clearance_mm)
        z_lo = half_d - 0.5 * z_clear
        z_hi = half_d + 0.5 * z_clear

        mid_poly = _clean_polygon(bot_poly.intersection(top_poly))
        bot_mesh = _extrude_shapely_geometry(bot_poly, height_mm=z_lo)
        mid_mesh = _extrude_shapely_geometry(
            mid_poly, height_mm=(z_hi - z_lo) + 2.0 * _Z_UNION_OVERLAP_MM
        )
        mid_mesh.apply_translation([0.0, 0.0, z_lo - _Z_UNION_OVERLAP_MM])
        top_mesh = _extrude_shapely_geometry(top_poly, height_mm=joinery.depth_mm - z_hi)
        top_mesh.apply_translation([0.0, 0.0, z_hi])
        mesh = _ensure_watertight(
            trimesh.boolean.union([bot_mesh, mid_mesh, top_mesh], engine="manifold")
        )

    # Translate tile onto print-bed origin (min_x=0, min_y=0, min_z=0)
    bounds = mesh.bounds
    mesh.apply_translation([-bounds[0][0], -bounds[0][1], -bounds[0][2]])

    extents = tuple(float(v) for v in mesh.extents)
    fits_bed = (
        extents[0] <= printer.bed_x_mm + 1e-3
        and extents[1] <= printer.bed_y_mm + 1e-3
        and extents[2] <= printer.bed_z_mm + 1e-3
    )

    stl_data = mesh.export(file_type="stl")
    stl_bytes = stl_data.encode("utf-8") if isinstance(stl_data, str) else bytes(stl_data)

    return JoineryModuleMesh(
        spec=tile,
        mesh=mesh,
        stl_bytes=stl_bytes,
        bbox_mm=(extents[0], extents[1], extents[2]),
        is_watertight=bool(mesh.is_watertight),
        volume_mm3=float(abs(mesh.volume)),
        fits_bed=bool(fits_bed),
    )


def build_modular_print_package(
    geom: LatticeGeometryResult,
    printer: Optional[PrinterSpec] = None,
    joinery: Optional[JoinerySpec] = None,
) -> ModularPrintPackage:
    """Convert a verified ``LatticeGeometryResult`` into a modular STL `.zip` package."""
    pr = printer or PrinterSpec()
    jn = joinery or JoinerySpec()

    tiles_spec, rows, cols = compute_tile_grid(
        window_w_m=geom.window_w,
        window_h_m=geom.window_h,
        printer=pr,
        joinery=jn,
    )

    scale = M_TO_MM * jn.scale_factor
    wood_poly_mm = affinity.scale(
        geom.wood_polygon, xfact=scale, yfact=scale, origin=(0.0, 0.0)
    )

    tile_meshes: list[JoineryModuleMesh] = []
    for t_spec in tiles_spec:
        bot_p, top_p = build_tile_2d_layers(
            wood_poly_mm, t_spec, jn, nozzle_mm=pr.nozzle_mm
        )
        tile_meshes.append(extrude_tile_mesh(t_spec, bot_p, top_p, pr, jn))

    manifest = {
        "project": "ChanssalOpt (Parametric-Hanok)",
        "pattern": geom.pattern.value,
        "wallpaper_group": geom.wallpaper_group,
        "grid": {"rows": rows, "cols": cols, "total_tiles": len(tile_meshes)},
        "printer_mm": {
            "bed_x": pr.bed_x_mm,
            "bed_y": pr.bed_y_mm,
            "bed_z": pr.bed_z_mm,
            "margin": pr.bed_margin_mm,
            "nozzle": pr.nozzle_mm,
        },
        "joinery_mm": {
            "mode": jn.mode.value,
            "depth": jn.depth_mm,
            "rib_width": jn.rib_width_mm,
            "clearance": jn.clearance_mm,
            "dovetail_depth": jn.dovetail_depth_mm,
            "dovetail_neck": jn.dovetail_neck_mm,
            "dovetail_head": jn.dovetail_head_mm,
            "scale_factor": jn.scale_factor,
        },
        "recommended_slicer_settings": {
            "material": "PLA or PETG",
            "layer_height_mm": 0.2,
            "wall_loops": 3,
            "infill_pct": 20,
            "supports": "None required for sliding_dovetail; build-plate supports under overhanging upper lips for halflap_dovetail",
        },
        "tiles": [
            {
                "tile_id": tm.spec.tile_id,
                "filename": f"tile_{tm.spec.tile_id}.stl",
                "row": tm.spec.row,
                "col": tm.spec.col,
                "seams": tm.spec.seams,
                "bbox_mm": [round(v, 2) for v in tm.bbox_mm],
                "volume_mm3": round(tm.volume_mm3, 2),
                "is_watertight": tm.is_watertight,
                "fits_bed": tm.fits_bed,
            }
            for tm in tile_meshes
        ],
    }

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for tm in tile_meshes:
            zf.writestr(f"tile_{tm.spec.tile_id}.stl", tm.stl_bytes)
        zf.writestr(
            "assembly_manifest.json",
            json.dumps(manifest, indent=2, ensure_ascii=False),
        )

    return ModularPrintPackage(
        tiles=tuple(tile_meshes),
        rows=rows,
        cols=cols,
        printer=pr,
        joinery=jn,
        manifest=manifest,
        zip_bytes=zip_buf.getvalue(),
    )


def export_modular_stl_zip(
    geom: LatticeGeometryResult,
    filepath: str | Path,
    printer: Optional[PrinterSpec] = None,
    joinery: Optional[JoinerySpec] = None,
) -> ModularPrintPackage:
    """Generate and write the modular STL `.zip` archive to ``filepath``."""
    pkg = build_modular_print_package(geom, printer=printer, joinery=joinery)
    out_path = Path(filepath)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(pkg.zip_bytes)
    return pkg
