"""
Ontario IESO Hourly Dispatch & LCOH Optimizer
1,000 kg/day PEM Green Hydrogen & 350-Bar Compression Plant
Author: Leon Gagarin (University of Toronto - Chemical Engineering)

Synced with: Green_H2_Plant_Model_GagarinL_Final.xlsx (Aspen Plus V14, Peng-Robinson EOS)

Usage:
    python ieso_h2_dispatch.py                  # Run with calibrated 8,760-hr Ontario IESO profile
    python ieso_h2_dispatch.py --csv prices.csv # Run on your own historical IESO hourly CSV
    python ieso_h2_dispatch.py --no-hp          # Run with 608 kW heat-pump recovery turned OFF
"""

import argparse
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

# ==============================================================================
# 1. PLANT & FINANCIAL CONSTANTS (Matched to Green_H2_Plant_Model_GagarinL_Final.xlsx)
# ==============================================================================
H2_HOURLY_KG   = 1000.0 / 24.0           # 41.6667 kg/hr H2 output (Aspen V14: 41.6662 kg/hr)
SEC_TOT        = 55.7658732              # kWh/kg H2 (20 bar Aspen S-PRESS: stack + comp + pump)
POWER_PLANT_KW = H2_HOURLY_KG * SEC_TOT  # 2,323.58 kW total electrical draw
BASE_CAPEX     = 5_001_338.58            # CAD ($4.50M elec + $470k comp + $31.3k optimal 316SS HX)

WACC           = 0.08                    # 8.0% real discount rate (WACC)
LIFE_YRS       = 20                      # 20-year plant economic life
CRF            = (WACC * (1 + WACC) ** LIFE_YRS) / ((1 + WACC) ** LIFE_YRS - 1)  # 0.101852
FIXED_OM_PCT   = 0.045                   # 4.5% of base CAPEX/yr (O&M + Yr-10 stack reserve)
BASE_FIXED_YR  = BASE_CAPEX * (CRF + FIXED_OM_PCT)  # $734,457.62/yr paid regardless of runtime
WATER_PER_KG   = 0.05                    # CAD/kg H2 (DI water + polishing)

# 608.33 kW Stack Waste-Heat Pump Constants (Tab 4, Block 1B)
Q_WASTE_KW     = 608.3333333             # kW_th available at 75 C
HP_CAPTURE_EFF = 0.85                    # 85% jacket-heat capture
HP_COP         = 3.5                     # 75 C -> 110 C industrial heat pump COP
Q_IN_HP        = Q_WASTE_KW * HP_CAPTURE_EFF        # 517.08 kW_th captured
W_HP_KW        = Q_IN_HP / (HP_COP - 1.0)           # 206.83 kW_e electric draw
Q_OUT_HP       = Q_IN_HP + W_HP_KW                  # 723.92 kW_th upgraded heat delivered
HEAT_PRICE     = 0.06                               # CAD/kWh_th displaced natural gas / district heat
HP_CAPEX       = Q_OUT_HP * 480.0                   # $347,480 installed heat pump skid
HP_FIXED_YR    = HP_CAPEX * (CRF + 0.02)            # $42,341.21/yr (HP mortgage + 2% O&M)

# Official IESO Market Renewal Settlement Bounds (CAD/kWh)
IESO_FLOOR_CAD_KWH = -0.10               # -$100/MWh settlement floor
IESO_CAP_CAD_KWH   =  2.00               # +$2,000/MWh Maximum Market Clearing Price (MMCP)


