"""Generate figures, manuscript tables and a no-network local research workbench."""

import argparse
import csv
from datetime import date
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
matplotlib.rcParams.update({"pdf.fonttype": 42, "font.family": "DejaVu Sans",
                           "axes.spines.top": False, "axes.spines.right": False})
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, MaxNLocator

from oilmm.study import checksum, verify

POLICIES = {"symmetric": "Symmetric", "inventory": "Inventory-aware", "factor": "Curve-factor",
            "cross_contract": "Cross-contract", "event": "Event-sensitive"}
REGIMES = {"baseline": "Baseline", "front_collapse": "Front collapse",
           "correlation_break": "Correlation break", "liquidity_stress": "Liquidity stress"}


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def source_rows(path: Path):
    result = {}
    with path.open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            day = date.fromisoformat(row["observation_date"])
            result.setdefault(day, {})[row["benchmark"]] = float(row["usd_per_barrel"])
    return [(day, v["WTI"], v["Brent"]) for day, v in sorted(result.items()) if len(v) == 2]


def plot_spot(rows: list, output: Path) -> None:
    dates, wti, brent = zip(*rows, strict=True)
    fig, (a, b) = plt.subplots(2, 1, figsize=(7.7, 3.85), sharex=True, layout="constrained")
    a.plot(dates, wti, color="#1c5680", lw=1.1, label="WTI spot")
    a.plot(dates, brent, color="#aa5337", lw=1.0, label="Brent spot")
    a.set_ylabel("USD/barrel")
    a.legend(loc="upper left", fontsize=8, frameon=False, ncols=2)
    b.plot(dates, [p-q for p, q in zip(brent, wti, strict=True)], color="#287870", lw=1.0)
    b.set_ylabel("Brent − WTI\nUSD/barrel")
    b.xaxis.set_major_locator(mdates.YearLocator())
    b.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    for ax in (a, b):
        ax.axvline(date(2020, 4, 20), color="#5b6672", ls="--", lw=.7)
        ax.axhline(0, color="#7b8790", lw=.6)
        ax.grid(axis="y", color="#e2e8ed")
    fig.savefig(output / "oil_spot.pdf")
    fig.savefig(output / "oil_spot.png", dpi=160)
    plt.close(fig)


def plot_stress(synthetic: dict, output: Path) -> None:
    fig, axs = plt.subplots(1, 2, figsize=(7.7, 2.65), layout="constrained", sharey=True)
    for ax, key, title in zip(axs, ("mean_pnl_usd", "es95_loss_usd"),
                              ("Mean terminal P&L", "95% expected shortfall loss"), strict=True):
        ax.axvline(0, color="#647589", ls="--", lw=.8)
        for pos, regime in enumerate(REGIMES):
            for policy, rgb, offset in (("symmetric", "#1c5680", -.1), ("factor", "#287870", .1)):
                cell = next(c for c in synthetic["cells"] if c["policy"] == policy and c["regime"] == regime)
                ax.plot(cell[key], pos+offset, "o", color=rgb, ms=5,
                        label=POLICIES[policy] if pos == 0 else None)
        ax.set_title(title, loc="left", fontsize=9, fontweight="bold")
        ax.xaxis.set_major_locator(MaxNLocator(4))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value / 1000:g}"))
        ax.set_xlabel("USD thousands per simulated path")
        ax.grid(axis="x", color="#e2e8ed")
    axs[0].set_yticks(range(4), list(REGIMES.values()), fontsize=8)
    axs[0].invert_yaxis()
    axs[1].legend(frameon=False, fontsize=7, loc="lower right")
    fig.savefig(output / "oil_stress.pdf")
    fig.savefig(output / "oil_stress.png", dpi=160)
    plt.close(fig)


def make_tables(out: Path, facts: dict, synthetic: dict, forecast: dict, factor: dict, audit: dict) -> None:
    day = next(row for row in facts["april_2020"] if row["date"] == "2020-04-20")
    primary = synthetic["primary"]
    base = {c["policy"]: c for c in synthetic["cells"] if c["regime"] == "baseline"}
    keys = {
        "SpotCount": facts["provenance"]["matched"], "SimCount": f'{synthetic["total_sessions"]:,}',
        "DeterministicCount": audit["deterministic_artifacts_matched"], "TraceCount": len(audit["traces"]),
        "AprilWTI": f'{day["wti_spot"]:.2f}', "AprilBrent": f'{day["brent_spot"]:.2f}',
        "AprilSpread": f'{day["brent_minus_wti"]:.2f}', "PCAPrices": f'{factor["held_out_rmse"]["pca"] / 100:.4f}',
        "FactorForecast": f'{factor["held_out_rmse"]["ar1_factor_price_rmse"] /100:.5f}',
        "Persistence": f'{factor["held_out_rmse"]["persistence_price_rmse"] /100:.5f}',
        "TailImprovement": f'{-primary["factor_minus_symmetric_es_usd"]:,.2f}',
        "TailLower": f'{-primary["interval_95_usd"][1]:,.2f}',
        "TailUpper": f'{-primary["interval_95_usd"][0]:,.2f}',
        "MeanPenalty": f'{base["symmetric"]["mean_pnl_usd"] - base["factor"]["mean_pnl_usd"]:,.2f}',
    }
    with out.open("w", encoding="utf-8") as file:
        for key, value in keys.items():
            file.write(f"\\newcommand{{\\{key}}}{{{value}}}\n")
        def table(name, rows):
            file.write(f"\\newcommand{{\\{name}}}{{%\n")
            for row in rows:
                file.write(" & ".join(map(str, row)) + r" \\" + "\n")
            file.write("}\n")
        table("SpotRows", ([r["year"], r["common_dates"], *(f"{r[key]:.2f}" for key in (
            "median_spread", "p05", "p95", "change_correlation"))] for r in facts["annual"]))
        table("BaseRows", ([POLICIES[c], *(f"{base[c][k]:,.2f}" for k in (
            "mean_pnl_usd", "es95_loss_usd", "mean_max_drawdown_usd", "mean_inventory"))] for c in POLICIES))
        table("ForecastRows", ([m.title(), f'{forecast["WTI"]["scores"][m]["qlike"]:,.3f}',
                               f'{forecast["Brent"]["scores"][m]["qlike"]:,.3f}']
                              for m in ("rolling", "ewma", "garch", "historical", "persistence")))


def make_workbench(out: Path, facts: dict, synthetic: dict, chart: Path) -> None:
    from base64 import b64encode
    payload = json.dumps({"facts": facts, "synthetic": synthetic, "policies": POLICIES, "regimes": REGIMES},
                         separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    template = Path(__file__).with_name("workbench.html").read_text()
    image_url = "data:image/png;base64," + b64encode(chart.read_bytes()).decode()
    out.write_text(template.replace("__DATA__", payload).replace("__IMAGE__", image_url))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("audit", type=Path)
    parser.add_argument("--prices", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    manifest = verify(args.run)
    if checksum(args.prices) != manifest['spot_sha256']:
        raise ValueError('report spot inputs differ from the experiment')
    args.out.mkdir(parents=True, exist_ok=True)
    fact = load(args.run / "spot_analysis.json")
    result = load(args.run / "synthetic_summary.json")
    plot_spot(source_rows(args.prices), args.out)
    plot_stress(result, args.out)
    make_tables(args.out / "oil_results.tex", fact, result, load(args.run / "spot_forecasts.json"),
                load(args.run / "factor_study.json"), load(args.audit))
    make_workbench(args.out / "Oil_Derivatives_Explorer.html", fact, result, args.out / "oil_spot.png")
