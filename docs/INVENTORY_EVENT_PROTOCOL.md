# EIA commercial crude inventory release study

## Design

The study covers every EIA Weekly Petroleum Status Report issued in calendar 2021 and 2022, the final two complete years of the existing 2019–2022 spot panel. It joins archived Table 4 commercial U.S. inventories excluding the Strategic Petroleum Reserve to matched daily WTI Cushing and Brent Europe spot observations. The archived release index determines publication dates, including holiday changes. Observation dates, publication dates and original receipt times are separate. The latter are unknown in the archive and the study uses date windows. In any timing-sensitive consumer, the conservative availability bound is the start of the next New York calendar day.

For each report, preserve the most recent week ending, the previous week and both stock levels as published in that report. Calculate the reported change from those two stock levels. The archived June 29, 2022 release combines the week ending June 17 and the week ending June 24. Keep both table vintages and count the shared release date once in the price-window study. Retain only single-report dates for a descriptive comparison by sign of weekly inventory change. No timestamped expectations are present.

## Windows and inference

Let spot observations at relative indices −2, −1, 0, +1 and +2 refer to the two prior joint dates, the exact release date, and the next two joint dates. Skip release dates without two observations on either side or without a joint observation on that date. Use signed dollar changes to preserve price units and behavior across zero. Compare each pair on its common eligible sample:

| Window | Endpoints | Calendar-day restriction |
| --- | --- | --- |
| Prior | −2 to −1 | Consecutive calendar dates |
| Release-date | −1 to 0 | Consecutive calendar dates |
| After release date | +1 to +2 | Consecutive calendar dates |
| Spanning release | −1 to +1 | Two calendar days |

The primary estimate is the mean paired difference of absolute WTI price changes on the release-date versus the prior window. Also report matched Brent and Brent-minus-WTI absolute changes, sensitivity using the strict post-release and spanning-release windows, and WTI signed changes by build/draw on single-report dates. For the two-day sensitivity, compare the absolute return per calendar day rather than mixing total one- and two-day magnitudes. Report 95% percentile confidence intervals from 8,000 circular moving-block draws of four successive paired release observations with a fixed seed. The 2- and 8-release blocks are sensitivity checks for the primary estimate. The chronological order and paired outcomes stay intact within every block. This is an association in archived daily observations. The uncertainty interval is conditional on the sample and dependence approximation. Macroeconomic news and other report contents can coincide with release dates. Daily spot data cannot identify minute-level returns, price discovery, liquidity effects, executable prices or causation.

## Additional sensitivity

After inspecting the original two-day comparison, add an exploratory equal-duration comparison of the spanning window with the change from the third prior joint date to the last prior joint date. Require two calendar days for both legs. Average the absolute net changes per calendar day. Retain the original sensitivity in the output to document the change in comparison. The magnitude of a net two-day move divided by two can be smaller than a typical daily move when the two daily changes offset. The primary one-day endpoint and its frozen sample are unchanged.
