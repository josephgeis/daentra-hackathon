"""Figures comparing our ordering forecast with the simulated baselines.

Reads outputs/calendar_sensitivity_runs.csv and outputs/sensitivity_runs.csv, and re-runs one simulated year
(default assumptions, main seed) for the trade-off curve and the day-by-day plots.
Writes PNGs to outputs/figures/.

Encoding: our forecast is the one saturated blue; the no-calendar daily forecast (half of our method) is light
blue; baselines are grays. Every mark is direct-labelled, so nothing relies on colour alone.
"""
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
import calendar_sensitivity as CS  # noqa: E402
import inventory as inv  # noqa: E402
import simulate_hospital as S  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
FIG = OUT / "figures"
FIG.mkdir(parents=True, exist_ok=True)

TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"
POL = {  # internal name -> (display label, colour)
    "fixed par level": ("Fixed par (never changes)", "#bdbdbd"),
    "monthly par (realistic)": ("Monthly par (typical practice)", "#4d4d4d"),
    "monthly par by weekday": ("Monthly par by weekday", "#8c8c8c"),
    "weekday average, no calendar": ("Daily forecast, no calendar", "#84b9f3"),
    "calendar + weekday average": ("Our forecast (daily + appointment calendar)", "#1b64be"),
}
ORDER = list(POL)
FOOT = ("Simulated 400-bed hospital, test year 2024, mean of 3 simulation seeds. Each policy's safety buffer was "
        "chosen on 2023 (least waste with shortages on at most 2% of days), then locked for 2024.")

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 11, "text.color": TEXT, "axes.labelcolor": TEXT2,
    "axes.edgecolor": GRID, "xtick.color": TEXT2, "ytick.color": TEXT2, "axes.spines.top": False,
    "axes.spines.right": False, "axes.grid": False, "figure.dpi": 100, "savefig.dpi": 200,
    "savefig.bbox": "tight", "figure.facecolor": "white", "axes.facecolor": "white",
})


def titles(fig, title, subtitle, foot=FOOT):
    fig.text(0.01, 1.0, title, fontsize=16, fontweight="bold", va="bottom", ha="left")
    fig.text(0.01, 0.985, subtitle, fontsize=11.5, color=TEXT2, va="top", ha="left")
    if foot:
        fig.text(0.01, -0.02, foot, fontsize=8.5, color=TEXT2, va="top", ha="left", wrap=True)


def save(fig, name):
    fig.savefig(FIG / name)
    plt.close(fig)
    print("wrote", name)


# ------------------------------------------------------------------ 1. headline bars
def fig_headline(runs):
    g = runs[runs.scenario == "as written"].groupby("policy")
    d = g.units_expired.agg(["mean", "min", "max"]).reindex(ORDER)
    short = g.shortage_days.mean().reindex(ORDER)
    base = d.loc["monthly par (realistic)", "mean"]
    fig, ax = plt.subplots(figsize=(10, 4.6))
    y = np.arange(len(d))[::-1]
    for yi, (p, r) in zip(y, d.iterrows()):
        label, col = POL[p]
        ax.barh(yi, r["mean"], height=0.62, color=col, edgecolor="white", linewidth=2)
        ax.plot([r["min"], r["max"]], [yi, yi], color=TEXT, lw=1, alpha=0.5)  # seed range
        pct = f"{100 * (r['mean'] / base - 1):+.0f}%".replace("-", "−")
        delta = "" if p == "monthly par (realistic)" else f"   {pct} vs monthly par"
        ax.text(r["max"] + 6, yi, f"{r['mean']:.0f} units{delta}   ·  {short[p]:.0f} shortage days",
                va="center", fontsize=11,
                fontweight="bold" if p.startswith("calendar") else "normal")
    ax.set_yticks(y, [POL[p][0] for p in d.index])
    ax.set_xlim(0, d["max"].max() * 1.85)
    ax.set_xlabel("Platelet units expired in 2024")
    ax.xaxis.grid(True, color=GRID)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)
    fig.subplots_adjust(left=0.27, top=0.84)
    titles(fig, "Our forecast wastes 86% fewer platelets than a monthly par level",
           "Units expired in 2024, with each policy's shortage days. Buffers were set on 2023, aiming for "
           "≤2% shortage days (about 7).\nThin line = range across 3 seeds.")
    save(fig, "1_headline_units_expired.png")


