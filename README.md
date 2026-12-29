# 1,000 kg/day PEM Green Hydrogen & 350-Bar Compression Plant - Ontario Techno-Economic Model

**Author:** Leon Gagarin - Chemical Engineering, University of Toronto  
**Tools:** Aspen Plus V14 (`PENG-ROB`) · Microsoft Excel (20-Yr DCF) · Python (`NumPy`, `Pandas`, `Matplotlib`)

An end-to-end simulated process design, equipment sizing, Levelized Cost of Hydrogen (LCOH) financial model, and 8,760-hour Ontario IESO grid-usage optimizer for a heavy-duty transit green hydrogen refueling depot (~25–30 fuel-cell buses/day).

![Ontario IESO Hourly Dispatch Optimization](ieso_dispatch_optimization.png)

---

## Executive Summary & Key Findings

| Metric | Result | Engineering / Economic Significance |
| :--- | :--- | :--- |
| **Plant Scale & Mass Closure** | **1,000 kg/day H₂** (`2.25 MW` PEM stack; `0.0000%` closure error) | Steady-state `41.67 kg/hr` H₂ (`41.6662 kg/hr` in Aspen V14) delivered dry at `350 bar` |
| **Total Specific Energy (`SEC_tot`)** | **55.77 kWh/kg H₂** (`2,324 kW` total at `20 bar` baseline) | `54.0 kWh/kg` PEM stack DC + `1.77 kWh/kg` feed pump & 3-stage compression |
| **316SS Intercooler Optimum** | **35 °C** (`8.95 m²`, `$31,339` CAPEX, `$48,908/yr` total) | Balances 316SS HX CAPEX vs. compressor OPEX; `40 °C` is within `+$164/yr` (`+0.34%`) and flips optimal below `$0.052/kWh` |
| **API 618 Safety Screening** | **3-Stage Limit Flagged (`172.7 °C` @ 20 bar; `147.8 °C` @ 32.5 bar)** | Exceeds `150 °C` H₂ limit at 20 bar (`+2.2 °C` margin at 32.5 bar); motivates follow-up study: `30 bar` + `35 °C` IC (`~145 °C` est.) vs. 4-stage train (`~136 °C` est.) |
| **608 kW Waste-Heat Recovery** | **-$0.52/kg H₂** net credit at `$0.08/kWh` (`-$0.77/kg` at `$0.03/kWh`) | Industrial heat pump (`COP = 3.5`, `85%` capture) converts `75 °C` stack heat to `724 kW_th` @ `110 °C` |
| **Ontario Static LCOH (`8,000 hrs/yr`)** | **$3.16/kg** (Nuclear Surplus) · **$6.20/kg** (Industrial) · **$9.84/kg** (Peak) | Verified via full 20-year DCF (`NPV = $0.00`, `IRR = 8.0%` real WACC) |
| **IESO Smart Hourly Dispatch** | **$4.63/kg H₂** (`75.2%` CF, shut off `> $0.0925/kWh`) | Cuts Net LCOH by **-$0.77/kg (-14.2%)** in comparison to running 24/7 (`$5.39/kg`) with zero added hardware |

---

## Repository Contents

| File | Description |
| :--- | :--- |
| `Green_H2_Design_Brief_Leon_Gagarin.pdf` | 2-page technical design brief summarizing the Aspen flowsheet, 316SS cooler sizing, API 618 screening, 20-year DCF LCOH model, and Ontario IESO dispatch results. |
| `Green_H2_PEM_Plant.apw` | Converged Aspen Plus V14 process simulation (`PENG-ROB`) containing the PEM electrolysis flowsheet, 3-stage 350-bar compression train, `S-PRESS` (12-case) sweep, and `S-TEMP` (49-case) sensitivity grid. |
| `Green_H2_Plant_Model_GagarinL_Final.xlsx` | Complete live Excel workbook (`Design Basis & MEB`, `Opt_Studies`, `Equipment_Sizing`, `LCOH_Economics`) with 670 formulas, 2D sensitivity heatmap, 20-year DCF proof, and 6 charts. |
| `ieso_h2_dispatch.py` | 8,760-hour Ontario IESO dispatch & LCOH optimizer using official IESO settlement bounds (`[-$0.10, +$2.00/kWh]`) and a `--csv` loader for historical hourly price datasets. |
| `ieso_dispatch_optimization.png` | 2-panel portfolio figure: (A) Net LCOH vs. Capacity Factor U-curve (heat pump ON vs. OFF) and (B) sorted Ontario price duration curve showing curtailed peak hours. |
| `ieso_dispatch_results.csv` | Full 95-point shut-off ceiling sweep output (`$0.025/kWh` to `$2.00/kWh`). |
| `requirements.txt` | Python dependencies (`numpy`, `pandas`, `matplotlib`). |