# ==============================================================================
# 2. ONTARIO IESO 8,760-HOUR ELECTRICITY PRICE GENERATOR / CSV LOADER
# ==============================================================================
def generate_ontario_ieso_prices(seed: int = 42) -> np.ndarray:
    """
    Generate a calibrated 8,760-hour Ontario industrial electricity price profile (CAD/kWh),
    incorporating diurnal troughs, winter/summer bimodal seasonality, weekday afternoon
    peaks, weather volatility, and heavy-tailed IESO scarcity spikes up to $2.00/kWh.
    """
    rng = np.random.default_rng(seed)
    hours       = np.arange(8760)
    hour_of_day = hours % 24             # 0..23 clock hour
    day_of_year = hours // 24            # 0..364 calendar day
    day_of_week = day_of_year % 7        # 0..4 Mon-Fri, 5..6 Sat-Sun

    # Layer 1: Daily wave (min at 3:00 AM overnight nuclear surplus, max at 3:00 PM)
    diurnal = 0.055 - 0.032 * np.cos(2 * np.pi * (hour_of_day - 3) / 24.0)

    # Layer 2: Bimodal Ontario seasonal wave (winter heating + summer AC peaks)
    seasonal = 0.012 * np.cos(4 * np.pi * (day_of_year - 20) / 365.0)

    # Layer 3: Weekday afternoon peak surcharge (Mon-Fri, 2:00 PM - 7:00 PM)
    is_weekday_peak = (day_of_week < 5) & (hour_of_day >= 14) & (hour_of_day <= 19)
    peak_add = np.where(is_weekday_peak, 0.045, 0.0)

    # Layer 4: Day-to-day weather, wind, and demand volatility
    noise = rng.normal(0.0, 0.015, size=8760)

    # Layer 5a: Moderate grid price spikes (~3% of hours: +$0.08 to +$0.22/kWh)
    mod_spikes = np.where(rng.random(8760) < 0.03, rng.uniform(0.08, 0.22, 8760), 0.0)

    # Layer 5b: Rare high-scarcity / 5CP-style Ontario spikes (~25 hrs/yr: +$0.40 to +$1.50/kWh)
    scarcity_spikes = np.where(
        rng.random(8760) < (25.0 / 8760.0),
        rng.uniform(0.40, 1.50, 8760),
        0.0,
    )

    raw_prices = diurnal + seasonal + peak_add + noise + mod_spikes + scarcity_spikes
    return np.clip(raw_prices, IESO_FLOOR_CAD_KWH, IESO_CAP_CAD_KWH)


def load_prices_from_csv(csv_path: Path) -> np.ndarray:
    """
    Load hourly Ontario prices from a user-supplied CSV file.
    Automatically detects $/MWh vs $/kWh (divides by 1000 if median > 5.0).
    """
    df_in = pd.read_csv(csv_path)
    # Find the first numeric column that looks like a price column
    price_col = None
    for col in df_in.columns:
        low = col.lower()
        if any(k in low for k in ("price", "hoep", "oemp", "zonal", "lmp", "cad", "kwh", "mwh")):
            if pd.api.types.is_numeric_dtype(df_in[col]):
                price_col = col
                break
    if price_col is None:
        numeric_cols = df_in.select_dtypes(include=[np.number]).columns.tolist()
        if not numeric_cols:
            raise ValueError(f"No numeric price column found in {csv_path}")
        price_col = numeric_cols[-1]

    arr = df_in[price_col].dropna().to_numpy(dtype=float)
    if np.median(arr) > 5.0:
        print(f"Detected $/MWh units in '{price_col}' (median={np.median(arr):.2f}) -> converting to $/kWh.")
        arr = arr / 1000.0
    return np.clip(arr, IESO_FLOOR_CAD_KWH, IESO_CAP_CAD_KWH)


# ==============================================================================
# 3. SMART SHUT-OFF DISPATCH & LCOH EVALUATOR
# ==============================================================================
def evaluate_dispatch(prices: np.ndarray, p_cap: float, use_hp: bool = True) -> dict | None:
    """
    Run the plant ONLY during hours where hourly electricity price <= p_cap.
    Returns full annual economics and Net LCOH (CAD/kg H2).
    """
    n_total    = len(prices)
    run_mask   = prices <= p_cap
    run_hrs    = int(run_mask.sum())
    if run_hrs < 500:
        return None

    run_prices    = prices[run_mask]
    ann_h2        = H2_HOURLY_KG * run_hrs
    elec_plant_yr = float((POWER_PLANT_KW * run_prices).sum())
    water_yr      = WATER_PER_KG * ann_h2

    if use_hp:
        hp_rev_yr  = Q_OUT_HP * run_hrs * HEAT_PRICE
        hp_elec_yr = float((W_HP_KW * run_prices).sum())
        hp_net_yr  = hp_rev_yr - hp_elec_yr - HP_FIXED_YR
    else:
        hp_net_yr  = 0.0

    net_cost_yr = BASE_FIXED_YR + elec_plant_yr + water_yr - hp_net_yr
    lcoh        = net_cost_yr / ann_h2

    return {
        "p_cap_cad_kwh": round(p_cap, 4),
        "run_hrs": run_hrs,
        "capacity_factor_pct": run_hrs / n_total * 100.0,
        "avg_price_paid_cad_kwh": float(run_prices.mean()),
        "annual_h2_tonnes": ann_h2 / 1000.0,
        "fixed_cost_cad_kg": BASE_FIXED_YR / ann_h2,
        "elec_cost_cad_kg": elec_plant_yr / ann_h2,
        "water_cost_cad_kg": WATER_PER_KG,
        "hp_credit_cad_kg": hp_net_yr / ann_h2,
        "net_lcoh_cad_kg": lcoh,
    }