# ------------------------------------------------------------------ 2. small multiples by scenario
def fig_scenarios(runs):
    scen = list(CS.SCENARIOS)
    nice = {"as written": "Default assumptions\n(65% of bookings used)",
            "Wales audit (~77% used)": "Wales audit rates\n(~74% used)",
            "Parkland no-shows (16% outpt)": "Parkland no-show rate\n(16% outpatient)",
            "pessimistic (~50% used)": "Pessimistic\n(~49% used)",
            "chaotic (25% cancel)": "Stress test: 25% cancel\n(~40% used)"}
    m = runs.groupby(["scenario", "policy"]).units_expired.mean()
    vmax = m.max() * 1.18
    fig, axes = plt.subplots(1, len(scen), figsize=(15, 4.8), sharey=True)
    for ax, s in zip(axes, scen):
        vals = [m[(s, p)] for p in ORDER]
        x = np.arange(len(ORDER))
        ax.bar(x, vals, width=0.72, color=[POL[p][1] for p in ORDER], edgecolor="white", linewidth=2)
        for xi, v in zip(x, vals):
            ax.text(xi, v + vmax * 0.015, f"{v:.0f}", ha="center", va="bottom", fontsize=9.5)
        cut = 100 * (1 - m[(s, ORDER[-1])] / m[(s, "monthly par (realistic)")])
        ax.set_title(nice[s], fontsize=10.5, color=TEXT, pad=26)
        ax.text(0.5, 1.02, f"−{cut:.0f}% vs monthly par", transform=ax.transAxes, ha="center",
                fontsize=10.5, fontweight="bold", color="#1b64be")
        ax.set_xticks([])
        ax.set_ylim(0, vmax)
        ax.yaxis.grid(True, color=GRID)
        ax.set_axisbelow(True)
    axes[0].set_ylabel("Units expired in 2024")
    fig.subplots_adjust(top=0.74, wspace=0.12)
    handles = [plt.Rectangle((0, 0), 1, 1, color=POL[p][1]) for p in ORDER]
    fig.legend(handles, [POL[p][0] for p in ORDER], loc="lower center", ncol=5, frameon=False,
               bbox_to_anchor=(0.5, -0.07), fontsize=10)
    titles(fig, "The advantage holds across every booking-reliability assumption we tested",
           "Bars left to right follow the legend order. Booking rates are anchored to the Wales platelet audit "
           "and Parkland infusion no-show data.", foot=None)
    fig.text(0.01, -0.12, FOOT, fontsize=8.5, color=TEXT2, va="top")
    save(fig, "2_by_booking_scenario.png")


# ------------------------------------------------------------------ shared: one simulated year
def one_year():
    """One simulated year (default assumptions, main seed). Each policy's setting is chosen on 2023, then run on
    2024. Returns the 2024 trade-off curves, the 2024 result at the chosen setting, and daily 2024 logs."""
    days = S.load_signals()
    appts, demand = S.simulate(days, np.random.default_rng(S.SEED))
    f = S.build_features(days, appts, demand)
    fronts, chosen, logs = {}, {}, {}
    for p, (fam_val, fam_test, params) in CS.policy_families(f).items():
        fronts[p] = inv.frontier(f, fam_test, params, *CS.TEST)
        param, summ = CS.tune_then_test(f, fam_val, fam_test, params)
        chosen[p] = summ
        logs[p], _ = inv.simulate_policy(f, fam_test(param), *CS.TEST)
    return f, fronts, chosen, logs