---

## Technical Architecture

### 1. Aspen Plus V14 Process Simulation (`PENG-ROB`)
* **Flowsheet Scope:** Deionized water feed pumping (`1 → 20 bar`), stoichiometric PEM water electrolysis (`75 °C`, `20%` single-pass conversion), membrane separation (`S6-WETO2` anode vs. `S5-WETH2` cathode), vapor-liquid knockout drying, and 3-stage equal-ratio intercooled compression to `350 bar` (`75%` isentropic, `95%` mechanical efficiency).
* **Parametric Studies Converged:**
  * **`S-PRESS` (12 cases, 5.0–32.5 bar):** Maps compressor shaft work, stage discharge temperatures, and total `SEC` across PEM stack pressures.
  * **`S-TEMP` (49-case 7×7 grid, 30–60 °C):** Sweeps intercooler outlet temperatures (`B9-COOL1` & `B-COOL2`) to quantify the trade-off between compression power and exchanger duty.

### 2. Equipment Sizing & API 618 Safety (`Equipment_Sizing` Tab)
* Sizes Type **316 Stainless Steel** high-pressure shell-and-tube coolers (`B9-COOL1`, `B-COOL2`, `B-COOL3`) via counter-current **LMTD** (`A = Q / (U · ΔT_LM)`, `U = 150 W/(m²·K)`, `25 → 35 °C` cooling-tower water) and calculates required cooling-water flow (`93.7 L/min` at `35 °C`).
* Screens every `S-PRESS` operating point against the **API 618 `150 °C` reciprocating hydrogen compressor discharge limit** and a conservative `145 °C` target, proving a 3-stage train at `20 bar` (`172.7 °C`) is thermally infeasible and motivating a second study between a `30 bar` stack with `35 °C` intercooling (`~145 °C` est.) or a 4-stage compression train (`r = 2.045`, `~136 °C` est.).

### 3. Techno-Economic LCOH & 608 kW Heat Pump (`LCOH_Economics` Tab)
* **Financial Basis:** `$5.00M` Base CAPEX (`$4.50M` electrolyzer + BoP @ `$2,000/kW`, `$470k` 350-bar compressor/storage skid, `$31.3k` optimal 316SS coolers), **8.0% real WACC**, 20-year lifetime (`CRF = 0.1019`), `4.5%` Fixed O&M + Year-10 stack replacement reserve, and `$0.05/kg` DI water.
* **Ontario Tariff Scenarios (`8,000 hrs/yr`, `333.3 tonnes H₂/yr`):**
  * **Surplus Nuclear (`$0.03/kWh`):** `$3.93/kg` Gross → **`$3.16/kg` Net** *(beats grey H₂ at `$2.50–$3.50/kg`)*
  * **Industrial Baseline (`$0.08/kWh`):** `$6.71/kg` Gross → **`$6.20/kg` Net** *(heavy-duty transit diesel parity)*
  * **Peak Grid (`$0.14/kWh`):** `$10.06/kg` Gross → **`$9.84/kg` Net** *(uneconomic)*
* **2D Sensitivity Heatmap:** Demonstrates the CAPEX-utilization trade-off, running `8,000 hrs/yr` at `$0.05/kWh` (`$4.37/kg`) outperforms running `4,000 hrs/yr` at `$0.02/kWh` (`$4.88/kg`) because halving runtime doubles fixed CAPEX/kg.

### 4. Ontario IESO Hourly Dispatch Optimizer (`ieso_h2_dispatch.py`)
* Simulates 8,760 hourly prices bounded by official **IESO Market Renewal** limits (`-$0.10/kWh` floor to `+$2.00/kWh` MMCP cap, including heavy-tailed scarcity spikes) and sweeps 95 different shut-off thresholds.
* **Result:** Automatically shutting off the priciest `24.8%` of hours (`> $0.0925/kWh`) cuts average paid electricity from `$0.0701` to **`$0.0460/kWh`** and reduces Net LCOH from `$5.39/kg` to **`$4.63/kg H₂`** with `274.4 tonnes/yr` produced.

---

## Quick Start (Reproduce the Python Optimization)

```bash
# 1. Clone the repository
git clone https://github.com/Leongagarin/green-h2-pem-ontario-lcoh.git
cd green-h2-pem-ontario-lcoh

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run the default 8,760-hour Ontario IESO optimization
python ieso_h2_dispatch.py

# Optional: Disable the 608 kW heat-pump credit
python ieso_h2_dispatch.py --no-hp

# Optional: Run on your own historical IESO hourly CSV (auto-converts $/MWh -> $/kWh)
python ieso_h2_dispatch.py --csv path/to/ieso_hourly_prices.csv
```