# ==============================================================================
# 4. PUBLICATION-QUALITY 2-PANEL PORTFOLIO CHART
# ==============================================================================
def plot_results(
    prices: np.ndarray,
    df_hp_on: pd.DataFrame,
    df_hp_off: pd.DataFrame,
    best: pd.Series,
    always_on: dict,
    out_png: Path,
) -> None:
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.size": 10,
        "axes.edgecolor": "#CBD5E0",
        "axes.linewidth": 0.9,
    })

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.6, 5.4), dpi=300)
    fig.patch.set_facecolor("white")

    # --- LEFT PANEL: Net LCOH vs. Capacity Factor (The Idle-Factory vs. Peak-Price U-Curve) ---
    ax1.plot(
        df_hp_off["capacity_factor_pct"],
        df_hp_off["net_lcoh_cad_kg"],
        color="#718096",
        linestyle="--",
        linewidth=1.8,
        label="Heat Pump OFF (Gross LCOH)",
    )
    ax1.plot(
        df_hp_on["capacity_factor_pct"],
        df_hp_on["net_lcoh_cad_kg"],
        color="#1B365D",
        linewidth=2.6,
        label="Heat Pump ON (608 kW Waste-Heat Credit)",
    )

    # Optimal point & 24/7 continuous point
    ax1.scatter(
        [best["capacity_factor_pct"]],
        [best["net_lcoh_cad_kg"]],
        color="#D69E2E",
        edgecolor="#1A202C",
        s=190,
        marker="*",
        zorder=6,
        label=f"Optimal Dispatch ({best['capacity_factor_pct']:.1f}% CF, ${best['net_lcoh_cad_kg']:.2f}/kg)",
    )
    ax1.scatter(
        [always_on["capacity_factor_pct"]],
        [always_on["net_lcoh_cad_kg"]],
        color="#C53030",
        edgecolor="white",
        s=70,
        zorder=5,
        label=f"24/7 Continuous (100% CF, ${always_on['net_lcoh_cad_kg']:.2f}/kg)",
    )

    # Market reference lines (placed in open whitespace so they never collide with curves/boxes)
    ax1.axhline(3.50, color="#2F855A", linestyle=":", linewidth=1.4, alpha=0.9)
    ax1.text(20.5, 3.24, "Grey H₂ Upper Benchmark ($3.50/kg)", color="#2F855A", fontsize=8.5, fontweight="bold")
    ax1.axhline(6.00, color="#975A16", linestyle=":", linewidth=1.4, alpha=0.9)
    ax1.text(62.5, 6.12, "Transit Diesel Parity (~$6.00/kg)", color="#975A16", fontsize=8.5, fontweight="bold")

    # Callout annotation for optimal point (positioned cleanly in open lower-right area)
    savings = always_on["net_lcoh_cad_kg"] - best["net_lcoh_cad_kg"]
    pct_sav = savings / always_on["net_lcoh_cad_kg"] * 100.0
    ax1.annotate(
        f"Optimal: ${best['net_lcoh_cad_kg']:.2f}/kg\n"
        f"Shut off > ${best['p_cap_cad_kwh']:.4f}/kWh\n"
        f"Saves ${savings:.2f}/kg (-{pct_sav:.1f}%)",
        xy=(best["capacity_factor_pct"], best["net_lcoh_cad_kg"] - 0.06),
        xytext=(59.0, 3.68),
        fontsize=8.6,
        fontweight="bold",
        color="#1B365D",
        bbox=dict(boxstyle="round,pad=0.45", facecolor="#E6FFFA", edgecolor="#2C7A7B", lw=1.0),
        arrowprops=dict(arrowstyle="->", color="#2C7A7B", lw=1.4, connectionstyle="arc3,rad=0.18"),
    )

    ax1.set_title("A. Net LCOH vs. Plant Capacity Factor (Ontario IESO)", fontsize=11.5, fontweight="bold", color="#1A202C", pad=10)
    ax1.set_xlabel("Annual Plant Capacity Factor (% of 8,760 hrs)", fontweight="bold", color="#2D3748")
    ax1.set_ylabel("Levelized Cost of Hydrogen (CAD / kg H₂)", fontweight="bold", color="#2D3748")
    ax1.set_xlim(18, 104)
    ax1.set_ylim(3.0, max(8.5, df_hp_off["net_lcoh_cad_kg"].quantile(0.92) + 0.6))
    ax1.grid(True, linestyle="--", alpha=0.35, color="#A0AEC0")
    ax1.legend(loc="upper right", fontsize=8, frameon=True, facecolor="white", framealpha=0.92)

    # --- RIGHT PANEL: Ontario Hourly Price Duration Curve (Sorted Low -> High) ---
    sorted_p = np.sort(prices)
    hrs_axis = np.arange(1, len(sorted_p) + 1)
    cutoff_hr = int(best["run_hrs"])
    p_cap_opt = float(best["p_cap_cad_kwh"])

    # Display window capped visually at $0.35/kWh so the main distribution is crystal clear,
    # while explicitly calling out true IESO scarcity spikes above $0.35 up to max(prices).
    y_vis_max = 0.35
    ax2.fill_between(
        hrs_axis[:cutoff_hr],
        0,
        np.minimum(sorted_p[:cutoff_hr], y_vis_max),
        color="#38A169",
        alpha=0.30,
        label=f"Plant ON: {cutoff_hr:,} hrs (Avg ${best['avg_price_paid_cad_kwh']:.4f}/kWh)",
    )
    ax2.fill_between(
        hrs_axis[cutoff_hr:],
        0,
        np.minimum(sorted_p[cutoff_hr:], y_vis_max),
        color="#E53E3E",
        alpha=0.28,
        label=f"Plant OFF (Curtailed): {len(sorted_p) - cutoff_hr:,} peak hrs",
    )
    ax2.plot(hrs_axis, np.minimum(sorted_p, y_vis_max), color="#1A202C", linewidth=1.6)
    ax2.axhline(p_cap_opt, color="#2C5282", linestyle="--", linewidth=1.5, label=f"Optimal Shut-Off Ceiling (${p_cap_opt:.4f}/kWh)")
    ax2.axvline(cutoff_hr, color="#2C5282", linestyle=":", linewidth=1.3)

    # Note on true heavy-tail scarcity spikes beyond display axis (placed cleanly left of vertical cutoff)
    n_high = int((sorted_p > y_vis_max).sum())
    ax2.annotate(
        f"Heavy-tail IESO spikes:\n{n_high} hrs > $0.35/kWh\n(Peak: ${sorted_p.max():.2f}/kWh;\nIESO cap: $2.00/kWh)",
        xy=(len(sorted_p) - 90, y_vis_max - 0.004),
        xytext=(3450, 0.235),
        fontsize=8.4,
        color="#822727",
        fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.4", facecolor="#FFF5F5", edgecolor="#C53030", lw=0.9),
        arrowprops=dict(arrowstyle="->", color="#C53030", lw=1.3, connectionstyle="arc3,rad=-0.08"),
    )

    ax2.set_title("B. Ontario IESO Price Duration Curve (8,760 hrs Sorted)", fontsize=11.5, fontweight="bold", color="#1A202C", pad=10)
    ax2.set_xlabel("Annual Hours Sorted Cheapest -> Most Expensive", fontweight="bold", color="#2D3748")
    ax2.set_ylabel("Hourly Electricity Price (CAD / kWh)", fontweight="bold", color="#2D3748")
    ax2.set_xlim(0, len(sorted_p))
    ax2.set_ylim(-0.04, y_vis_max + 0.01)
    ax2.grid(True, linestyle="--", alpha=0.35, color="#A0AEC0")
    ax2.legend(loc="upper left", fontsize=8, frameon=True, facecolor="white", framealpha=0.92)

    fig.suptitle(
        "1,000 kg/day PEM Green Hydrogen Plant — Ontario IESO Hourly Dispatch Optimization",
        fontsize=13,
        fontweight="bold",
        color="#1B365D",
        y=0.97,
    )
    plt.tight_layout(rect=[0, 0, 1, 0.92])
    fig.savefig(out_png, dpi=300)
    plt.close(fig)


