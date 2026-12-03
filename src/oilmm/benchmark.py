"""Local timing and memory measurements for representative oil research operations."""

from datetime import datetime, timedelta, timezone
import platform
import resource
import statistics
from time import perf_counter_ns

import numpy as np

from .curves import Mark, as_of_curve
from .execution import Settings, futures_paths, registry, simulate_path
from .valuation import price


def benchmark() -> dict:
    contracts = registry(48)
    as_of = datetime(2030, 1, 2, 20, tzinfo=timezone.utc)
    marks = [Mark(symbol, as_of, as_of, 7400 + i) for i, symbol in enumerate(contracts)]
    paths, draws, access = futures_paths(58, 4, 48, "baseline")
    covariance = np.cov(np.diff(paths, axis=1).reshape(-1, 6).T)
    settings = Settings(6, 5, 16, 250, 750000, 16000000)
    tasks = {
        "bachelier_negative_future": (10000, lambda: price(-20, 0, .4, 35, .97, right="call", model="normal")),
        "dated_curve_as_of": (10000, lambda: as_of_curve(
            contracts, marks, benchmark="WTI", as_of=as_of, max_age=timedelta(hours=1))),
        "one_path_48_sessions": (30, lambda: simulate_path(
            paths[0], draws[0], access, contracts, settings, covariance, covariance, "factor")),
    }
    timings = {}
    for name, (repetitions, func) in tasks.items():
        func()
        samples = []
        for _ in range(5):
            start = perf_counter_ns()
            for _ in range(repetitions):
                func()
            samples.append((perf_counter_ns() - start) / repetitions)
        middle = statistics.median(samples)
        timings[name] = {"median_ns_per_call": middle, "calls_per_second": 1e9 / middle,
                         "samples_ns_per_call": samples, "repetitions_per_sample": repetitions}
    memory = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {"classification": "E", "platform": platform.platform(), "python": platform.python_version(),
            "process_peak_rss_kib": memory, "rss_units_platform": "Linux KiB", "timings": timings}
