"""Quantitative benchmark & CAD export CLI for Parametric-Hanok (ChanssalOpt).

Usage:
    python -m parametric_hanok benchmark
    python -m parametric_hanok benchmark --export-dir ./out_cad
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Optional, Sequence

from parametric_hanok.lattice_symmetry import (
    WALLPAPER_SIX_CORE,
    PatternType,
    build_lattice_geometry,
)
from parametric_hanok.sun_eaves import WindowGeom, get_annual_solar_table, optimize_eaves
from parametric_hanok.thermal_pareto import (
    GlazingPresetKey,
    compare_patterns_at_matched_wood_ratio,
    compute_infiltration_comparison,
)


def run_benchmark(
    lat: float = 37.5665,
    lon: float = 126.9780,
    export_dir: Optional[Path] = None,
) -> str:
    """Execute the full quantitative benchmark and return a Markdown report."""
    lines: list[str] = []
    lines.append("# ChanssalOpt (Parametric-Hanok) Quantitative Benchmark Report")
    lines.append("")

    # 1. Macro Eaves Benchmark (Seoul 37.57 deg N)
    win_macro = WindowGeom(width=2.0, y_sill=0.4, y_head=2.0, wall_azimuth=180.0)
    solar_df = get_annual_solar_table(lat=lat, lon=lon, year=2026)
    opt = optimize_eaves(window=win_macro, solar_df=solar_df, lat_for_baseline=lat)

    lines.append("## 1. Macro Eaves Optimization (2-Day Solstice vs. Annual VSA + 3D Finite-Width)")
    lines.append("")
    lines.append("| Design | Projection L_e (m) | Clearance g (m) | Aug 15 Noon Unshaded (%) | Winter Mean Unshaded (%) | Objective J |")
    lines.append("| :--- | ---: | ---: | ---: | ---: | ---: |")
    lines.append(
        f"| 2-Day Solstice Baseline | {opt.solstice_baseline_eaves.projection:.3f} | "
        f"{opt.solstice_baseline_eaves.clearance:.3f} | "
        f"{opt.solstice_baseline_eval.aug15_noon_unshaded * 100:.1f}% | "
        f"{opt.solstice_baseline_eval.mean_winter_unshaded * 100:.1f}% | "
        f"{opt.solstice_baseline_eval.objective_value:.1f} |"
    )
    lines.append(
        f"| Annual VSA/3D Optimal | {opt.optimal_eaves.projection:.3f} | "
        f"{opt.optimal_eaves.clearance:.3f} | "
        f"{opt.evaluation.aug15_noon_unshaded * 100:.1f}% | "
        f"{opt.evaluation.mean_winter_unshaded * 100:.1f}% | "
        f"{opt.evaluation.objective_value:.1f} |"
    )
    lines.append("")

    # 2. Micro EN ISO 10077-1 Benchmark (4 patterns at matched 35% wood area)
    iso_df = compare_patterns_at_matched_wood_ratio(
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
    lines.append("## 2. EN ISO 10077-1 Thermal Bridge Differentiation (Matched 35% Wood Area, Low-E)")
    lines.append("")
    lines.append("| Pattern | Group | Bar w (mm) | Holes | Perimeter l_g (m) | Area-Only U_w | ISO 10077-1 U_w | Bridge +ΔU |")
    lines.append("| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for _, row in iso_df.iterrows():
        lines.append(
            f"| `{row['pattern']}` | `{row['wallpaper_group']}` | {row['bar_w_mm']:.1f} | "
            f"{int(row['glazing_holes'])} | {row['l_g_m']:.2f} | "
            f"{row['u_w_area_only']:.3f} | {row['u_w_iso10077']:.3f} | +{row['thermal_bridge_delta_u']:.3f} |"
        )
    lines.append("")

    # 3. Infiltration Sensitivity Benchmark
    inf_df = compute_infiltration_comparison(
        uw=4.177, window_area=3.0, room_vol=31.1, delta_t=22.4
    )
    lines.append("## 3. Infiltration (ACH50) Sensitivity vs. Window Conduction (Seoul Jan, ΔT=22.4 K)")
    lines.append("")
    lines.append("| ACH50 (h⁻¹) | Natural ACH | Conductive Loss (W) | Infiltration Loss (W) | Inf/Cond Ratio |")
    lines.append("| ---: | ---: | ---: | ---: | ---: |")
    for _, row in inf_df.iterrows():
        lines.append(
            f"| {row['ach50_h_inv']:.1f} | {row['ach_natural_h_inv']:.2f} | "
            f"{row['conductive_loss_w']:.1f} | {row['infiltration_loss_w']:.1f} | "
            f"{row['infiltration_to_conduction_ratio']:.2f}x |"
        )
    lines.append("")

    # 4. Optional CAD Batch Export for all 6 core wallpaper groups
    if export_dir is not None:
        from parametric_hanok.exporter import export_dxf, export_svg

        export_dir.mkdir(parents=True, exist_ok=True)
        lines.append(f"## 4. Exported CAD Artifacts (`{export_dir}`)")
        lines.append("")
        for pat in WALLPAPER_SIX_CORE:
            geom = build_lattice_geometry(
                pattern=pat, window_w=1.0, window_h=1.5, frame_w=0.04, nx=4, ny=6, bar_w=0.018
            )
            svg_p = export_dir / f"chanssal_{pat.value}.svg"
            dxf_p = export_dir / f"chanssal_{pat.value}.dxf"
            export_svg(geom, svg_p)
            export_dxf(geom, dxf_p)
            lines.append(f"- `{pat.value}`: `{svg_p.name}`, `{dxf_p.name}` (connected={geom.is_connected}, l_g={geom.l_g:.2f} m)")
        lines.append("")

    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="parametric-hanok",
        description="ChanssalOpt — Parametric-Hanok building-physics & CAD CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    bench = sub.add_parser(
        "benchmark",
        help="Run quantitative eaves, EN ISO 10077-1, and infiltration benchmarks.",
    )
    bench.add_argument("--lat", type=float, default=37.5665, help="Site latitude (default: Seoul 37.5665)")
    bench.add_argument("--lon", type=float, default=126.9780, help="Site longitude (default: Seoul 126.9780)")
    bench.add_argument(
        "--export-dir",
        type=Path,
        default=None,
        help="Optional output directory to export SVG & DXF files for the 6 core traditional patterns.",
    )

    p3d = sub.add_parser(
        "print3d",
        help="Export bed-aware modular 3D-printable Korean joinery STL .zip package.",
    )
    pattern_choices = [p.value for p in PatternType]
    p3d.add_argument(
        "--pattern",
        type=str,
        default="p6m",
        choices=pattern_choices,
        help=f"Pattern key ({', '.join(pattern_choices)})",
    )
    p3d.add_argument("--window-w", type=float, default=1.0, help="Window width in meters")
    p3d.add_argument("--window-h", type=float, default=1.5, help="Window height in meters")
    p3d.add_argument("--nx", type=int, default=4, help="Horizontal cell count")
    p3d.add_argument("--ny", type=int, default=6, help="Vertical cell count")
    p3d.add_argument("--bar-w-mm", type=float, default=18.0, help="Lattice bar width in mm")
    p3d.add_argument("--bed-x", type=float, default=180.0, help="3D printer bed X size in mm")
    p3d.add_argument("--bed-y", type=float, default=180.0, help="3D printer bed Y size in mm")
    p3d.add_argument("--bed-z", type=float, default=180.0, help="3D printer bed Z size in mm")
    p3d.add_argument("--depth", type=float, default=14.0, help="Extrusion depth in mm")
    p3d.add_argument("--clearance", type=float, default=0.22, help="FDM joinery clearance in mm")
    p3d.add_argument("--scale", type=float, default=0.25, help="Model scale factor (e.g. 1.0 or 0.25)")
    p3d.add_argument(
        "--mode",
        type=str,
        default="sliding_dovetail",
        choices=["sliding_dovetail", "halflap_dovetail"],
        help="Traditional Korean joinery mode",
    )
    p3d.add_argument("--out", type=Path, required=True, help="Output .zip file path")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "benchmark":
        report = run_benchmark(lat=args.lat, lon=args.lon, export_dir=args.export_dir)
        print(report)
        return 0
    if args.command == "print3d":
        try:
            from parametric_hanok.joinery_3d import (
                JoineryMode,
                JoinerySpec,
                PrinterSpec,
                export_modular_stl_zip,
            )
        except ImportError as exc:
            print(
                f"Error: 3D printing export requires optional [print3d] dependencies "
                f"(pip install -e '.[print3d]'): {exc}",
                file=sys.stderr,
            )
            return 2

        geom = build_lattice_geometry(
            pattern=PatternType(args.pattern),
            window_w=args.window_w,
            window_h=args.window_h,
            nx=args.nx,
            ny=args.ny,
            bar_w=args.bar_w_mm / 1000.0,
        )
        pkg = export_modular_stl_zip(
            geom=geom,
            filepath=args.out,
            printer=PrinterSpec(
                bed_x_mm=args.bed_x,
                bed_y_mm=args.bed_y,
                bed_z_mm=args.bed_z,
            ),
            joinery=JoinerySpec(
                mode=JoineryMode(args.mode),
                depth_mm=args.depth,
                clearance_mm=args.clearance,
                scale_factor=args.scale,
            ),
        )
        print(
            f"Exported {len(pkg.tiles)} modular STL tiles ({pkg.rows}x{pkg.cols} grid, "
            f"mode={pkg.joinery.mode.value}, all_watertight={all(t.is_watertight for t in pkg.tiles)}) "
            f"to {args.out}"
        )
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