# ------------------------------------------------------------------ 3. trade-off curve
def fig_frontier(fronts, chosen):
    fig, ax = plt.subplots(figsize=(10, 6.2))
    for p in ORDER:
        fr = fronts[p].sort_values("units_expired")
        label, col = POL[p]
        ours = p.startswith("calendar")
        ax.plot(fr.units_expired, fr.days_with_shortage, color=col, lw=3 if ours else 2, zorder=3 if ours else 2,
                label=label)
        b = pd.Series(chosen[p])  # 2024 result at the setting chosen on 2023
        ax.scatter([b.units_expired], [b.days_with_shortage], s=110, color=col, edgecolor="white",
                   linewidth=2, zorder=5)
        if ours or p == "monthly par (realistic)":
            ax.annotate(f"{b.units_expired:.0f} expired", (b.units_expired, b.days_with_shortage),
                        xytext=(6, -16) if ours else (6, 8), textcoords="offset points", fontsize=10,
                        fontweight="bold" if ours else "normal")
    ax.axhline(7.3, color=TEXT2, lw=1, ls=(0, (4, 3)), zorder=1)
    ax.text(445, 8.0, "target: shortages on ≤2% of days", color=TEXT2, fontsize=9.5, ha="right")
    ax.set_xlim(0, 450)
    ax.set_ylim(0, 40)
    ax.set_xlabel("Platelet units expired in 2024  (more waste →)")
    ax.set_ylabel("Days with a shortage in 2024  (more shortages ↑)")
    ax.grid(True, color=GRID)
    ax.set_axisbelow(True)
    leg = ax.legend(loc="upper right", frameon=False, fontsize=10)
    for t in leg.get_texts():
        if t.get_text().startswith("Our"):
            t.set_fontweight("bold")
    fig.subplots_adjust(top=0.84)
    titles(fig, "Better ordering moves the whole waste-vs-shortage curve toward zero",
           "Each line sweeps one policy's safety buffer: more buffer means fewer shortages but more waste.\n"
           "Bottom-left is better. Big dots = each policy at the setting chosen on 2023.",
           foot="Simulated 400-bed hospital, default assumptions, test year 2024, one simulation seed. "
                "Fixed par extends past the right edge.")
    save(fig, "3_waste_vs_shortage_tradeoff.png")


# ------------------------------------------------------------------ 4. cumulative waste through the year
def fig_cumulative(logs):
    fig, ax = plt.subplots(figsize=(10, 5.2))
    for p in ORDER:
        lg = logs[p]
        c = lg.expired.cumsum()
        label, col = POL[p]
        ax.plot(lg.date, c, color=col, lw=3 if p.startswith("calendar") else 2)
        ax.annotate(f"{label}: {c.iloc[-1]:.0f}", (lg.date.iloc[-1], c.iloc[-1]), xytext=(6, 0),
                    textcoords="offset points", va="center", fontsize=10,
                    fontweight="bold" if p.startswith("calendar") else "normal")
    ax.set_ylabel("Cumulative units expired")
    ax.yaxis.grid(True, color=GRID)
    ax.set_axisbelow(True)
    ax.set_xlim(logs[ORDER[0]].date.iloc[0], logs[ORDER[0]].date.iloc[-1])
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%b"))
    titles(fig, "Waste builds up all year under par levels; our forecast stays near zero",
           "Running total of expired platelet units through 2024, each policy at the safety buffer chosen on 2023.",
           foot="Simulated 400-bed hospital, default assumptions, test year 2024, one simulation seed. "
                "Buffers were chosen on 2023 to keep shortages to about 2% of days.")
    save(fig, "4_cumulative_waste_2024.png")


