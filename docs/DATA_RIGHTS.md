# Data rights and attribution

Original project code uses [Apache-2.0](../LICENSE). The following source records keep their separate attribution and reuse terms.

| Material | Origin and distribution basis |
| --- | --- |
| WTI and Brent spot matrix and digitized table values | U.S. Energy Information Administration, Cushing WTI and Europe Brent daily spot price series. The 2019–2022 inputs were captured December 2, 2026. EIA authorizes reuse of its government data with attribution. FRED catalogs the two EIA series as public domain with citation requested. [EIA use policy](https://www.eia.gov/about/copyrights_reuse.php) · [WTI catalog](https://fred.stlouisfed.org/series/DCOILWTICO) · [Brent catalog](https://fred.stlouisfed.org/series/DCOILBRENTEU) |
| Archived stock-of-crude-oil vintage observations | U.S. Energy Information Administration Weekly Petroleum Status Report, Table 4, release dates in 2021–2022. The dataset contains selected government-reported numerical values and archive provenance. [EIA archive](https://www.eia.gov/petroleum/supply/weekly/archive/) · [Table sources](https://www.eia.gov/petroleum/supply/weekly/pdf/sources.pdf) |
| Three dates of May 2020 WTI and May–June spreads | Numeric observations from the November 23, 2020 CFTC staff interim report. [Report](https://www.cftc.gov/media/5296/InterimStaffReportNYMEX_WTICrudeOil/download) |
| Controlled execution and roll paths | Original seeded synthetic fixtures under the software license. |

Dated NYMEX and ICE quote, trade and settlement histories are user-supplied inputs. Obtain rights to use the files and to publish any derived research before including them in a distributed report or run. The signed historical settlement check is a limited revaluation, and the EIA research concerns cash observations. Historical futures execution requires a separate timestamped entitlement and validation.

Provider marks identify sources and instruments. The normalized publications contain attribution rather than provider visual branding.

## Historical-data pilot

Request exchange definitions, expiry timestamps, dated contract identifiers, trade and receipt clocks, and official source settlement or close designation. [CME DataMine](https://www.cmegroup.com/articles/faqs/access-to-cme-group-settlement-data-faq.html) and [ICE Brent historical data](https://databento.com/catalog/ifeu/IFEU.IMPACT/futures/BRN) are acquisition routes. An entitled settlement file supports mark analysis. Venue book and print data are a separate input for fill research. Confirm internal-use, collaborator-access and derived-publication rights for each dataset before relying on a trial or redistributing results.

The v0.5.2 archive includes the public EIA cash and inventory studies, CFTC anchors and generated controlled paths. The WTI reconstruction code is reproducible with independently authorized data. The associated NYMEX close inputs and private analysis are outside the public asset scope.
