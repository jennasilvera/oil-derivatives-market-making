"""Chronological reconstruction of interior marks in a four-delivery-month curve."""

from collections import defaultdict
from datetime import date
from typing import Sequence

import numpy as np

from .spot_spread import block_ci


def reconstruction_study(days: Sequence[date], ticks: np.ndarray, *, train_through: date) -> dict:
    """Compare two training-fitted PCA factors against linear maturity interpolation."""
    if (ticks.shape != (len(days), 4) or ticks.dtype.kind != "i"
            or any(left >= right for left, right in zip(days, days[1:]))):
        raise ValueError("four signed integer close marks and strictly increasing dates are required")
    train = sum(day <= train_through for day in days)
    if train < 24 or len(days) - train < 24:
        raise ValueError("at least 24 curve observations are required on each side of the cutoff")

    prices = ticks.astype(float) / 100
    fit = prices[:train]
    center = fit.mean(axis=0)
    _, singular_values, components = np.linalg.svd(fit - center, full_matrices=False)
    if singular_values[1] < 1e-10:
        raise ValueError("training curve covariance needs at least two independent components")
    outer = [0, 3]
    inner = [1, 2]
    projection = components[:2, outer].T
    condition = float(np.linalg.cond(projection))
    if not np.isfinite(condition) or condition > 1e6:
        raise ValueError("outer marks do not identify the two training factors")
    test = prices[train:]
    coefficients = np.linalg.solve(projection, (test[:, outer] - center[outer]).T)
    pca = center[inner] + coefficients.T @ components[:2, inner]
    linear = test[:, :1] + (test[:, 3:4] - test[:, :1]) * np.array([1 / 3, 2 / 3])
    pca_losses = np.mean((pca - test[:, inner]) ** 2, axis=1)
    linear_losses = np.mean((linear - test[:, inner]) ** 2, axis=1)
    loss_difference = pca_losses - linear_losses

    by_year: dict[int, list[int]] = defaultdict(list)
    for index, day in enumerate(days[train:]):
        by_year[day.year].append(index)
    first_loadings, last_loadings = (
        np.linalg.svd(window - window.mean(axis=0), full_matrices=False)[2]
        for window in np.array_split(fit, 2)
    )
    subspace_cosines = np.linalg.svd(first_loadings[:2] @ last_loadings[:2].T, compute_uv=False)
    same_deliveries = np.array([
        a.month == b.month and a.year == b.year and (b - a).days <= 4
        for a, b in zip(days, days[1:])
    ])
    changes = np.diff(prices, axis=0)[same_deliveries]

    return {
        "scope": "Same-date held-out interior reconstruction. Observed outside legs are inputs.",
        "forecast_or_fill_claim": False,
        "units": "USD/bbl",
        "training_dates": [days[0].isoformat(), days[train - 1].isoformat()],
        "training_count": train,
        "holdout_dates": [days[train].isoformat(), days[-1].isoformat()],
        "holdout_count": len(test),
        "minimum_close_usd_per_barrel": float(prices.min()),
        "pca_training_variance_fraction": (singular_values**2 / np.sum(singular_values**2)).tolist(),
        "pca_training_half_subspace_cosines": subspace_cosines.tolist(),
        "outer_mark_pca_condition_number": condition,
        "pca_rmse": float(np.sqrt(pca_losses.mean())),
        "linear_rmse": float(np.sqrt(linear_losses.mean())),
        "pca_minus_linear_mean_squared_error": float(loss_difference.mean()),
        "pca_minus_linear_mse_block_ci95": {
            str(length): block_ci(loss_difference, length=length, draws=2000, seed=8132 + length)
            if 2 * length <= len(test) else None for length in (5, 20, 60)
        },
        "same_delivery_change_count": len(changes),
        "same_delivery_change_covariance": np.cov(changes, rowvar=False).tolist() if len(changes) >= 2 else None,
        "by_year": [
            {"year": year, "held_out_dates": len(indices),
             "pca_rmse": float(np.sqrt(pca_losses[indices].mean())),
             "linear_rmse": float(np.sqrt(linear_losses[indices].mean()))}
            for year, indices in by_year.items()
        ],
    }