# ==============================================================================
# 5. MAIN EXECUTION
# ==============================================================================
def main() -> None:
    parser = argparse.ArgumentParser(description="Ontario IESO Hourly H2 Dispatch & LCOH Optimizer")
    parser.add_argument("--csv", type=str, default=None, help="Optional path to historical IESO hourly price CSV")
    parser.add_argument("--no-hp", action="store_true", help="Disable 608 kW industrial heat-pump credit")
    args = parser.parse_args()

    out_dir = Path(__file__).resolve().parent
    if args.csv:
        csv_file = Path(args.csv)
        prices = load_prices_from_csv(csv_file)
        source_label = f"Historical CSV ({csv_file.name}, {len(prices):,} hrs)"
    else:
        prices = generate_ontario_ieso_prices(seed=42)
        source_label = "Calibrated Synthetic Ontario IESO Profile (8,760 hrs, bounds [-$0.10, +$2.00/kWh])"

    # Sweep 95 shut-off thresholds from $0.025 to $0.50/kWh (+ always-on at $2.00/kWh)
    caps = np.concatenate([np.linspace(0.025, 0.25, 91), np.array([0.30, 0.40, 0.50, 2.00])])
    df_hp_on  = pd.DataFrame([r for c in caps if (r := evaluate_dispatch(prices, c, use_hp=True)) is not None])
    df_hp_off = pd.DataFrame([r for c in caps if (r := evaluate_dispatch(prices, c, use_hp=False)) is not None])

    active_df = df_hp_off if args.no_hp else df_hp_on
    best      = active_df.loc[active_df["net_lcoh_cad_kg"].idxmin()]
    always_on = evaluate_dispatch(prices, 2.00, use_hp=not args.no_hp)

    # Save full sweep table & chart
    csv_out = out_dir / "ieso_dispatch_results.csv"
    png_out = out_dir / "ieso_dispatch_optimization.png"
    active_df.to_csv(csv_out, index=False)
    plot_results(prices, df_hp_on, df_hp_off, best, always_on, png_out)

    # Print executive summary
    savings = always_on["net_lcoh_cad_kg"] - best["net_lcoh_cad_kg"]
    pct_sav = savings / always_on["net_lcoh_cad_kg"] * 100.0
    print("=" * 74)
    print("ONTARIO IESO HOURLY GREEN HYDROGEN DISPATCH SUMMARY")
    print("=" * 74)
    print(f"Price Data Source : {source_label}")
    print(f"Grid Price Stats  : Mean=${prices.mean():.4f}/kWh | Median=${np.median(prices):.4f}/kWh | Min=${prices.min():.3f} | Max=${prices.max():.2f}")
    print(f"Heat-Pump Credit  : {'OFF' if args.no_hp else 'ON (608 kW @ 75 C -> 724 kW_th @ 110 C, COP=3.5)'}")
    print("-" * 74)
    print(f"24/7 Continuous   : {always_on['run_hrs']:,} hrs (100.0% CF) | Avg=${always_on['avg_price_paid_cad_kwh']:.4f}/kWh | Net LCOH = ${always_on['net_lcoh_cad_kg']:.2f}/kg")
    print(f"Smart Dispatch    : {int(best['run_hrs']):,} hrs ({best['capacity_factor_pct']:5.1f}% CF) | Shut off > ${best['p_cap_cad_kwh']:.4f}/kWh")
    print(f"                    Avg Paid=${best['avg_price_paid_cad_kwh']:.4f}/kWh | Annual H2 = {best['annual_h2_tonnes']:.1f} tonnes/yr")
    print(f"                    Fixed=${best['fixed_cost_cad_kg']:.2f} + Elec=${best['elec_cost_cad_kg']:.2f} + Water=$0.05 - HP=${best['hp_credit_cad_kg']:.2f} => NET LCOH = ${best['net_lcoh_cad_kg']:.2f}/kg")
    print("-" * 74)
    print(f"Dispatch Savings  : -${savings:.2f}/kg H2 (-{pct_sav:.1f}% vs. 24/7 continuous operation)")
    print(f"Saved Files       : {csv_out.name}  &  {png_out.name}")
    print("=" * 74)


if __name__ == "__main__":
    main()
