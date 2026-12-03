# Methods and units

## Crude curve and cash flows

For independently quoted contracts, a calendar spread is the earlier dated settlement less the later dated settlement in USD/bbl. Positive near-minus-far indicates backwardation for that pair. Both observations must share an observation date, with common benchmark and ordered delivery months. Across benchmarks the observational spot differential is Brent minus WTI. It is not a futures spread. Forward interpolation is piecewise linear in explicit tenor, with no extrapolation.

The roll study marks the old contract from the previous date up to the roll date. Closing it and opening the new leg adds two costs. The new price starts the next day's P&L. Additive forward adjustment changes the analysis series by the outgoing price less the incoming price to preserve continuity. This adjustment is not a cash flow. Ratio adjustment needs both legs and subsequent prices positive. Dividing or logging negative futures is excluded.

For each contract the book stores signed quantity q and signed basis B in cents. An execution of d contracts at p integer cent-per-barrel ticks updates q to q+d and B to B+dpm, where m is the barrel multiplier. Fee cash is charged immediately. At the official daily settlement s, variation margin is qsm−B in cents. The book resets B to qsm with the existing position. This recognizes a round trip within the day even when q is zero at settlement. Mark-to-market equity adds only the unsettled difference to cash. Historical physically deliverable positions require a separate delivery or expiry procedure. The synthetic expiration entry accepts an explicit same-session published post-halt fix for a synthetic cash-settled contract.

## Curve and risk

PCA eigenvectors use pooled training dollar changes. Autoregression uses adjacent sessions only within each path. PCA reconstruction is descriptive, and price persistence is the distinct zero-change forecast baseline. Level/slope/curvature loadings are fixed by contract ordering. Integer static hedges are ranked using only training covariance. The hedge comparison excludes trading costs, while the market-making results include fees and forced closeout slippage.

Each synthetic quote is anchored to the preceding settlement and inventory, with a stipulated conditional fill probability exponential in quote distance. The next interval's synthetic execution mark is modeled by the next clearing price. The execution model considers sides in a fixed sequence and checks position and available capital on each sampled fill. No actual intraday price is asserted. Expected shortfall averages the worst ceil(0.05·n) path losses. Paired bootstrap resamples the same path indices for both policies.

## Option prices

For positive F and K, Black-76 discounts the standard lognormal expected payoff using d1 = log(F/K)/(σ√T)+σ√T/2 and d2 = d1−σ√T. Bachelier instead uses D[(F−K)Φ(d)+σN√T φ(d)] for a call, with d=(F−K)/(σN√T), and is defined for signed futures and strikes. Volatility σN is USD/bbl per square-root year. Black's σ is dimensionless annualized volatility. Put-call parity is D(F−K). Inversion brackets a nonnegative variance scale and refuses prices at or above the finite Black upper bound. European pricing does not model early exercise.

## Observational variance

Spot models forecast the square of the next signed USD/bbl change among matched dates. The training sample is 2019. Forecasts update causally on prior observations given an assumption that prior observations are usable. This is a current-vintage forecasting exercise rather than historical execution or an availability-certified backtest. Weekends and holiday gaps vary by observation pair. The floor of 1e-6 USD²/bbl² prevents division by zero in QLIKE. Persistence near zero is particularly floor-sensitive. GARCH uses Gaussian quasi-likelihood with positive variance and stationary constraints. Scores are descriptive.
