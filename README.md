# ChanssalOpt (Parametric-Hanok)

[![CI](https://github.com/Enochmia/ChanssalOpt/actions/workflows/ci.yml/badge.svg)](https://github.com/Enochmia/ChanssalOpt/actions/workflows/ci.yml)
![Python >=3.11](https://img.shields.io/badge/python-%3E%3D3.11-blue.svg)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)

**한국 전통 한옥(혜음원지 모티프)의 처마 일사 차양과 전통 창살(전통 문양 대칭군)의 EN ISO 10077-1 열물리·채광 트레이드오프를 단일 폐루프(Closed-Loop)로 결합하고, 실물 축척 SVG·다중 레이어 DXF·접착제 없는 전통 결구(주먹장·반턱맞춤) 3D 프린팅 STL 패키지까지 생성하는 파라메트릭 건축물리 엔진입니다.**

**ChanssalOpt (Parametric-Hanok)** is a closed-loop computational building-physics and fabrication CAD engine inspired by **Hyeeumwonji (혜음원지)**—a Goryeo Dynasty royal temporary palace in Paju, Korea. It couples macro-scale annual hourly solar eaves optimization with micro-scale traditional Korean window lattice (*Changsal*) symmetry generation, EN ISO 10077-1 thermal-bridge physics, infiltration (`ACH50`) sensitivity analysis, true-millimeter 2D CAD export, and adhesive-free modular 3D-printable STL generation.

- **Engineering & Audit Blueprint / 공학 설계서:** [`IMPLEMENTATION_PLAN.md`](./IMPLEMENTATION_PLAN.md)
- **License / 라이선스:** [MIT License](./LICENSE)

---

## 1. Demo Preview / 실행 데모 미리보기

### Interactive Streamlit Cockpit (`4-Zone` Workflow & Real-Time `2.5D` Solar Projection)
![ChanssalOpt Dashboard Demo](./docs/assets/demo_dashboard.gif)

| `2.5D` Indoor Sunlight & Changsal Shadow View (`Tab 1`) | `2D` Precision SVG Elevation & Eaves Cross-Section (`Tab 2`) |
| :---: | :---: |
| ![2.5D Indoor Sunlight & Changsal Shadow](./docs/assets/cockpit_25d_shadow.png) | ![2D Precision SVG Elevation & Eaves Section](./docs/assets/elevation_eaves_2d.png) |

### Fabrication Outputs: Multi-Layer DXF (LibreCAD) & Modular Jumeokjang STL (Open3D)
![ChanssalOpt CAD & 3D Joinery Preview](./docs/assets/cad_3d_preview.png)

---

## 2. System Architecture / 시스템 아키텍처

**Pure Generator, Thin UI** 원칙에 따라 모든 태양 천문학·기하학·열물리·최적화·CAD/STL 생성 엔진은 Streamlit 의존성 없이 [`src/parametric_hanok/`](./src/parametric_hanok)에 분리되어 있으며, [`app.py`](./app.py)는 `@st.cache_data`와 `@st.fragment`로 연산을 격리한 경량 대시보드 역할만 수행합니다.

```mermaid
flowchart TD
    IN["Input Parameters (Site, Azimuth, Window, Glazing, ACH50)"] --> SE["sun_eaves.py: pvlib NREL SPA + Ineichen Clear-Sky, VSA + 3D Side-Spilling, Powell Eaves Optimizer"]
    SE -->|"Hourly Shading Factor S(t) & Seasonal Irradiance"| TP["thermal_pareto.py: EN ISO 10077-1 Uw (l_g * psi), Coupled Q_net, Hybrid Pareto & DE, ACH50 Sensitivity"]
    LS["lattice_symmetry.py: 11 Traditional Changsal Patterns (pmm, cmm, p4m, p6m), Edge Dedup, Frame Clip, unary_union"] -->|"Exact A_f, A_g, Boundary Perimeter l_g, wood_polygon"| TP
    LS -->|"Verified Polygons & Centerlines"| EXP["exporter.py: True-mm SVG (drawsvg) + 3-Layer DXF R2018 (ezdxf)"]
    LS -->|"Read-only wood_polygon (mm scaled)"| J3D["joinery_3d.py: Bed-Aware Tiling, Jumeokjang Dovetail & Banteok Half-Lap STL .zip"]
    TP --> UI["app.py: 4-Zone Cockpit & 2.5D Room Shadow Projection (@st.cache_data + @st.fragment) & cli.py"]
    EXP --> UI
    J3D --> UI
```

---

## 3. Core Capabilities / 핵심 구현 기능

### 3.1 거시 연간 시간별 VSA 및 3D 유한폭 처마 최적화 ([`sun_eaves.py`](./src/parametric_hanok/sun_eaves.py))
- **2일 동지·하지 닫힌 해의 한계 극복:** 단순 동지·하지 정오 기준 닫힌 해($L_e \approx 0.478\text{ m}$)는 한국의 **8월 열지연(Thermal Lag)** 폭염기 정오에 창호의 `49.5%`를 직사광선에 노출시킵니다. 본 엔진은 `pvlib` NREL SPA + Ineichen 청천 일사 모델로 12개월 대표일(`09:00–15:00` 벤치마크 및 동·서향 오후 피크 반영용 `06:00–18:00` 전일 옵션 `FULL_DAY_HOURS`)의 **3D 유한폭 측면 사선 유입(Side-Spilling)**을 Shapely 폴리곤 교차로 적분해 현실적 주거 한옥 처마($L_e \approx 1.111\text{ m}$, 8월 15일 정오 노출 **`0.8%`**)를 도출합니다.
- **남반구 계절 자동 반전:** 위도 `lat < 0`인 경우 냉방기(12–3월)·난방기(5–8월)·열지연 기준월(2월)을 자동 반전합니다.
- **2D 지붕 곡률 최적화의 수학적 퇴화 배제:** 단조 하강하는 한옥 물매 단면(`dy/dx <= 0`, `25°–35°`)에서는 그림자 경계가 최외곽 처마 끝점 $(L_e, y_e)$만으로 결정되어 $\partial J / \partial \kappa \equiv 0$ (`0.000 m` 차이)이 성립합니다. 따라서 2D 지붕 배수 곡선과 3D 앙곡·안허리곡은 최적화 변수가 아닌 건축적 참고 형상으로 명확히 구분합니다.

### 3.2 11종 한국 전통 창살 대칭군 & 4단계 계산기하 파이프라인 ([`lattice_symmetry.py`](./src/parametric_hanok/lattice_symmetry.py))
`get_point_group_matrices`는 6대 평면 결정 점군 생성기(`p2`, `p4`, `pmm`, `cmm`, `p4m`, `p6m`)를 모두 제공하며, 실제 목공 결구와 외곽 울거미(프레임) 연결성을 만족하는 한국 전통 창살 11종을 4개 반사 대칭군(`pmm`, `cmm`, `p4m`, `p6m`)으로 정식화했습니다.

> **4-Stage Pipeline:** (1) 3×3 동차 아핀 변환 행렬 전개 → (2) `1e-4 mm` 양자화 기반 중복 선분 제거(레이저 중복 절단 방지) → (3) 울거미 내경 클리핑 및 경계 공선(Collinear) 제거 + T/X 교차점 노딩 후 BFS 연결성 검증(부유 조각 `0`개) → (4) `shapely.unary_union` 불리언 합집합으로 교차점 $w^2$ 이중 면적 제거 및 정확한 $A_f, A_g, l_g$ 추출.

| Pattern Enum | Korean / English Name | CLI Key (`--pattern`) | Wallpaper Group | Traditional Architectural Role (김왕직 2004 등) |
| :--- | :--- | :--- | :---: | :--- |
| `TTI_SAL` | 띠살 · *Tti-sal* | `pmm` | `pmm` | 촘촘한 세로살과 상·중·하 띠 가로살 — 궁궐·주택·사찰 기본 창살 |
| `A_JA_SAL` | 아자살(亞) · *A-ja-sal* | `pmm_aja` | `pmm` | 중앙 사각형 사면에 亞자 살을 연결한 장식 창살 |
| `JEONG_JA_SAL` | 정자살(井) · *Jeong-ja-sal* | `p4m` | `p4m` | 균일 간격 직교 井자 격자(격자살·우물살·만살) — 높은 구조 강성 |
| `BIT_SAL` | 빗살(교살) · *Bit-sal* | `p4m_diag` | `p4m` | 직교살 없는 순수 45°/135° 마름모 대각 격자 — 사찰 대웅전 등 |
| `GYEOKJA_BIT_SAL` | 격자빗살 · *Gyeokja-bit-sal* | `p4m_grid_diag` | `p4m` | 정자살(90°)과 45°/135° 빗살을 결합한 복합 격자교살 |
| `YONG_JA_SAL` | 용자살(用) · *Yong-ja-sal* | `cmm` *(compat)* | `pmm` | 성긴 직교 살대로 채광량을 극대화한 덧창 안쪽 영창(映窓)용 창살 |
| `WAN_JA_SAL` | 완자살 · *Wan-ja-sal* | `p4` *(compat)* | `p4m` | 사각형 네 귀를 다른 사각형 변에 물린 연귀짜임 겹사각형 창살 |
| `GWIGAP_SAL` | 귀갑살 · *Gwigap-sal* | `p6m` | `p6m` | 거북 등 정육각 벌집 격자 — 높은 $l_g$ 둘레 길이, 영창·장지문용 |
| `SUTDAE_SAL` | 숫대살(줏대살) · *Sutdae-sal* | `cmm_sutdae` | `cmm` | 산가지(算木)를 엮어 놓은 교차 직조 격자 |
| `SOSEUL_TRI_SAL` | 세모솟을빗살 · *Semo-soseul-bit-sal* | `p6m_soseul_tri` | `p6m` | 30°/150° 빗살 교차점을 수직살이 관통하는 정삼각 격자 |
| `SOSEUL_HEX_SAL` | 육모솟을빗살 · *Yukmo-soseul-bit-sal* | `p6m_soseul_hex` | `p6m` | 30°/150° 빗살 변의 중점을 수직살이 지나는 삼육각 격자 |

*(호환성 주: `YONG_JA_SAL`과 `WAN_JA_SAL`은 기존 CLI 키 `"cmm"`, `"p4"`를 유지하면서 `.wallpaper_group` 프로퍼티는 실제 기하 대칭군인 `"pmm"`, `"p4m"`을 반환합니다.)*

### 3.3 EN ISO 10077-1 열교 결합·단열 역전·파레토·침기 민감도 ([`thermal_pareto.py`](./src/parametric_hanok/thermal_pareto.py))
$$U_w = \frac{A_g U_g + A_f U_f + l_g \psi}{A_g + A_f}, \qquad Q_{\text{net}} = 24\,\Delta T\,U_w - w_{\text{heat}}\,\frac{A_g}{A_{\text{tot}}}\,\text{SHGC}\,I_{\text{heat,day}} + w_{\text{cool}}\,\frac{A_g}{A_{\text{tot}}}\,\text{SHGC}\,I_{\text{cool,day}}$$

- **3종 창호 프리셋과 단열 역전(Thermal Inversion):**
  1. **전통 1겹 한지 (`HANJI_1PLY`):** $U_f=2.82 < U_g=5.77\text{ W/(m}^2\cdot\text{K)}$, $\psi=0.00$, $\text{SHGC}=0.29$, $\text{VLT}=0.50$ (소나무 창살이 한지보다 단열 유리)
  2. **전통 2겹 한지 이중창 (`HANJI_2PLY`, 20 mm 공기층):** $U_f=2.82 \approx U_g=2.83$, $\psi=0.02$, $\text{SHGC}=0.22$, $\text{VLT}=0.35$ (단열 중립)
  3. **신한옥 로이 복층 시스템창 (`SHIN_HANOK_LOWE`):** $U_g=1.10 < U_f=2.82$, $\psi=0.04$, $\text{SHGC}=0.56$, $\text{VLT}=0.72$, KS F 2292 1등급 기밀 전제 (**단열 역전**: 유리가 목재보다 우수하며, $l_g \cdot \psi$가 문양별 $U_w$를 분화시킴)
- **선형 Bang-Bang 및 `SLSQP` 침묵 실패 제거:** 정수 분할 수 $(n_x, n_y)$와 구조 강성 범위 내 살대 폭 $w \in [12, 32]\text{ mm}$를 조합해 비지배 파레토 프런트(`coupled_net_load` 및 `u_w` 모드)를 탐색하고, `scipy.optimize.differential_evolution(..., integrality=[True, True, False])` 혼합정수 솔버(`solve_mixed_integer_de`)로 최적해(★)를 산출합니다.
- **침기(`ACH50`) 민감도 분석:** KIEAE 신한옥 16동 26실 블로어도어 실측 범위(`ACH50 = 8.42–78.38 h⁻¹`)를 반영해 $Q_{\text{inf}} = 0.33 \cdot V_{\text{room}} \cdot (\text{ACH50}/20) \cdot \Delta T$ 침기 열손실을 전도 손실과 나란히 비교합니다.

### 3.4 실물 축척 2D CAD & 접착제 없는 전통 결구 3D 프린팅 ([`exporter.py`](./src/parametric_hanok/exporter.py), [`joinery_3d.py`](./src/parametric_hanok/joinery_3d.py))
- **True-mm SVG (`drawsvg`):** `ezdxf` `SVGBackend`의 정수 좌표 압축 없이 실제 `mm` 단위 `viewBox`와 레이저커팅용 헤어라인 모드(`0.1 mm`, `#FF0000`, `fill="none"`)를 출력합니다.
- **Multi-Layer DXF R2018 (`ezdxf`):** `$INSUNITS = 4` (mm) 기준으로 `FRAME`, `LATTICE_CUT`, `CENTERLINE` 3개 레이어를 분리합니다.
- **모듈형 전통 결구 3D STL (`joinery_3d.py`):** 180×180 mm 소형 FDM 베드(A1 Mini 등)에서도 전체 창살을 분할 출력해 접착제 없이 조립하도록 주먹장(`sliding_dovetail`, 0° 오버행 무서포트)과 반턱+주먹장 Z-잠금(`halflap_dovetail`, 대칭 3단 슬랩 압출로 다중 타일 중간 셀까지 양의 Z-클리어런스 보장)을 생성하고 `assembly_manifest.json`과 함께 `.zip`으로 묶어줍니다.

### 3.5 4-Zone 콕핏 대시보드 & 2.5D 실내 채광·그림자 투영 ([`app.py`](./app.py))
- **Zone A (좌측 사이드바):** 대지·절기·태양 시각(`08:00–16:00`), 창호/창살 기본 설정, 목표 $U_w$·채광률 제약 기반 자동 최적화 탐색 폼(`st.form`).
- **Zone B (상단 KPI 텔레메트리):** 유효 채광률(Eff. VLT), ISO 10077-1 $U_w$, 창 크기·비례, 실시간 태양 고도·직사광 차폐율을 상시 표시합니다.
- **Zone C (중앙 4개 탭 뷰포트):** (1) **2.5D 실내 채광·그림자 투영**(`go.Mesh3d` 한옥 공간 + 아핀 변환으로 투영된 창살 바닥 그림자 + `aspectmode="data"`), (2) 2D 입면도 SVG & 처마 단면·월별 일사량, (3) 다중 문양 파레토 프런트 & `ACH50` 침기 분석, (4) SVG/DXF/3D STL 내보내기.
- **Zone D (세부 튜닝 서랍):** `nx`/`ny`/`bar_w`/창살 깊이, 창호·기밀 프리셋, 수동 처마 오버라이드 및 일사 가중치를 `st.expander`로 분리했습니다.

---

## 4. Quick Start & Reproducibility / 설치 및 실행 방법

### 4.1 클린 환경 설치 (`Python >= 3.11`)

```bash
git clone https://github.com/Enochmia/ChanssalOpt.git
cd ChanssalOpt

python -m venv .venv
# Linux / macOS: source .venv/bin/activate
# Windows (PowerShell): .venv\Scripts\Activate.ps1

# 전체 기능 설치 (코어 + CAD + Streamlit UI + 3D 프린팅 STL + pytest)
pip install --upgrade pip
pip install -e ".[all]"

# 또는 requirements.txt 일괄 설치:
# pip install -r requirements.txt

# 3D STL 생성(trimesh/manifold3d) 제외 경량 설치:
# pip install -e ".[cad,ui,dev]"
```

### 4.2 실행 커맨드 (One-Command Verification)

```bash
# 1. 인터랙티브 Streamlit 대시보드 실행 (로컬 웹 앱)
streamlit run app.py

# 2. 정량 벤치마크 보고서 출력 및 6대 핵심 패턴 SVG/DXF 일괄 생성
python -m parametric_hanok benchmark --export-dir ./out_cad

# 3. 180x180 mm 3D 프린터 베드용 귀갑살(p6m) 모듈형 주먹장 STL 패키지 생성
python -m parametric_hanok print3d --pattern p6m --scale 0.25 --mode sliding_dovetail --out ./out_stl.zip

# 4. 전체 자동화 테스트 스위트 실행 (Python 3.11 / 3.12 기준 65 passed)
pytest -v
```

---

## 5. Quantitative Benchmark Results / 정량 벤치마크 실측 결과

`python -m parametric_hanok benchmark` 실제 실행 결과(서울 `37.5665°N, 126.9780°E`, `09:00–15:00` 기준선)입니다.

### 5.1 거시 처마 최적화: 2일 동지·하지 기준선 vs. 연간 VSA + 3D 유한폭 최적화
*(2.0 m × 1.6 m 남향 창호, `y_sill=0.4 m`, `y_head=2.0 m`, `side_ext=0.3 m`)*

| Design | Projection $L_e$ (m) | Clearance $g$ (m) | Aug 15 Noon Unshaded (%) | Winter Mean Unshaded (%) | Objective $J$ |
| :--- | ---: | ---: | ---: | ---: | ---: |
| 2-Day Solstice Baseline | 0.478 | 0.300 | 49.5% | 98.9% | -8942.8 |
| **Annual VSA/3D Optimal** | **1.111** | **0.722** | **0.8%** | **98.0%** | **-9738.4** |

### 5.2 EN ISO 10077-1 선형 열교($l_g \cdot \psi$)에 의한 문양별 열관류율 분화
*(1.0 m × 1.5 m 창호, 울거미 40 mm, **동일 목재 면적비 35.0%** 보정, 신한옥 로이 복층유리 기준)*

| Pattern | Wallpaper Group | Bar $w$ (mm) | Glazing Holes | Perimeter $l_g$ (m) | Area-Only $U_w$ | ISO 10077-1 $U_w$ | Bridge $+\Delta U$ |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `pmm` (띠살 4×6) | `pmm` | 17.4 | 72 | 40.23 | 1.702 | 2.775 | +1.073 |
| `p4m` (정자살 4×6) | `p4m` | 40.1 | 24 | 19.35 | 1.702 | **2.218** | +0.516 |
| `p4m_diag` (45° 빗살 4×6) | `p4m` | 22.4 | 58 | 31.41 | 1.702 | 2.540 | +0.838 |
| `p6m` (귀갑살 8×6) | `p6m` | 16.1 | 128 | **42.15** | 1.702 | **2.826** | **+1.124** |

### 5.3 침기(`ACH50`) 민감도 vs. 창호 전도 열손실
*(서울 1월 표준 한옥 침실 $31.1\text{ m}^3$, $\Delta T = 22.4\text{ K}$, 창호 면적 $3.0\text{ m}^2$, $U_w = 4.177\text{ W/(m}^2\cdot\text{K)}$)*

| $\text{ACH50}$ ($\text{h}^{-1}$) | Natural ACH | Conductive Loss (W) | Infiltration Loss (W) | Inf / Cond Ratio |
| ---: | ---: | ---: | ---: | ---: |
| 1.0 *(KS F 2292 1등급)* | 0.05 | 280.7 | 11.5 | 0.04x |
| 10.0 | 0.50 | 280.7 | 114.9 | 0.41x |
| 25.0 | 1.25 | 280.7 | **287.4** | **1.02x** |
| 45.0 | 2.25 | 280.7 | **517.3** | **1.84x** |

### 5.4 CAD 일괄 내보내기 및 3D 프린팅 STL 검증 결과
*(Verified on Windows Python 3.11.18: `pytest -v` -> `65 passed, 22 warnings in 46.41s`)*

1. **`benchmark --export-dir ./out_cad` (6 Core Wallpaper Patterns, 12 SVG/DXF Files)**

| Pattern | Exported SVG & DXF | Single-Polygon Connected (`connected`) | Thermal Bridge Perimeter ($l_g$) |
| :--- | :--- | :---: | ---: |
| `pmm` | `chanssal_pmm.svg`, `chanssal_pmm.dxf` | `True` | `40.09 m` |
| `cmm_sutdae` | `chanssal_cmm_sutdae.svg`, `chanssal_cmm_sutdae.dxf` | `True` | `54.92 m` |
| `p4m` | `chanssal_p4m.svg`, `chanssal_p4m.dxf` | `True` | `21.03 m` |
| `p4m_diag` | `chanssal_p4m_diag.svg`, `chanssal_p4m_diag.dxf` | `True` | `32.39 m` |
| `p4` | `chanssal_p4.svg`, `chanssal_p4.dxf` | `True` | `78.64 m` |
| `p6m` | `chanssal_p6m.svg`, `chanssal_p6m.dxf` | `True` | `24.27 m` |

2. **`print3d --pattern p6m --scale 0.25 --out ./out_stl.zip`**
   - Output: `Exported 6 modular STL tiles (3x2 grid, mode=sliding_dovetail, all_watertight=True) to out_stl.zip`

---

## 6. Repository Structure & Implementation Scope / 저장소 구조 및 구현 경계

```text
ChanssalOpt/
├── app.py                              # Thin Streamlit dashboard (@st.cache_data, @st.fragment, st.form)
├── pyproject.toml                      # Build metadata, core & optional extras ([cad,ui,print3d,dev,all])
├── requirements.txt                    # Pip / Streamlit Cloud runtime requirements
├── IMPLEMENTATION_PLAN.md              # Audit-revised architectural & physics blueprint
├── LICENSE                             # MIT License
├── .github/workflows/ci.yml            # GitHub Actions CI (Python 3.11 & 3.12 pytest + benchmark)
├── src/parametric_hanok/
│   ├── sun_eaves.py                    # Macro annual VSA, 3D finite-width shading & Powell eaves optimizer
│   ├── lattice_symmetry.py             # 11 Changsal patterns, edge dedup, clipping, BFS connectivity, unary_union
│   ├── thermal_pareto.py               # EN ISO 10077-1 Uw, coupled Q_net Pareto, DE solver & ACH50 sensitivity
│   ├── exporter.py                     # True-mm drawsvg SVG & 3-layer ezdxf DXF R2018 exporter
│   ├── joinery_3d.py                   # Bed-aware tiling, Jumeokjang/Banteok 3D STL .zip & assembly manifest
│   └── cli.py                          # `benchmark` and `print3d` CLI subcommands
└── tests/                              # 65 automated unit & integration tests (pytest)
```

### 구현 범위 구분 (Implementation Scope Boundary)
- **직접 설계 및 구현한 핵심 모듈 (`Directly Implemented`):**
  - [`sun_eaves.py`](./src/parametric_hanok/sun_eaves.py): VSA·3D 유한폭 처마 음영 투영 교차 모델, 연간/전일 냉난방 일사 적분 목적함수, 남반구 계절 반전 및 다중 시작점 Bounded Powell 최적화, 2일 동지·하지 닫힌 해 기준선.
  - [`lattice_symmetry.py`](./src/parametric_hanok/lattice_symmetry.py): 11종 한국 전통 창살 기본영역·아핀 전개, 양자화 중복선 제거, 울거미 공선 제거·클리핑, T/X 교차점 노딩 BFS 연결성 검증, `unary_union` 기반 $A_f, A_g, l_g$ 추출.
  - [`thermal_pareto.py`](./src/parametric_hanok/thermal_pareto.py): EN ISO 10077-1 $l_g \cdot \psi$ 계산, 3종 창호 단열 역전 프리셋, 처마 연동 일일 순열부하 $Q_{\text{net}}$ 목적함수, 이산–연속 비지배 파레토 프런트 및 `integrality` 기반 혼합정수 DE 최적화, `ACH50` 침기 민감도 엔진.
  - [`exporter.py`](./src/parametric_hanok/exporter.py) & [`joinery_3d.py`](./src/parametric_hanok/joinery_3d.py): 실물 축척 SVG/3레이어 DXF 변환기, 베드 규격 기반 타일 분할, 공용 연결 리브, 주먹장·대칭 3단 반턱 Z-클리어런스 매니폴드 STL 패키지.
- **외부 오픈소스 라이브러리 위임 영역 (`Delegated Libraries`):**
  - NREL SPA 태양 위치 및 Ineichen 청천 일사량(`pvlib`), 2D 폴리곤 불리언 연산(`Shapely`), 수치 최적화 프리미티브(`SciPy`), SVG/DXF 직렬화 백엔드(`drawsvg`, `ezdxf`), 3D 삼각분할 및 매니폴드 불리언(`trimesh`, `mapbox-earcut`, `manifold3d`), 인터랙티브 시각화 및 웹 UI(`Plotly`, `Streamlit`).

---

## 7. Prior-Art Differentiation / 선행 오픈소스 대비 차별점

| Prior Art | License | Scope & Strength | How `ChanssalOpt` Differs |
| :--- | :---: | :--- | :--- |
| `evoluteur/kumiko-maker` | MIT | Pure-JS Japanese Kumiko SVG/PNG lattice & wood length calculator | Formalizes **Korean *Changsal*** symmetry groups, computes exact boolean $l_g$ perimeter, couples into EN ISO 10077-1 thermal physics, and exports layered DXF + modular STL. |
| `majjacz/kumiko-designer` | Unlicense | React/TS Kumiko strip/notch tracking & CNC SVG layout | Integrates macro solar eaves shading and multi-objective thermal–daylight Pareto optimization alongside fabrication CAD/3D joinery. |
| `idfkit/idfkit-shoebox` | MIT | EnergyPlus WASM overhang & WWR box simulator | Targets traditional Korean Hanok eaves & *Changsal* geometries with lightweight analytical/CAD turnaround in Python. |
| `midagedev/cheoma` | — | Three.js procedural Joseon village & courtyard massing | Focuses on 3D urban/village massing; `ChanssalOpt` delivers window-level building physics, CAD cut paths, and 3D-printable joinery. |
| `EURAC-EEBgroup/pyBuildingEnergy` | BSD-3-Clause | Generalized ISO 52016-1 building energy simulation engine | Reference whole-building energy engine without parametric traditional lattice design or CAD/STL fabrication synthesis. |

---

## 8. Modeling Assumptions & Limitations / 모델링 전제 및 한계

1. **청천 일사 모델 (Clear-Sky Ineichen):** 실제 기상년(TMY/EPW)의 장마철 운량·미세먼지 산란 대신 12개월 대표일 청천 모델을 사용합니다.
2. **직달광 중심 처마 적분 & 평면 처마 근사:** 천공 확산일사(`poa_diffuse`)와 마당 지면 반사광은 처마 최적화 목적함수에서 제외되며, 3D 앙곡(들림)·안허리곡은 평면 투영 계산이 아닌 개념 안내로 다룹니다.
3. **기밀 시공 전제 (KS F 2292 1등급):** 창살 패턴별 $U_w$ 최적화는 기밀이 확보된 창틀을 전제하며, 전통 창호의 실제 틈새 누기 영향은 View 4 `ACH50` 슬라이더로 별도 정량화합니다.
4. **전통 1겹 한지의 선형 열교 계수($\psi=0.00$):** ISO 10077-1 단순화 규정에 따라 단일 투광체(1겹 한지)에서는 $\psi=0$으로 두므로, 1겹 한지 선택 시 문양별 $U_w$ 차이는 순수 $A_f/A_g$ 면적비에서만 발생하고 $l_g\cdot\psi$ 분화는 2겹 한지·로이 복층유리에서 나타납니다.
5. **3D 프린팅 분할 타일 이음 리브:** 다중 타일 분할 출력 시 주먹장 체결 강도를 위해 이음매마다 최소 폭 `10 mm` 연결 리브가 추가되므로, 소형 축척(예: `1:4`) 모형에서는 원형 창살보다 이음부 두께가 도드라질 수 있습니다.

---

## 9. Standards & Academic References / 표준 규격 및 학술 참고문헌

1. **EN ISO 10077-1:** *Thermal performance of windows, doors and shutters — Calculation of thermal transmittance* ($U_w$, glazing-bar linear thermal bridge $l_g\psi$, $R_{si} = 0.13$, $R_{se} = 0.04\text{ m}^2\cdot\text{K/W}$).
2. **UK BRE BR 443:** *Conventions for U-value calculations* (softwood timber thermal conductivity $\lambda = 0.13\text{ W/(m}\cdot\text{K)}$).
3. **MDPI *Buildings* (2024):** Quantitative survey of ~50 traditional Hanok roofs & eaves projections (mean $2{,}577\text{ mm}$, inner angle mean $28^\circ$, *mulmae* pitch $25^\circ\text{–}35^\circ$, avg. $29^\circ$).
4. **AURI (건축공간연구원):** *한스타일 개발을 통한 한옥모델 개발* — Modern Shin-Hanok eaves projection guidelines ($\le 1{,}200\text{ mm}$).
5. **MDPI *Sustainability* (2018) & *BioResources* (2018):** Traditional Hanok fenestration thermal transmittance benchmarks ($U = 4.177\text{–}5.879\text{ W/(m}^2\cdot\text{K)}$, $\text{SHGC} = 0.29$) and architectural energy baselines.
6. **KIEAE Journal (한국생태환경건축학회):** Blower-door airtightness measurements of 16 Shin-Hanok houses / 26 bedrooms ($\text{ACH50} = 8.42\text{–}78.38\text{ h}^{-1}$, 81% ASHRAE 119 Class I–J).
7. **안은영·김재원 (2012):** *한옥 창호 격자 구조의 전산해석을 통한 한옥 에너지 효율 향상 방안* (CFD convective heat loss vs. lattice aspect ratio & depth).
8. **이순지·김유신·최안섭 (2008):** *전통 한지 창호의 주광 확산 및 눈부심 저감 성능 실측 평가* (조명·전기설비학회논문지).
9. **김왕직 (2004):** 『알기쉬운 한국건축 용어사전』, 도서출판 동녘, p. 219 (한국 전통 창호·살창 11종 명칭·개폐방식·용도 분류 기준).

---

## 10. License & Third-Party Notices / 라이선스 및 서드파티 고지

This repository is licensed under the **MIT License** ([`LICENSE`](./LICENSE)).

All external dependencies use permissive or weak-copyleft licenses without bundling GPL/AGPL or non-commercial code. Explicitly excluded packages: `pysolar` (`GPL-3.0`), `ladybug-*` / `honeybee` (`AGPL-3.0`/`GPL-3.0`), `phyver/create_symmetry` (`GPL-3.0`), `pymeshlab` / `CGAL` / `bpy` (`GPL-3.0`), `triangle` (non-commercial), and `svgwrite` (inactive since 2022-07).

| Package | License | Attribution / Redistribution Notice |
| :--- | :--- | :--- |
| `pvlib`, `Shapely`, `NumPy`, `SciPy`, `pandas` | **BSD-3-Clause** | Upstream copyright notices and warranty disclaimers apply. Per the BSD-3-Clause non-endorsement clause, upstream project/contributor names are not used to endorse derived products without prior written permission. |
| `GEOS` *(via `Shapely` wheels)* | **LGPL-2.1** | `Shapely` dynamically links against **GEOS** (LGPL-2.1). If redistributing compiled/bundled binaries, retain GEOS LGPL-2.1 notices and relinking compatibility. |
| `Streamlit`, `manifold3d` *(optional)* | **Apache-2.0** | Upstream copyright and `NOTICE` attributions apply upon redistribution (no copyleft propagation). |
| `mapbox-earcut` *(optional)* | **ISC** | Permissive ISC License (MIT-compatible); upstream copyright and permission notices apply. |
| `drawsvg`, `ezdxf`, `Plotly`, `pytest`, `trimesh` *(optional)* | **MIT** | Upstream MIT copyright and permission notices apply. |
