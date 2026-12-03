# Resume evidence · Crude Oil Derivatives Research

The exact source baseline is [bbb5a50a](https://github.com/jennasilvera/oil-derivatives-market-making/commit/bbb5a50af8b70347742acac21f56a65e21b1f0e1). Download `oil-derivatives-market-making-v0.5.1-research.zip` from [the release](https://github.com/jennasilvera/oil-derivatives-market-making/releases/tag/v0.5.1) for the `reference/` and `validation/` paths below.

## Tail risk and the P&L trade-off

| Field | Evidence |
| --- | --- |
| Claim | Compared crude futures quoting policies across 3,840 controlled policy paths. Factor-aware quoting reduced baseline 95% expected-shortfall loss by $5,519.50 per path, about 19.0%, while mean P&L worsened by $995.78. |
| Research classification | Controlled simulation. |
| Dataset | Seeded dated WTI and Brent contract scenarios with signed prices, simulated liquidity and settlement accounting. |
| Experiment and sample size | Seed 507632, `configs/reference.json`. 192 matched paths per policy in the baseline, with 10 tail draws per cell. Five policies across four regimes. |
| Result and units | ES95 loss $29,105.50 symmetric and $23,586.00 factor-aware. Mean P&L −$5,450.76 and −$6,446.54, respectively. |
| Baseline and uncertainty | Symmetric quoting. Paired 95% bootstrap interval for the ES reduction [$1,918.61, $8,272.70] per path. |
| Economic interpretation and limitations | Cross-curve risk control can reduce severe modeled outcomes while sacrificing mean P&L. Both means were negative. Actual execution and capital requirements remain unvalidated. |
| Source and public evidence | `src/oilmm/study.py`, `execution.py`, archive `reference/run/synthetic_summary.json` and `synthetic_paths.csv` at the pinned baseline and release above. |
| Reproduction | `oilmm reference --config configs/reference.json --spot data/eia_spot_2019_2022.csv --spot-manifest data/eia_spot_manifest.json --out .runs/resume-reference`, then `oilmm verify .runs/resume-reference`. |

## Observed cash spread and hedge sensitivity

| Field | Evidence |
| --- | --- |
| Claim | Evaluated Brent–WTI cash hedge ratios on 990 matched EIA price dates. The rolling hedge reduced held-out RMSE from $2.99 to $1.59 per barrel, with the estimated advantage concentrated in four April 2020 intervals. |
| Research classification | Empirical cash study. |
| Dataset | EIA Cushing WTI and Europe Brent current-vintage spot marks, 2019–2022. |
| Experiment and sample size | `configs/spot_spread.json`, 740 held-out matched-date changes; prior observations used for hedge ratio estimation. |
| Result and units | Rolling short-window RMSE $1.59038065/bbl; unit hedge RMSE $2.98841133/bbl. Mean squared-change difference −6.40129170 USD²/bbl²; +0.01656101 with four stress intervals excluded. |
| Baseline and uncertainty | One-for-one Brent/WTI hedge. Paired circular 20-observation block interval for the squared-error contrast [−19.43132, +0.15565] USD²/bbl². |
| Economic interpretation and limitations | Reveals basis and concentration risk in a cash-mark comparison. Receipts and venue fills remain unobserved, and the primary interval includes zero. |
| Source and public evidence | `data/eia_spot_2019_2022.csv`, `src/oilmm/spot_spread.py`, archive `validation/spot-spread.json` and `studies/Brent_WTI_Spot_Hedge_Study.pdf` at the pinned baseline and release above. |
| Reproduction | `oilmm spread-risk --config configs/spot_spread.json --spot data/eia_spot_2019_2022.csv --spot-manifest data/eia_spot_manifest.json --out .runs/resume-spread.json`. |

## Signed futures settlement

| Field | Evidence |
| --- | --- |
| Claim | Reconciled an exact-cent, one-lot May WTI mark change of −$55,900 across the April 2020 negative-price move, using CFTC-published marks and the 1,000-barrel multiplier. |
| Research classification | Empirical marks and numerical verification of a hypothetical carried position. |
| Dataset | CFTC staff interim report, November 23, 2020. May WTI outright and native May-minus-June spread on April 17, 20 and 21. |
| Experiment and sample size | `cftc-staff-report-may-wti-2020-three-marks`; three dates per instrument, two mark-to-mark changes. |
| Result and units | $18.27/bbl April 17 close to −$37.63/bbl April 20 settlement = −$55,900 on one long. April 21 expiry settlement $10.01/bbl; cumulative May mark change −$8,260. |
| Baseline and uncertainty | Prior published mark and exact signed tick arithmetic. No sampling interval is appropriate. Opening convention, spread versus outright and receipt-vintage uncertainty remain material. |
| Economic interpretation and limitations | Preserves negative prices and the multiplier in P&L. The result excludes trading, fees, official clearing margin and delivery. |
| Source and public evidence | `data/cftc_may_wti_2020.csv`, `src/oilmm/settlements.py`, archive `validation/settlements.json` at the pinned baseline and release above. |
| Reproduction | `oilmm settlement-check --marks data/cftc_may_wti_2020.csv --provenance data/cftc_may_wti_manifest.json --out .runs/resume-settlements.json`. |
