# Oil derivatives market making research

Separate CPU-based Python repository for crude oil benchmark analysis, dated futures risk and synthetic research. The frozen package includes a point-in-time curve loader, signed futures valuation, exact-cent daily clearing, calendar roll diagnostics and paired strategy experiments. It includes EIA spot observations for a bounded Class A study. The strategy comparison is Class D synthetic execution.

## Run the reference study

Use Python 3.12 and the pinned package environment.

~~~bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m unittest discover -s tests -v
oilmm reference --config configs/reference.json --spot data/eia_spot_2019_2022.csv \
  --spot-manifest data/eia_spot_manifest.json --out .runs/reference
oilmm verify .runs/reference
oilmm benchmark
~~~

Use another output directory for a repeat. Inspect the manifest, synthetic inputs and sample traces before comparing policies. The data capture and normalization script preserve the source table lineage. Reference artifacts can be copied into fresh project folders for local analysis. The report and signed curve examples use already-verified output.

## Import dated contracts

The private workflow validates registry and mark checksums before selecting recent, available and unexpired marks.

~~~bash
oilmm curve --contracts data/private/contracts.csv --marks data/private/marks.csv \
  --provenance data/private/provenance.json --benchmark WTI \
  --as-of 2026-01-15T21:15:00+00:00 --max-age-hours 2 --out .runs/wti_curve.json
~~~

The manifest requires provider, original_source, dataset_id, rights_reference, vintage, acquired_at, contracts_sha256 and marks_sha256. Preserve vendor licenses and raw ingests separately from source control. The normalized UTC timing, exact data fields and instrument metadata are documented in [Data and specifications](docs/DATA_AND_SPECIFICATIONS.md).

## Model and documentation

- [Research charter and frozen protocol](docs/CHARTER_AND_PROTOCOL.md).
- [Mathematics and accounting](docs/MATHEMATICS.md).
- [Validation and approvals](docs/VALIDATION.md).
- [Independent research audit](tools/audit_oil.py).

The engine handles signed prices and uses no funded account or live order connection. The software uses [Apache-2.0](LICENSE). Data sources and usage scope are documented in [Data rights](docs/DATA_RIGHTS.md).

## Reproduce the paper and workbench

Run the study twice, using separate output directories. Then verify both versions and make the figures and offline browser artifact.

~~~bash
python -m pip install -e '.[report]'
python tools/audit_oil.py .runs/reference .runs/repeat > .runs/audit.json
python publication/build_report.py .runs/reference .runs/audit.json   --prices data/eia_spot_2019_2022.csv --out publication/generated
cd publication
pdflatex -interaction=nonstopmode -halt-on-error Crude_Oil_Derivatives_Research.tex
pdflatex -interaction=nonstopmode -halt-on-error Crude_Oil_Derivatives_Research.tex
~~~

## Revalue the April 2020 WTI marks

~~~bash
mkdir -p .runs
oilmm settlement-check --marks data/cftc_may_wti_2020.csv \
  --provenance data/cftc_may_wti_manifest.json --out .runs/cftc-settlements.json
~~~

The CFTC's published April 17, 20 and 21 marks are Class A dated futures observations. The check calculates Class E mark-to-mark P&L for a hypothetical carried long May contract and a separate long native May-minus-June spread. It uses the reported spread directly and preserves the distinction between closing, settlement and expiry settlement marks. Results exclude execution, fees, margin, delivery and liquidation. Source publication is the evidence vintage. The earlier feed-receipt time of each mark is unknown. See the [CFTC staff report](https://www.cftc.gov/media/5296/InterimStaffReportNYMEX_WTICrudeOil/download) and [CME contract specifications](https://www.cmegroup.com/markets/energy/wti-crude-oil-futures.contractSpecs.html).

## Study EIA inventory publication dates

~~~bash
mkdir -p .runs
oilmm inventory-events --releases data/eia_inventory_releases_2021_2022.csv \
  --release-manifest data/eia_inventory_releases_2021_2022.json \
  --spot data/eia_spot_2019_2022.csv --spot-manifest data/eia_spot_manifest.json \
  --out .runs/inventory-events.json
~~~

The Class A study uses archived, report-vintage U.S. commercial crude stocks excluding the Strategic Petroleum Reserve and published release dates from January 2021 to December 2022. The cash comparison uses the existing date-aligned WTI and Brent panel. It records holiday or outage timing, reports paired uncertainty, and combines simultaneous releases into one market event. The [inventory research protocol](docs/INVENTORY_EVENT_PROTOCOL.md) defines the original one-day comparison and the added equal-duration sensitivity. Source releases and field provenance are in the normalized dataset.

## Compare dated rolls, costs and capital

~~~bash
mkdir -p .runs
oilmm roll-study --config configs/roll_study.json --out .runs/roll-study.json
~~~

The [roll study protocol](docs/ROLL_STUDY_PROTOCOL.md) defines the synthetic dated futures, known cutoffs, execution quote timing and prior-cleared-cash funding rule. The study compares 12- and 3-calendar-day schedules under shared paths, crossed quote costs and two capital assumptions. Each reported sample includes independent tick/cash attribution, terminal flatness, an unadjusted splice, a signed additive series and a ratio series when all required marks are positive. The package uses neither historical execution quotes nor official exchange margin schedules.

## Compare WTI–Brent cash price risk

~~~bash
mkdir -p .runs
oilmm spread-risk --config configs/spot_spread.json --spot data/eia_spot_2019_2022.csv \
  --spot-manifest data/eia_spot_manifest.json --out .runs/spot-spread.json
~~~

The [cash spread protocol](docs/SPOT_SPREAD_PROTOCOL.md) compares unhedged, one-for-one and past-only estimated ratios on date-matched EIA cash marks. The output preserves signed prices, separates full-sample and April-window sensitivity results, and includes a fixed-training AR(1) versus spread-persistence comparison. Receipt-time verification and execution are outside the scope of these cash series.

## Historical curve candidate

[Historical WTI curve protocol](docs/OBSERVED_CURVE_PROTOCOL.md) documents a local EIA-ranked futures analysis, an independent CFTC cross-check, and the rights limits on publishing derived results.

See the [research series](publication/RESEARCH_SERIES.md) for the papers and archive paths, and the [resume evidence register](RESUME_EVIDENCE.md) for exact claims and reproduction commands.
