# Crude oil derivatives research charter

## Research questions and evidence

The primary question is whether causal, curve-factor-aware quoting reduces 95% terminal expected shortfall by at least USD 250 relative to symmetric quoting under the **baseline synthetic market**. The alternative is positive reduction. Evaluate on held-out paired paths, use 2,000 paired path bootstrap draws, and require the confidence interval for alternative minus baseline to lie below zero. Expected shortfall uses the worst ceil(5% of paths) terminal losses, with the same count in each cell. This is a conditional Class D execution test. Preserve favorable and adverse outcomes. Differences across other regimes and policies are descriptive ablations, without multiple-testing claims.

Independent questions cover spot benchmark dislocations (Class A), synthetic curve reconstruction and out-of-sample change forecasting (Class D), and pricing, hedging and ledger validation for signed prices (Class E/D). The empirical spot window is 2019–2022, chosen to span the 2020 dislocation and 2022 disruptions. Use common dated records with both benchmarks. Report the annual distribution of the Brent-minus-WTI cash spread and the April 2020 event, without inferring futures P&L, causality, contemporaneous publication availability or inventory surprises.

## Simulation methodology

Six synthetic contracts represent three curve tenors across WTI and Brent. Shared innovations create level, slope and benchmark basis shocks. The study compares symmetric, inventory-aware, factor-aware, cross-contract-aware and event-sensitive policies. The common shocks and fill uniforms are reused across policies on each path. Orders are single-session simulated quotes. End-of-session prices drive the next decisions and cannot enter an existing quote. Use fixed synthetic tick, contract multiplier, fee, position and margin parameters in the config. Conservative probabilities and trade prices are modeling assumptions. They do not reconstruct queues or tradeable historical liquidity.

Train curve factors and transformed forecasting parameters on a disjoint synthetic path sample. Use plus/minus dollar-per-barrel changes so zero and negative prices remain defined. Benchmark persistence with train-only autoregression of changes; compare PCA reconstruction and fixed economics-inspired loadings. Hedging minimizes train-estimated variance under integer quantity constraints. The lot-level execution book tracks signed cash variation margin with zero premium funding, plus fees and closeout costs. Variation margin on closed as well as open transactions reconciles by independent signed-flow reconstruction. Margin is a stipulated estimate, not an exchange schedule.

The empirical futures, spread and event-replay gates await timestamped, licensed NYMEX and ICE prices, exchange calendars and inventory release vintages. No NYMEX or ICE raw feeds are included. Limit conclusions accordingly.

## Valuation and independent controls

Bachelier uses arithmetic futures prices and permits negative prices. Black-76 requires strictly positive futures and strike, with explicit failure for nonpositive values. Verify parity, normal implied-volatility round trips, Greeks and negative-price paths. Compare finite-difference deltas and independent put/call identities. Dated, exact settlement fixes are necessary to close synthetic research inventory. Physical NYMEX delivery and ICE EFP are outside the ledger's covered execution scope.

## Literature and source record

For the spot–futures connection, financing and storage raise carrying cost and convenience yield lowers it under the frictionless positive-price storage relationship. Capacity, transport, delivery timing and short-sale constraints limit it. Crude benchmarks differ in location and delivery context. Options on futures distinguish volatility units and distribution assumptions. A price spread is exposure to both legs, even if the position is delta-neutral to one estimated level factor.

- Fischer Black. “The Pricing of Commodity Contracts,” 1976. [Journal of Financial Economics](https://doi.org/10.1016/0304-405X(76)90024-6).
- Eduardo Schwartz. “The Stochastic Behavior of Commodity Prices,” 1997. [Journal of Finance](https://doi.org/10.1111/j.1540-6261.1997.tb02721.x).
- Eduardo Schwartz and James Smith. “Short-Term Variations and Long-Term Dynamics in Commodity Prices,” 2000. [Management Science](https://doi.org/10.1287/mnsc.46.7.893.12034).
- U.S. Energy Information Administration, petroleum spot pages and release schedule. See [data provenance](DATA_AND_SPECIFICATIONS.md).
