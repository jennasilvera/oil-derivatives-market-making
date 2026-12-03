# Crude oil derivatives research series

The [v0.5.1 research release](https://github.com/jennasilvera/oil-derivatives-market-making/releases/tag/v0.5.1) contains the compiled papers and receipts at source commit [bbb5a50a](https://github.com/jennasilvera/oil-derivatives-market-making/commit/bbb5a50af8b70347742acac21f56a65e21b1f0e1).

| Paper and research question | Evidence sources within the ZIP | Scope |
| --- | --- | --- |
| `publication/Crude_Oil_Derivatives_Research.pdf` examines whether explicit curve risk improves tail outcomes in controlled futures execution. | `reference/run/synthetic_summary.json`, `synthetic_paths.csv`, `factor_study.json`, `hedge_study.json`. | Controlled futures paths and separately attributed observed cash marks. Factor quoting lowered tail losses while worsening average P&L. |
| `studies/Brent_WTI_Spot_Hedge_Study.pdf` investigates hedge-ratio instability using matched chronological cash marks. | `validation/spot-spread.json` with training, holdout and stress-window checks. | Empirical cash, no execution inference. |
| `studies/Crude_Oil_Inventory_Event_Study.pdf` investigates daily cash moves around archived EIA inventory publications. | `validation/inventory-events.json` and the archived-vintage dataset manifest. | Empirical daily-date alignment. Intraday response and inventory surprise remain separate questions. |
| `studies/WTI_Roll_Cost_and_Funding_Study.pdf` separates trade-leg costs, curve-splice changes and modeled funding constraints. | `validation/wti-roll.json`. | Controlled roll and funding study. |

The CFTC marks in `validation/settlements.json` support signed revaluation across April 2020. The [historical curve protocol](../docs/OBSERVED_CURVE_PROTOCOL.md) separately documents a dated WTI reconstruction methodology and licensor boundaries. The offline explorer is `publication/generated/Oil_Derivatives_Explorer.html` in the release archive. The [resume evidence register](../RESUME_EVIDENCE.md) links results to their reproduction commands.
