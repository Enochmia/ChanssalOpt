# ChanssalOpt — Parametric-Hanok: Architectural Optimization System

**Project Execution & Engineering Blueprint (v2 — Audit-Revised Baseline)**

> **License:** MIT License ([`LICENSE`](./LICENSE))  
> **Third-Party Notices:** See Section 6 (BSD-3-Clause, Apache-2.0, and GEOS LGPL-2.1 attribution)  
> **Document Scope Note:** This blueprint captures the initial v2 architectural design baseline (6 core wallpaper groups). The final implemented scope—expanded to 11 traditional Korean *Changsal* patterns, a 4-Zone Streamlit cockpit with 2.5D solar shadow projection, and verified CAD/3D STL outputs—is documented in [`README.md`](./README.md).

---

## 1. Overview and Background

### 1.1 Historical Motif: Hyeeumwonji (혜음원지)

The **Parametric-Hanok (`ChanssalOpt`)** project bridges traditional Korean timber architecture with verifiable computational building physics. Its architectural motif draws from **Hyeeumwonji (혜음원지)**, a Goryeo Dynasty royal temporary palace and traveler's inn in Paju, South Korea, renowned for terrain-adaptive courtyard planning and passive solar eaves proportions (*Cheoma-gil-i*, 처마 내밀기).

Traditional Hanok structures regulate seasonal solar gain through calibrated eaves geometry—blocking high summer sun (including the August thermal-lag heatwave) while admitting low winter sun deep into living quarters (*Anbang*)—paired with wooden window lattices (*Changsal*) covered with *Hanji* or modern Low-E glazing. **ChanssalOpt** formalizes this vernacular intelligence into a **single closed-loop computational engine** coupling macro-scale annual solar shading with micro-scale lattice symmetry geometry, EN ISO 10077-1 thermal transmittance, and laser/CNC-ready CAD export.

### 1.2 Core Vision & Audit-Aligned Project Goals

1. **Annual Hourly VSA & 3D Finite-Width Solar Optimization (Macro):** Replace naive 2-day solstice-noon closed-form geometry and degenerate 2D roof-curvature optimization with `pvlib`-based 12-month hourly (09:00–15:00) Vertical Shadow Angle (VSA) and 3D finite-width side-spilling irradiance integration that accounts for Korea's August thermal lag.
2. **Formalized 6 Traditional Korean Lattice Symmetry Groups (Micro Geometry):** Focus on the 6 structurally constructible wallpaper groups used in Korean joinery (`pmm`, `cmm`, `p4`, `p4m`, `p6m`, `p2`) rather than over-generalizing all 17 wallpaper groups. Enforce zero floating segments, duplicate coincident edge removal, Shapely rectangular frame clipping, and `unary_union` boolean synthesis for exact area and perimeter metrics.
3. **Closed-Loop Macro–Micro Thermal & Daylight Physics (EN ISO 10077-1):** Couple hourly eaves shading factors directly into window incident solar gain. Compute window transmittance $U_w$ including linear thermal bridge perimeter ($l_g \cdot \psi$), support 3 glazing presets (1-ply Hanji, 2-ply Hanji, Modern Low-E double glazing capturing thermal-inversion physics), and include explicit infiltration (`ACH50`) sensitivity analysis.
4. **Hybrid Discrete–Continuous Pareto Optimization:** Eliminate linear Bang-Bang extreme solutions ($f = 0$ or $1$) and gradient-based `SLSQP` silent failures on discrete step functions by enumerating discrete cell divisions $(n_x, n_y)$ combined with continuous lattice bar width $w \in [w_{\min}, w_{\max}]$ (or `differential_evolution(..., integrality=...)`) to generate multi-objective Pareto fronts across patterns.
5. **Strictly Permissive Open-Source Stack & Production CAD Export:** Exclude GPL/AGPL and unmaintained packages (`pysolar`, `ladybug-*`, `svgwrite`, `create_symmetry`). Export true-millimeter `viewBox` laser-cutting SVGs via `drawsvg` and multi-layered DXFs (`FRAME`, `LATTICE_CUT`, `CENTERLINE`) via `ezdxf`.

---

## 2. System Architecture & Tech Stack

### 2.1 Software Architecture Pipeline (Pure Domain Engine / Thin UI)

Following the **Pure Generator, Thin UI** discipline, all domain physics, geometry, optimization, and CAD export logic lives under `src/parametric_hanok/` with zero Streamlit dependencies, enabling deterministic `pytest` verification and one-command CLI benchmarking.

```text
[ Input Parameters: Latitude, Window Bounds, Glazing Preset, ACH50 ]
                               │
                               ▼
    ┌────────────────────────────────────────────────────────┐
    │  src/parametric_hanok/sun_eaves.py                     │
    │  • pvlib NREL SPA + Ineichen Clear-Sky (12 mo × 09–15h)│
    │  • VSA + 3D Finite-Width Side-Spilling Shading Engine  │
    │  • Decision Vars: Eaves Projection L_e & Clearance g   │
    │  • Output: Hourly Shading Factor S(t) & Optimal (L_e,g)│
    └──────────────────────────┬─────────────────────────────┘
                               │  Hourly Shading Factor S(t)
                               ▼
    ┌────────────────────────────────────────────────────────┐
    │  src/parametric_hanok/lattice_symmetry.py              │
    │  • 6 Wallpaper Groups (pmm, cmm, p4, p4m, p6m, p2)     │
    │  • Deduplicate Edges → Frame Clip → unary_union(w)     │
    │  • Output: Exact A_f, A_g, Boundary Perimeter l_g, Poly│
    └──────────────────────────┬─────────────────────────────┘
                               │  (A_f, A_g, l_g) + S(t)
                               ▼
    ┌────────────────────────────────────────────────────────┐
    │  src/parametric_hanok/thermal_pareto.py                │
    │  • EN ISO 10077-1: U_w = (A_g·U_g + A_f·U_f + l_g·ψ)/A │
    │  • 3 Glazing Presets + ACH50 Infiltration Sensitivity  │
    │  • Hybrid Discrete–Continuous Pareto Front (U_w vs VLT)│
    └──────────────┬───────────────────────────┬─────────────┘
                   │                           │
                   ▼                           ▼
    ┌────────────────────────────┐  ┌─────────────────────────────┐
    │  exporter.py               │  │  app.py (Thin Streamlit UI) │
    │  • drawsvg: True-mm SVG    │  │  • @st.cache_data           │
    │  • ezdxf: Layered DXF      │  │  • @st.fragment isolation   │
    │  • (Opt. Phase 2: 3D OBJ)  │  │  • st.form explicit solver  │
    └────────────────────────────┘  └─────────────────────────────┘
```