# ------------------------------------------------------------------ 5. stock on hand vs demand (zoom)
def fig_stock(f, logs):
    start, end = pd.Timestamp("2024-03-04"), pd.Timestamp("2024-04-14")
    sel = ["monthly par (realistic)", "calendar + weekday average"]
    fig, axes = plt.subplots(2, 1, figsize=(11, 6.4), sharex=True, sharey=True)
    for ax, p in zip(axes, sel):
        lg = logs[p]
        lg = lg[(lg.date >= start) & (lg.date <= end)]
        label, col = POL[p]
        ax.bar(lg.date, lg.demand, width=0.75, color="#e6e6e6", label="Units used that day")
        ax.plot(lg.date, lg.demand + lg.on_hand_eod, color=col, lw=2.2, label="Stock available that morning")
        exp = lg[lg.expired > 0]
        ax.scatter(exp.date, lg.demand.max() * 1.0 + 0 * exp.expired + 17, s=exp.expired * 18 + 10,
                   color="#ec4647", edgecolor="white", linewidth=1, zorder=4)
        ax.text(0.0, 1.03, f"{label}  ·  {int(lg.expired.sum())} units expired in these 6 weeks",
                transform=ax.transAxes, fontsize=11, fontweight="bold")
        ax.yaxis.grid(True, color=GRID)
        ax.set_axisbelow(True)
        ax.set_ylabel("Units")
    axes[1].xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%b %d"))
    titles(fig, "Our forecast keeps stock close to what will actually be used",
           "Six weeks in spring 2024. Gray bars = units used that day; line = stock on hand that morning; "
           "red dots = units that expired (bigger = more).\n"
           "The monthly par holds a fixed cushion (spikes are Saturday deliveries that also cover Sunday); "
           "the forecast follows weekdays and booked appointments.",
           foot="Simulated 400-bed hospital, default assumptions, one simulation seed.")
    fig.subplots_adjust(hspace=0.38, top=0.86)
    save(fig, "5_stock_vs_demand_zoom.png")


# ------------------------------------------------------------------ 6. flu / weather sweep
def fig_flu(sens):
    s = sens[sens.policy != "_emerg_sd"]
    order = ["none", "real data", "real upper CI", "as written", "2x as written"]
    nice = ["None", "Real-data\nestimate", "Real-data\nupper bound", "Original\nsimulator", "2× original"]
    pols = {"weekday average": ("Calendar + weekday average", "#1b64be"),
            "GBM internal": ("+ ML on hospital's own data", "#8c8c8c"),
            "GBM + flu & weather": ("+ ML with flu & weather", "#f47230")}
    g = s.groupby(["scenario", "policy"]).units_expired.agg(["mean", "min", "max"])
    fig, ax = plt.subplots(figsize=(10, 5.2))
    x = np.arange(len(order))
    ends = []
    for k, (p, (label, col)) in enumerate(pols.items()):
        off = (k - 1) * 0.12
        mean = [g.loc[(o, p), "mean"] for o in order]
        lo = [g.loc[(o, p), "min"] for o in order]
        hi = [g.loc[(o, p), "max"] for o in order]
        ax.vlines(x + off, lo, hi, color=col, lw=1.5, alpha=0.6)
        ax.plot(x + off, mean, color=col, lw=2, marker="o", ms=8, markeredgecolor="white", markeredgewidth=1.5)
        ends.append([mean[-1], label, k])
    ends.sort()                                            # spread end labels so they never overlap
    gap = 4.5                                              # units on the y axis
    for i in range(1, len(ends)):
        ends[i][0] = max(ends[i][0], ends[i - 1][0] + gap)
    for yv, label, k in ends:
        ax.text(x[-1] + 0.3, yv, label, va="center", fontsize=10, fontweight="bold" if k == 0 else "normal")
    ax.set_xticks(x, nice)
    ax.set_xlim(-0.4, len(order) + 0.9)
    ax.set_ylim(0, None)
    ax.set_xlabel("How strongly flu and weather drive emergency platelet demand (simulated)")
    ax.set_ylabel("Units expired in 2024")
    ax.yaxis.grid(True, color=GRID)
    ax.set_axisbelow(True)
    fig.subplots_adjust(bottom=0.2)
    titles(fig, "Adding flu and weather data doesn't reduce waste, even when we exaggerate their effect",
           "Dot = mean of 3 seeds, line = range. The overlapping ranges mean the differences are noise.",
           foot="Simulated 400-bed hospital, test year 2024; each policy's buffer chosen on 2023 for least waste with shortages "
                "≤2% of days. Real-data effects estimated from NHTSA FARS crashes and HHS Utah hospital census.")
    save(fig, "6_flu_weather_no_gain.png")


def main():
    runs = pd.read_csv(OUT / "calendar_sensitivity_runs.csv")
    sens = pd.read_csv(OUT / "sensitivity_runs.csv")
    fig_headline(runs)
    fig_scenarios(runs)
    fig_flu(sens)
    f, fronts, chosen, logs = one_year()
    fig_frontier(fronts, chosen)
    fig_cumulative(logs)
    fig_stock(f, logs)


if __name__ == "__main__":
    main()