### 2.2 Tech Stack & Licensing Audit (Verified Nov 2026)

To ensure clean MIT distribution and avoid copyleft license contamination or abandoned libraries, all dependencies are restricted to actively maintained, permissive packages.

| Category | Library / Tool | Target Version | License | Primary Responsibility & Audit Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Solar Dynamics** | `pvlib` | `>=0.16.1` | BSD-3-Clause | NREL SPA solar position & Ineichen clear-sky irradiance (replaces GPL-3.0 `pysolar`) |
| **2D Geometry** | `Shapely` | `>=2.2.0` | BSD-3-Clause *(GEOS: LGPL-2.1)* | Polygon clipping, `unary_union`, exact $A_f, A_g, l_g$ (dynamic link notice for GEOS) |
| **Numerical & Opt.** | `NumPy` / `SciPy` | `>=2.5` / `>=1.18.1` | BSD-3-Clause | Affine transforms, continuous eaves optimization, `differential_evolution(integrality=...)` |
| **SVG Export** | `drawsvg` | `>=2.5.1` | MIT | True-mm `viewBox` SVG export (replaces inactive `svgwrite` & avoids `ezdxf` SVG coordinate compression) |
| **CAD Export** | `ezdxf` | `>=1.4.5` | MIT | Multi-layered DXF (`FRAME`, `LATTICE_CUT`, `CENTERLINE`) compatible with AutoCAD/LibreCAD |
| **Visualization** | `Plotly` | `>=7.2.0` | MIT | Interactive 2D/3D ray-shading cross-sections, annual solar charts, Pareto front plots |
| **Web Dashboard** | `Streamlit` | `>=1.67.0` | Apache-2.0 | Thin reactive dashboard with `@st.cache_data`, `@st.fragment`, and `st.form` |
| **Testing** | `pytest` | `>=8.0` | MIT | Automated physics, geometry, topology, and CAD round-trip verification |
| **Optional (`print3d`)** | `trimesh` | `>=4.0.0` | MIT | 3D mesh extrusion, bounding-box bed alignment, and binary `.stl`/`.obj` export *(Phase 2 modular 3D printing)* |
| **Optional (`print3d`)** | `mapbox-earcut` | `>=1.0.1` | ISC *(MIT-compatible)* | Permissive 2D polygon-with-holes triangulation backend for `trimesh.creation.extrude_polygon(..., engine="earcut")` |
| **Optional (`print3d`)** | `manifold3d` | `>=2.5.0` | Apache-2.0 | Guaranteed watertight manifold 3D boolean union for 2-layer half-lap joinery (`trimesh.boolean.union(..., engine="manifold")`) |

**Explicitly Excluded Libraries:**
- `pysolar` (GPL-3.0 — license contamination risk)
- `ladybug-core` / `ladybug-geometry` / `honeybee` (AGPL-3.0 / GPL-3.0 — network copyleft propagation)
- `phyver/create_symmetry` (GPL-3.0 — raster-only; never referenced or copied)
- `svgwrite` (PyPI status `7 - Inactive` since 2022-07; replaced by `drawsvg`)
- `triangle` (Shewchuk's Triangle — **Non-Commercial / Restrictive license**; strictly excluded from `trimesh` triangulation backends in favor of `mapbox-earcut`)
- `pymeshlab` / `CGAL` / `bpy` (GPL-3.0 — copyleft infection; excluded in favor of `trimesh` + `manifold3d`)

---

## 3. Detailed Module Specifications

### 3.1 `src/parametric_hanok/sun_eaves.py` (Macro Annual Solar & Eaves Engine)

Computes hourly solar vectors across representative days of all 12 months and evaluates 3D finite-width window shading.

- **Architectural & Mathematical Corrections Applied:**
  - **Eliminates degenerate 2D curvature optimization:** For any monotonically descending roof cross-section (traditional Hanok *mulmae* pitch 25°–35°, average 29°), $y(x) - x\tan\alpha$ is strictly decreasing on $[0, L_e]$, so shadow depth depends solely on the outermost eaves tip $(L_e, y_e)$ with $\partial J / \partial \kappa \equiv 0$ (0.000 m difference). Therefore, catenary/Bézier roof curves and 3D *Anggok* (앙곡, front elevation corner uplift) / *Anheorigok* (안허리곡, plan-view corner outward flare) are rendered strictly as **architectural reference geometry & drainage indicators**, not optimization variables.
  - **Vertical Shadow Angle (VSA) & 3D Finite-Width Side-Spilling:** For solar altitude $\alpha > 0$ and relative wall azimuth $\gamma$ with $|\gamma| < 90^\circ$ (guarding against $\gamma = \pm 90^\circ$ singularities and back-of-facade sun), the vertical projection angle is:
    - $\tan(\gamma_p) = \tan(\alpha) / \cos(\gamma)$
    - Vertical shadow line on the facade from eaves tip $(L_e, y_e)$: $y_{\text{shadow}} = y_e - L_e \cdot \tan(\gamma_p)$
    - Horizontal lateral shadow shift due to finite window width $W_{\text{win}}$ and side eaves overhangs $(e_{\text{left}}, e_{\text{right}})$: $\Delta x = L_e \cdot \tan(\gamma)$
    - Unshaded window area fraction is computed by exact 2D polygon intersection of the projected eaves shadow polygon against the window aperture rectangle $[0, W_{\text{win}}] \times [y_{\text{sill}}, y_{\text{head}}]$.
- **Optimization Formulation (Why `scipy.optimize` is Non-Trivial):**
  - **Decision Variables:** Eaves projection $L_e \in [0.30, 2.50]\text{ m}$ and vertical eaves clearance $g = y_e - y_{\text{head}} \in [0.10, 0.80]\text{ m}$ (optionally lateral overhang margin $e_{\text{side}}$).
  - **Objective Function:** Weighted annual thermal-load index over 12 monthly representative days (09:00–15:00 hourly, using `pvlib` Ineichen clear-sky POA irradiance):
    - Minimize $J(L_e, g) = w_{\text{cool}} \cdot \sum_{\text{Jun–Sep}} I_{\text{unshaded}}(t) - w_{\text{heat}} \cdot \sum_{\text{Nov–Feb}} I_{\text{unshaded}}(t)$
  - Unlike the 2-day solstice-noon closed-form solution ($L_e \approx 0.478\text{ m}$, which leaves 51.0% of the window exposed at noon on Aug 15), this annual integral has no closed-form solution and yields realistic residential Hanok projections ($L_e \approx 0.90\text{–}1.20\text{ m}$ for Seoul 37.57°N).
- **Core Functions & Signatures:**
  - `get_annual_solar_table(lat: float, lon: float, year: int = 2026) -> pd.DataFrame`
  - `compute_3d_shading_fraction(eaves: EavesGeom, window: WindowGeom, altitude_deg: float, rel_azimuth_deg: float) -> float`
  - `evaluate_annual_solar_load(eaves: EavesGeom, window: WindowGeom, solar_df: pd.DataFrame) -> AnnualSolarResult`
  - `optimize_eaves(window: WindowGeom, solar_df: pd.DataFrame, bounds: EavesBounds) -> EavesOptResult`

### 3.2 `src/parametric_hanok/lattice_symmetry.py` (6 Korean Wallpaper Groups & Computational Geometry)

Generates structurally constructible traditional Korean window lattices (*Changsal*) using affine symmetry matrices and exact 2D boolean geometry.

- **Supported 6 Traditional Wallpaper Groups (Corrected Mapping):**

| Traditional Pattern | Wallpaper Group | Geometric & Joinery Characteristics |
| :--- | :--- | :--- |
| **Tti-sal / A-ja-sal** (띠살 · 아자살) | `pmm` | Orthogonal anisotropic rhythm; full-span vertical/horizontal bars to frame |
| **Yong-ja-sal** (용자살) | `cmm` | Centered rectangular orthogonal reflection & centered sub-bars |
| **Wan-ja-sal** (완자살 · 卍) | `p4` | 90° rotational symmetry without mirror axes; continuous interlocking L-bars |
| **Jeong-ja-sal / 45° Bit-sal** (정자살 · 빗살) | `p4m` | Square orthogonal grid or 45° diagonal lattice with 4-fold dihedral symmetry |
| **Gwigap-sal / Soseul-bit-sal** (귀갑살 · 소슬빗살) | `p6m` | Hexagonal/triangular 60° 3-way intersections (high perimeter $l_g$) |
| **Modified Rotational Lattice** (변형 회전살) | `p2` | 180° rotational periodic bars connected continuously to outer frame |

- **4-Stage Computational Geometry Pipeline:**
  1. **Affine Group Generation:** Generate fundamental domain centerlines and tile via exact 2D rotation/reflection/translation matrices over integer cell counts $(n_x, n_y)$.
  2. **Duplicate Coincident Edge Removal:** Quantize endpoints to $10^{-4}\text{ mm}$ tolerance, canonicalize edge ordering (`p0 < p1`), and deduplicate so laser cutters never burn the same path twice.
  3. **Exact Rectangular Frame Clipping & Connectivity Verification:** Intersect centerlines with the inner frame box (`outer_frame` minus outer *Ulgeomi* stile width) via Shapely `.intersection()`, then verify graph connectivity so **zero floating wood pieces** exist.
  4. **Boolean Union (`unary_union`) & Physical Metrics:** Buffer deduplicated centerlines by half bar width ($w/2$) with flat/miter joins, union with the outer frame polygon via `shapely.unary_union`, and subtract from total window area $A_{\text{tot}}$ to eliminate double-counted $w^2$ intersection areas. Return exact wood area $A_f$, glazing aperture area $A_g$ (verified $|A_f + A_g - A_{\text{tot}}| < 10^{-6}\text{ m}^2$), and exact wood–glazing **boundary perimeter $l_g$** (sum of interior hole perimeters).
- **Core Functions & Signatures:**
  - `generate_lattice_centerlines(pattern: PatternType, inner_box: tuple[float, float], nx: int, ny: int) -> list[LineString]`
  - `deduplicate_edges(lines: list[LineString], tol_mm: float = 1e-4) -> list[LineString]`
  - `build_lattice_geometry(pattern: PatternType, window_w: float, window_h: float, frame_w: float, nx: int, ny: int, bar_w: float) -> LatticeGeometryResult` (contains `wood_polygon`, `glazing_holes`, `centerlines`, `A_f`, `A_g`, `l_g`, `is_connected`)

### 3.3 `src/parametric_hanok/thermal_pareto.py` (EN ISO 10077-1, Infiltration & Hybrid Pareto Engine)

Couples macro eaves shading with micro lattice geometry under international fenestration standards.

- **EN ISO 10077-1 Window Thermal Transmittance Formula:**
  $$U_w = \frac{A_g U_g + A_f U_f + l_g \psi}{A_g + A_f}$$
  Including $l_g \cdot \psi$ directly couples pattern geometry to thermal physics: at an identical 35% wood area ratio, *Gwigap-sal* (`p6m`) has ~39.9% longer perimeter $l_g$ than *Tti-sal* (`pmm`), creating measurable thermal differentiation across patterns.
- **3 Verified Glazing & Material Presets (Capturing Thermal Inversion):**
  1. **Traditional 1-ply Hanji (전통 1겹 한지):** Pine frame $U_f = 2.82\text{ W/(m}^2\cdot\text{K)}$ ($\lambda = 0.13\text{ W/(m}\cdot\text{K)}$, 24 mm, $R_{si} = 0.13$, $R_{se} = 0.04$ per EN ISO 10077-1 & UK BR 443); Hanji $U_g = 5.77\text{ W/(m}^2\cdot\text{K)}$, $\text{SHGC} = 0.29$, $\text{VLT} \approx 0.50$ (wood insulates better than Hanji).
  2. **Traditional 2-ply Hanji Double Window (전통 2겹 한지 이중창, 20 mm air gap):** $U_g = 2.83\text{ W/(m}^2\cdot\text{K)}$, $\text{SHGC} \approx 0.22$, $\text{VLT} \approx 0.35$ ($U_g \approx U_f$, demonstrating insulation neutrality).
  3. **Modern Shin-Hanok Low-E Double Glazing (신한옥 로이 복층 시스템창):** $U_g = 1.10\text{ W/(m}^2\cdot\text{K)}$, $\text{SHGC} = 0.56$, $\text{VLT} = 0.72$, $\psi = 0.04\text{ W/(m}\cdot\text{K)}$, KS F 2292 Grade 1 airtightness (**thermal inversion**: glazing outperforms wood frame).
- **Infiltration (`ACH50`) Sensitivity Module:**
  - Models conductive window heat loss vs. infiltration heat loss ($Q_{\text{inf}} = 0.33 \cdot V_{\text{room}} \cdot (\text{ACH50} / 20) \cdot \Delta T$, per KIEAE Shin-Hanok blower-door field measurements of $\text{ACH50} = 8.42\text{–}78.38\text{ h}^{-1}$). Clearly communicates that lattice thermal optimization assumes airtight system framing (KS F 2292 Grade 1) and quantifies relative impact via an interactive slider.
- **Macro–Micro Closed-Loop & Hybrid Discrete–Continuous Pareto Optimization:**
  - Receives hourly unshaded fractions $S(t)$ from `sun_eaves.py` to compute effective transmitted winter solar gain and daylight availability ($\tau_{\text{eff}} = (A_g / A_{\text{tot}}) \cdot \text{VLT} \cdot S_{\text{avg}}$).
  - **Solves Bang-Bang & `SLSQP` Silent Failure:** Never uses `SLSQP` or `Nelder-Mead` on integer step functions. Instead:
    - Enumerates feasible discrete grid divisions $(n_x, n_y) \in [2, 12] \times [2, 16]$ subject to structural stiffness minimum bar width $w \ge w_{\min}$ (e.g., 12 mm) and maximum $w \le w_{\max}$ (e.g., 35 mm), paired with continuous bar-width sweeps or `scipy.optimize.differential_evolution(..., integrality=[True, True, False])`.
    - Computes the non-dominated **Pareto Front** of:
      - Objective 1 ($f_1$): Minimize window thermal transmittance $U_w\ [\text{W/(m}^2\cdot\text{K)}]$ (or winter net thermal loss including eaves-coupled solar gain).
      - Objective 2 ($f_2$): Maximize effective daylight/aperture transmittance $\tau_{\text{eff}}$ (minimizing $-\tau_{\text{eff}}$, with optional glare penalty above threshold).
- **Core Functions & Signatures:**
  - `calculate_iso10077_uw(geom: LatticeGeometryResult, preset: GlazingPreset) -> ThermalMetrics`
  - `compute_infiltration_comparison(uw: float, window_area: float, room_vol: float, delta_t: float, ach50_values: list[float]) -> pd.DataFrame`
  - `compute_pattern_pareto_front(pattern: PatternType, window: WindowGeom, preset: GlazingPreset, shading: AnnualSolarResult) -> ParetoFrontResult`

### 3.4 `src/parametric_hanok/exporter.py` (Laser/CNC-Ready SVG & Multi-Layer DXF)

Translates verified Shapely geometries into fabrication-ready CAD files without coordinate distortion.

- **True-Millimeter SVG (`drawsvg`):** Writes outer frame boundaries and glazing hole cut paths directly from Shapely polygons with explicit `viewBox` and physical `width`/`height` in `mm` (avoiding `ezdxf`'s `SVGBackend` integer coordinate compression).
- **Multi-Layer DXF (`ezdxf`):** Produces DXF R2018 drawings with strict layer separation:
  - `FRAME` (outer *Ulgeomi* boundary)
  - `LATTICE_CUT` (boolean-unioned wood cut outlines for CNC/laser)
  - `CENTERLINE` (deduplicated joinery reference axes)
- **Phase 2 Optional Extension:** 3D extruded `.obj`/`.stl` lattice & eaves framing mesh via `trimesh` (only implemented during the Dec 2–4 buffer after Dec 1 MVP freeze).
- **Core Functions & Signatures:**
  - `export_svg(geom: LatticeGeometryResult, filepath: str) -> str`
  - `export_dxf(geom: LatticeGeometryResult, filepath: str) -> None`

### 3.5 `app.py` & CLI Benchmark (Thin Streamlit Dashboard + Local Reproducibility)

- **Performance Discipline (Preventing Full-Rerun Freezing):**
  - Wrap pure domain functions (`get_annual_solar_table`, `build_lattice_geometry`, `compute_pattern_pareto_front`) in `@st.cache_data`.
  - Isolate the **Macro Eaves Panel** and **Micro Lattice/Pareto Panel** inside separate `@st.fragment` blocks so moving a lattice slider never recomputes annual solar integrals.
  - Place multi-pattern Pareto optimization behind an explicit `st.form` submit button ("Run Pareto Optimization") rather than firing on every slider drag.
- **Dashboard Layout (4 Synchronized Views):**
  1. **Eaves Cross-Section & Annual Solar Chart:** Compares 2-day solstice baseline (0.48 m) vs. annual VSA/3D optimal eaves (~1.05 m), with catenary/Bézier drainage curve overlay and 3D *Anggok*/*Anheorigok* conceptual reference card.
  2. **6-Pattern Korean Lattice SVG Viewer & CAD Download:** Real-time true-scale SVG preview, exact $A_f$ / $A_g$ / $l_g$ readout, and one-click `.svg` + `.dxf` downloads.
  3. **Multi-Pattern Pareto Front (Plotly):** Overlays Pareto curves across all 6 patterns under the selected glazing preset, highlighting how $l_g \cdot \psi$ separates pattern dominance regions.
  4. **Infiltration (`ACH50`) Sensitivity Chart:** Side-by-side bar comparison of conductive window heat loss vs. airtightness leakage loss.
- **Reproducibility & Cloud Sleep Mitigation:** Because Streamlit Community Cloud free apps sleep after 12 hours of inactivity, primary grading reproducibility is guaranteed via local one-command execution (`streamlit run app.py`, `python -m parametric_hanok benchmark`, `pytest`) plus quantitative benchmark tables and demo GIFs embedded in `README.md`.

### 3.6 `src/parametric_hanok/joinery_3d.py` (Modular 3D-Printable Traditional Joinery STL Engine — Phase 2)

Enables users without woodworking or laser/CNC facilities to fabricate Hanok lattices on consumer desktop FDM 3D printers (including small-bed printers such as 180 × 180 mm) and assemble them **without adhesives** using traditional Korean wooden joinery (*Jumeokjang* dovetail + *Banteok* half-lap).

#### 3.6.1 Architectural Isolation & Zero-Regression Guarantee

- **Purely Additive Module:** Consumes `LatticeGeometryResult` from `lattice_symmetry.py` strictly as read-only input. Zero changes are required to `sun_eaves.py`, `lattice_symmetry.py`, `thermal_pareto.py`, or `exporter.py`.
- **Optional Dependency Extra (`print3d`):** Declared in `pyproject.toml` under `[project.optional-dependencies] print3d = ["trimesh>=4.0.0", "mapbox-earcut>=1.0.1", "manifold3d>=2.5.0"]`.
- **Graceful Degradation:** `app.py` and `cli.py` lazily import `joinery_3d` inside `try/except ImportError` so core MVP tests and 2D SVG/DXF workflows run cleanly even when `print3d` extras are not installed.

#### 3.6.2 Data Structures & Parameter Specifications (All Dimensions in Millimeters)

| Dataclass | Field | Type | Default | Constraint / Physical Meaning |
| :--- | :--- | :--- | :--- | :--- |
| `PrinterSpec` | `bed_x_mm` | `float` | `180.0` | Printable bed width $B_x > 0$ (e.g. Bambu A1 Mini = 180, Prusa/Ender = 220–250 mm) |
| | `bed_y_mm` | `float` | `180.0` | Printable bed depth $B_y > 0$ |
| | `bed_z_mm` | `float` | `180.0` | Printable bed height $B_z > 0$ |
| | `bed_margin_mm` | `float` | `5.0` | Per-side skirt/brim clearance margin $m_{\text{bed}} \ge 0$ |
| | `nozzle_mm` | `float` | `0.4` | FDM nozzle diameter (used to validate minimum wall thickness $\ge 3 \times \text{nozzle}$) |
| `JoineryMode` | *(Enum)* | `str` | `"sliding_dovetail"` | `"sliding_dovetail"` (full-height zero-overhang *Jumeokjang*, slides along Z) or `"halflap_dovetail"` (2-layer *Banteok* + *Jumeokjang* Z-locking shoulder) |
| `JoinerySpec` | `mode` | `JoineryMode` | `SLIDING_DOVETAIL` | Traditional joinery lock type |
| | `depth_mm` | `float` | `16.0` | Total Z-extrusion thickness $D$ of the printed lattice ($D \ge 6.0$ mm, $D \le B_z$) |
| | `rib_width_mm` | `float` | `10.0` | Total connecting sub-frame rib width $w_{\text{rib}}$ across each internal seam ($w_{\text{rib}}/2$ per mating tile; $\ge 2 \cdot d_{\text{tenon}}$ or $\ge 8$ mm) |
| | `clearance_mm` | `float` | `0.22` | FDM fit clearance $c \in [0.05, 0.60]$ mm added to female mortise walls (0.15 = tight press-fit, 0.22 = standard PLA slip-fit, 0.30 = loose) |
| | `dovetail_depth_mm` | `float` | `6.0` | Tenon protrusion depth $d \in [3.0, 15.0]$ mm |
| | `dovetail_neck_mm` | `float` | `5.0` | Narrow neck width $n$ at seam root ($n \ge 3.0$ mm) |
| | `dovetail_head_mm` | `float` | `8.5` | Flared head width $h > n + 1.5$ mm (wedge angle $\approx 15^\circ\text{–}20^\circ$ prevents X/Y pull-out) |
| | `joint_spacing_mm` | `float` | `55.0` | Target center-to-center spacing $s_{\text{joint}}$ along each seam |
| | `scale_factor` | `float` | `1.0` | Model scale multiplier (e.g. `1.0` = 1:1 full scale, `0.25` = 1:4 architectural study model) |
| `ModuleTileSpec` | `row`, `col`, `tile_id` | `int`, `int`, `str` | — | 0-indexed grid coordinates and human-readable ID (e.g. `"R0_C1"`) |
| | `x_min_mm`, `x_max_mm`, `y_min_mm`, `y_max_mm` | `float` | — | Tile body bounding rectangle in scaled window mm coordinates |
| | `seams` | `dict[str, str]` | — | Map of `{"east", "west", "north", "south"}` to `"none" | "male" | "female"` |
| `JoineryModuleMesh` | `spec`, `mesh`, `stl_bytes`, `bbox_mm`, `is_watertight`, `volume_mm3`, `fits_bed` | — | — | Bed-aligned (`min=(0,0,0)`) `trimesh.Trimesh`, binary STL payload, and verification flags |
| `ModularPrintPackage` | `tiles`, `rows`, `cols`, `printer`, `joinery`, `manifest`, `zip_bytes` | — | — | Complete set of tiles, JSON assembly manifest, and downloadable `.zip` archive |

#### 3.6.3 4-Stage Modular Joinery & Watertight STL Pipeline

1. **Stage 1 — Bed-Aware Modular Tiling (`compute_tile_grid`):**
   - Compute scaled window dimensions: $W_{\text{mm}} = \text{geom.window\_w} \times 1000 \times \text{scale\_factor}$, $H_{\text{mm}} = \text{geom.window\_h} \times 1000 \times \text{scale\_factor}$.
   - Reserve bed margin on both sides plus outward male dovetail protrusion $d$:
     $$S_{\max,x} = B_x - 2 m_{\text{bed}} - d, \qquad S_{\max,y} = B_y - 2 m_{\text{bed}} - d$$
   - Validate $S_{\max,x} > 2 w_{\text{rib}}$, $S_{\max,y} > 2 w_{\text{rib}}$, and $D \le B_z - m_{\text{bed}}$; raise descriptive `ValueError` otherwise.
   - Grid division counts: $C = \max(1, \lceil W_{\text{mm}} / S_{\max,x} \rceil)$, $R = \max(1, \lceil H_{\text{mm}} / S_{\max,y} \rceil)$.
   - Uniform tile body spans: $\Delta x = W_{\text{mm}} / C$, $\Delta y = H_{\text{mm}} / R$. Every tile $(r, c)$ occupies $[c \Delta x, (c+1)\Delta x] \times [r \Delta y, (r+1)\Delta y]$.
   - **Deterministic Seam Parity Rule (Zero Mismatched Mates):**
     - East seam ($c < C - 1$): `"male"` on $(r, c)$, `"female"` on $(r, c + 1)$ West seam.
     - North seam ($r < R - 1$): `"male"` on $(r, c)$, `"female"` on $(r + 1, c)$ South seam.
     - Perimeter seams ($c = 0$ West, $c = C-1$ East, $r = 0$ South, $r = R-1$ North): `"none"`.

2. **Stage 2 — Universal Connecting Sub-Frame Rib (All 6 Wallpaper Groups):**
   - Scale `geom.wood_polygon` from meters to millimeters ($\times 1000 \cdot \text{scale\_factor}$) via `shapely.affinity.scale`.
   - Clip to tile body rectangle $T_{r,c} = \text{box}(x_0, y_0, x_1, y_1)$.
   - For every interior seam (`east`, `west`, `north`, `south` where role $\neq$ `"none"`), boolean-union an interior rib strip of width $w_{\text{rib}} / 2$ along that edge (with minimum wall thickness $\ge d + c + 3 \cdot \text{nozzle\_mm}$ on female seams so the mortise never breaks through the rib back-wall).
   - *Why this works for all 6 groups:* Diagonal (`45° Bit-sal`) and hexagonal (`Gwigap-sal p6m`) bars terminate cleanly into the solid seam rib rather than creating fragile, unprintable razor-thin slivers.

3. **Stage 3 — Traditional Korean Dovetail (*Jumeokjang*) & Half-Lap (*Banteok*) 2D Polygon Synthesis:**
   - Along an interior seam of length $L$, compute joint count $k = \max(1, \lfloor (L - 2 w_{\text{rib}}) / s_{\text{joint}} \rfloor)$ and distribute joint centers uniformly inside $[w_{\text{rib}}, L - w_{\text{rib}}]$ so joints never collide with tile corners.
   - Define local seam coordinates $(u, v)$ where $u$ runs along the seam and $v$ points outward from the tile:
     - **Male Dovetail Tenon (수장부, unioned onto male tile):**
       $$\text{Tenon}(u_i) = \text{Polygon}\!\left[\left(u_i - \tfrac{n}{2}, 0\right),\; \left(u_i - \tfrac{h}{2}, d\right),\; \left(u_i + \tfrac{h}{2}, d\right),\; \left(u_i + \tfrac{n}{2}, 0\right)\right]$$
       *(Overlap root by $-0.1$ mm into the tile body before `unary_union` to avoid collinear floating-point slivers.)*
     - **Female Dovetail Mortise (암장부, differenced from female tile):**
       Expanded outward by FDM clearance $c$ on all three mating faces:
       $$\text{Mortise}(u_i) = \text{Polygon}\!\left[\left(u_i - \tfrac{n}{2} - c, +0.1\right),\; \left(u_i - \tfrac{h}{2} - c, -(d + c)\right),\; \left(u_i + \tfrac{h}{2} + c, -(d + c)\right),\; \left(u_i + \tfrac{n}{2} + c, +0.1\right)\right]$$
   - **Two Joinery Modes:**
     - `JoineryMode.SLIDING_DOVETAIL` *(Default — 100% Zero-Overhang Support-Free FDM):* Single full-height 2D polygon $P_{\text{tile}}$ extruded over $z \in [0, D]$. Tenons lock X/Y tension via the dovetail wedge and slide vertically along Z with calibrated friction fit (`clearance_mm`).
     - `JoineryMode.HALFLAP_DOVETAIL` *(Traditional *Banteok + Jumeokjang* Z-Axis Lock):* Splits into two Z-layers:
       - Bottom layer $z \in [0, D/2]$: $P_{\text{bot}}$ includes Male tenons and Female mortises.
       - Top layer $z \in [D/2, D]$: $P_{\text{top}}$ has a half-lap interlocking step (Male seam recessed inward by $0.5 \cdot d$, Female seam protruding by $0.5 \cdot d - c$ as a top lip capping the tenon, with $c_z = 0.20$ mm Z-clearance), locking the assembly against both X/Y pull-out and Z-axis vertical slip.

4. **Stage 4 — Watertight 3D Extrusion, Bed Alignment & ZIP Packaging:**
   - Extrude each valid 2D Shapely polygon via `trimesh.creation.extrude_polygon(poly, height, engine="earcut")` (`mapbox-earcut`, ISC).
   - For `HALFLAP_DOVETAIL`, translate the top-layer mesh by $+D/2$ along Z (with $0.01$ mm overlap) and fuse with the bottom-layer mesh via `trimesh.boolean.union([bot_mesh, top_mesh], engine="manifold")` (`manifold3d`, Apache-2.0) to eliminate internal coplanar faces and guarantee `mesh.is_watertight == True`.
   - Normalize each tile onto the print bed origin: translate by `(-min_x, -min_y, -min_z)` so its bounding box satisfies `0 <= x <= B_x`, `0 <= y <= B_y`, `0 <= z <= B_z`.
   - Serialize each tile to binary STL (`mesh.export(file_type="stl")`) and bundle all `tile_R{r}_C{c}.stl` files plus `assembly_manifest.json` (grid dimensions, tile list, seam map, joinery parameters, recommended PLA/PETG print settings) into an in-memory `.zip` archive.

#### 3.6.4 Core Functions & Signatures

- `compute_tile_grid(window_w_m: float, window_h_m: float, printer: PrinterSpec, joinery: JoinerySpec) -> tuple[list[ModuleTileSpec], int, int]`
- `build_tile_2d_layers(wood_poly_mm: Polygon, tile: ModuleTileSpec, joinery: JoinerySpec) -> tuple[Polygon, Optional[Polygon]]`
- `extrude_tile_mesh(tile: ModuleTileSpec, bot_poly: Polygon, top_poly: Optional[Polygon], printer: PrinterSpec, joinery: JoinerySpec) -> JoineryModuleMesh`
- `build_modular_print_package(geom: LatticeGeometryResult, printer: PrinterSpec, joinery: JoinerySpec) -> ModularPrintPackage`
- `export_modular_stl_zip(geom: LatticeGeometryResult, filepath: str | Path, printer: PrinterSpec, joinery: JoinerySpec) -> ModularPrintPackage`

#### 3.6.5 UI / CLI Integration & Verification Gate

- **Streamlit UI (`app.py`):** Add a collapsible **"3D Printing Modular Joinery Export (STL .zip)"** section inside View 2 with bed-size presets (`180×180 mm A1 Mini`, `220×220 mm Ender/Prusa`, `256×256 mm P1S/X1C`, `Custom`), joinery mode selector (`Sliding Dovetail` / `Half-Lap Dovetail`), FDM clearance slider (`0.10–0.40 mm`), scale factor, 2D tile-grid preview showing seam parity, and one-click `.zip` STL download.
- **CLI (`cli.py`):** Add `python -m parametric_hanok print3d --pattern p6m --bed-x 180 --bed-y 180 --clearance 0.22 --out ./out_stl.zip` subcommand.
- **Automated Verification Gate (`tests/test_joinery_3d.py`):**
  1. **Bed-Fit Guarantee:** For all 6 core patterns on a small 180 × 180 mm bed (1.0 × 1.5 m window at 1:2 scale = 500 × 750 mm), every generated tile satisfies `bbox_x <= bed_x_mm`, `bbox_y <= bed_y_mm`, `bbox_z <= bed_z_mm`, and `fits_bed == True`.
  2. **Watertight Manifold Guarantee:** Every tile mesh in both `SLIDING_DOVETAIL` and `HALFLAP_DOVETAIL` modes satisfies `mesh.is_watertight == True`, `mesh.volume > 0`, and parses back cleanly via `trimesh.load`.
  3. **Zero-Interference Tolerance Check:** Mating Male tenon and Female mortise 2D polygons have `intersection.area == 0.0` (exact positive FDM clearance `clearance_mm > 0`), and when the clearance is shrunk to 0, the wedge head strictly exceeds the neck (`h > n`), confirming mechanical lock.
  4. **ZIP & Manifest Integrity:** Exported `.zip` contains exactly `rows * cols` `.stl` files plus valid `assembly_manifest.json`.

---

## 4. Revised Daily Development Milestones (Nov 27 – Dec 6, 2026)

Structured around a **hard Dec 1 MVP Freeze** (100% functional, zero-penalty deliverable) followed by a **Dec 2–4 Enhancement Buffer** and **Dec 5–6 Clean-Environment Audit**.

```text
Phase 1: Core & MVP ──► Phase 2: Buffer ──► Phase 3: Audit
  (11/27 – 12/01)       (12/02 – 12/04)     (12/05 – 12/06)
```

| Date | Phase | Task Description | Deliverables | Verification Gate (`pytest` / Metric) |
| :--- | :--- | :--- | :--- | :--- |
| **11/27 (Fri)** | **Core Macro** | Init MIT repo & `pyproject.toml`; implement `sun_eaves.py` (`pvlib` 12-mo hourly VSA + 3D finite-width shading + continuous eaves optimizer). | `sun_eaves.py`, `tests/test_sun_eaves.py` | Seoul 37.57°N: Solstice baseline ≈ 0.48 m vs. annual optimal ≈ 0.90–1.20 m; zero division-by-zero at $\gamma = \pm 90^\circ$. |
| **11/28 (Sat)** | **Core Micro** | Implement 6 Korean wallpaper groups (`pmm`, `cmm`, `p4`, `p4m`, `p6m`, `p2`), edge deduplication, frame clipping, connectivity check, and `unary_union`. | `lattice_symmetry.py`, `tests/test_lattice.py` | All 6 patterns: 0 floating segments, 0 duplicate edges, $\|A_f + A_g - A_{\text{tot}}\| < 10^{-6}\text{ m}^2$. |
| **11/29 (Sun)** | **Physics & CAD** | Implement `thermal_pareto.py` (EN ISO 10077-1 $l_g\psi$, 3 glazing presets, `ACH50` sensitivity, eaves-coupled hybrid Pareto) & `exporter.py` (`drawsvg` SVG + `ezdxf` DXF). | `thermal_pareto.py`, `exporter.py`, unit tests | Same 35% wood area across 4 patterns shows distinct $U_w$ via $l_g\psi$; DXF re-parses cleanly via `ezdxf.readfile`. |
| **11/30 (Mon)** | **Thin UI & CLI** | Build `app.py` (`@st.cache_data`, `@st.fragment`, `st.form`) with 4 interactive Plotly/SVG views + `python -m parametric_hanok benchmark` CLI. | `app.py`, `cli.py`, integration tests | Slider response < 0.5 s; downloaded SVG & DXF open accurately in external viewers; 100% `pytest` pass. |
| **12/01 (Tue)** | **MVP Freeze** | **Freeze 1st complete submission-ready MVP**; author `README.md` with demo GIF, quantitative tables, implementation scope boundary, licenses, and references. | Frozen MVP tag (`v1.0-mvp`), `README.md` | **Submission-Ready Gate:** Zero crash, zero missing citation/license, reproducible via local one-command run. |
| **12/02–12/04 (Wed–Fri)** | **Buffer & 3D Joinery** | Implement `joinery_3d.py` (bed-aware modular tiling, *Jumeokjang* dovetail + *Banteok* half-lap STL `.zip` export, `tests/test_joinery_3d.py`), integrate optional 3D print panel/CLI, and run typing/lint cleanup. | `joinery_3d.py`, `tests/test_joinery_3d.py`, polished UI/CLI | All 6 patterns fit 180×180 mm bed, `is_watertight == True`, zero regressions against `v1.0-mvp`. |
| **12/05–12/06 (Sat–Sun)** | **Final Audit & Submit** | Extract final `.zip` into a **brand-new clean `venv`**, run `pip install`, `pytest`, `benchmark` CLI, and `streamlit run app.py`; verify license & citations before Dec 6 23:59 deadline. | Final archive & Defense Deck | Clean `venv` 100% pass; zero risk of non-execution (−10) or incomplete (−5) penalties. |

---

## 5. Evaluation Defense, Implementation Scope & Citation Protocol

### 5.1 Technical Complexity Matrix

```text
                          COMPLEXITY MATRIX
   High │                                  [Annual VSA + 3D Finite-Width Shading]
        │                                  [ISO 10077-1 Hybrid Pareto Solver]
        │
DIFFICULTY│                 [6-Group Affine + Shapely Boolean Union]
        │                   [True-mm SVG & Multi-Layer DXF Pipeline]
   Low  │  [Thin Streamlit UI (@st.fragment)]
        └─────────────────────────────────────────────────────────────────
           Low                                                      High
                                   CREATIVITY
```

### 5.2 Key Technical Defense Arguments

1. **Closed-Loop Building Physics over Disconnected Toys:** Rather than presenting isolated solar calculators and decorative SVG generators, `sun_eaves.py` feeds hourly 3D shading fractions directly into `thermal_pareto.py`, while `lattice_symmetry.py` supplies exact boolean-unioned areas and thermal-bridge perimeters ($l_g$) that physically differentiate traditional patterns.
2. **Elimination of Common Mathematical & Solver Pitfalls:** Explicitly avoids 2D roof-curvature degeneracy ($\partial J / \partial \kappa \equiv 0$), 2-day solstice over-heating during Korea's August thermal lag, linear Bang-Bang extreme solutions, and `SLSQP` silent failures on discrete step-function tilings.
3. **Honest Modeling Boundaries (Infiltration & Thermal Inversion):** Explicitly accounts for thermal inversion in modern Low-E Shin-Hanok glazing ($U_g = 1.10 < U_f = 2.82$) and quantifies blower-door infiltration (`ACH50`) sensitivity rather than overclaiming conductive savings.
4. **Clean Permissive Stack & Zero License Contamination:** Every dependency is MIT, BSD-3-Clause, or Apache-2.0 (with explicit LGPL-2.1 dynamic-link attribution for Shapely's GEOS backend), cleanly excluding GPL/AGPL libraries (`pysolar`, `ladybug-*`, `create_symmetry`).

### 5.3 Implementation Scope Boundary

- **Directly Designed & Implemented Modules:**
  - `src/parametric_hanok/sun_eaves.py`: VSA + 3D finite-width side-spilling polygon shading integration and annual cooling/heating load optimizer.
  - `src/parametric_hanok/lattice_symmetry.py`: 6 Korean wallpaper-group affine generators, endpoint-quantized edge deduplication, connectivity validator, and boolean-union metric extractor.
  - `src/parametric_hanok/thermal_pareto.py`: EN ISO 10077-1 $l_g \cdot \psi$ transmittance calculator, 3-preset thermal-inversion model, `ACH50` sensitivity engine, and hybrid discrete–continuous Pareto solver.
  - `src/parametric_hanok/exporter.py`: True-mm `drawsvg` serializer and multi-layer `ezdxf` generator.
  - `src/parametric_hanok/joinery_3d.py`: Bed-aware modular tiling, connecting sub-frame ribs, traditional Korean *Jumeokjang* dovetail / *Banteok* half-lap 2D–3D geometry, and watertight STL `.zip` packager.
- **Delegated External Libraries:** Solar ephemeris & clear-sky irradiance (`pvlib`), 2D polygon boolean kernels (`Shapely`), numerical optimization primitives (`SciPy`), DXF/SVG serialization backends (`ezdxf`, `drawsvg`), 3D extrusion & manifold union (`trimesh`, `mapbox-earcut`, `manifold3d`), visualization & UI (`Plotly`, `Streamlit`).

### 5.4 Prior-Art Differentiation & Academic References

- **Prior Open-Source Differentiation:**
  - *Lattice Generators:* `evoluteur/kumiko-maker` (MIT) and `majjacz/kumiko-designer` (Unlicense) target Japanese Kumiko joinery/CNC without building-physics optimization; **ChanssalOpt** formalizes Korean *Changsal* wallpaper groups, couples exact perimeter $l_g$ to EN ISO 10077-1 thermal transmittance, and adds bed-aware adhesive-free 3D-printable Korean joinery STL modularization.
  - *Solar / Hanok Tools:* `idfkit/idfkit-shoebox` (MIT) simulates generic rectangular boxes, and `midagedev/cheoma` focuses on procedural 3D village massing; **ChanssalOpt** unifies traditional Hanok eaves shading with window-lattice thermal/daylight Pareto optimization in a single Python workflow.
- **Standards & Academic References:**
  1. **EN ISO 10077-1:** Thermal performance of windows, doors and shutters — Calculation of thermal transmittance ($U_w$, $l_g\psi$, $R_{si} = 0.13$, $R_{se} = 0.04\text{ m}^2\cdot\text{K/W}$).
  2. **UK BRE BR 443:** Conventions for U-value calculations (softwood thermal conductivity $\lambda = 0.13\text{ W/(m}\cdot\text{K)}$).
  3. **MDPI *Buildings* (2024):** Quantitative survey of ~50 traditional Hanok eaves projections (avg. 2,577 mm; inner angle avg. 28°; roof pitch 25°–35°, avg. 29°).
  4. **AURI (건축공간연구원):** Modern Shin-Hanok model eaves projection guidelines ($\le 1,200\text{ mm}$).
  5. **MDPI *Sustainability* (2018) & *BioResources* (2018):** Traditional Hanok window thermal transmittance ($U = 4.177\text{–}5.879\text{ W/(m}^2\cdot\text{K)}$, $\text{SHGC} = 0.29$) and architectural code benchmarks.
  6. **KIEAE Journal:** Blower-door airtightness measurements of 16 Shin-Hanok houses / 26 rooms ($\text{ACH50} = 8.42\text{–}78.38\text{ h}^{-1}$, 81% ASHRAE Class I–J).
  7. **안은영·김재원 (2012):** CFD analysis of convective heat loss vs. Hanok window lattice aspect ratio and frame depth.
  8. **이순지·김유신·최안섭 (2008):** Optical daylight diffusion and glare-reduction evaluation of traditional Hanji windows.

---

## 6. Licensing & Third-Party Notices

**ChanssalOpt** is distributed under the **MIT License** ([`LICENSE`](./LICENSE)).

This project relies on external open-source packages installed via `pip` / `pyproject.toml` (not vendored in source). In accordance with **BSD-3-Clause**, **Apache-2.0**, **ISC**, and **LGPL-2.1** license terms:

- **BSD-3-Clause Dependencies** (`pvlib`, `Shapely`, `NumPy`, `SciPy`):
  - Copyright notices, license conditions, and warranty disclaimers of each upstream project are preserved in their respective package distributions (`dist-info/METADATA` / `LICENSE`).
  - Per the BSD-3-Clause non-endorsement clause, the names of upstream copyright holders and contributors (`pvlib`, `Shapely`, `NumPy`, `SciPy`) are **not** used to endorse or promote products derived from this software without specific prior written permission.
- **LGPL-2.1 Dynamic-Link Notice (`GEOS` via `Shapely`):**
  - While `Shapely` itself is licensed under BSD-3-Clause, its binary wheels dynamically link against **GEOS** (Geometry Engine - Open Source), which is licensed under **LGPL-2.1**. Users redistributing bundled executables must preserve GEOS LGPL-2.1 notices and allow relinking against modified GEOS shared libraries.
- **Apache-2.0 Dependencies** (`Streamlit`, optional `manifold3d`):
  - Distributed under Apache License 2.0; upstream copyright and `NOTICE` attributions are retained in packaged distributions. Fully compatible with MIT project licensing (no copyleft propagation).
- **ISC Dependency** (optional `mapbox-earcut`):
  - Distributed under the permissive ISC License (functionally equivalent to MIT/BSD-2-Clause); upstream copyright and permission notice preserved in package distributions.
- **MIT Dependencies** (`drawsvg`, `ezdxf`, `Plotly`, `pytest`, optional `trimesh`):
  - Permissive MIT License; fully compatible with MIT distribution.
