"""Optional NumPy quality metrics and bounded, block-preserving exchanges."""
from __future__ import annotations

import math

from .lhs import DesignError


def require_numpy():
    try:
        import numpy as np
    except ImportError as exc:
        raise DesignError(
            "Optimization and numerical diagnostics require NumPy. "
            "Install with: python -m pip install 'bayes-file-generator[optimization]' "
            "(or '.[optimization]' from the checkout)"
        ) from exc
    return np


def _pair_rows(x, indices, method):
    np = require_numpy()
    result = np.ones((len(indices), len(x))) if method == "centered_discrepancy" else np.zeros((len(indices), len(x)))
    for j in range(x.shape[1]):
        left, right = x[indices, j, None], x[None, :, j]
        if method == "centered_discrepancy":
            result *= 1 + 0.5 * abs(left - 0.5) + 0.5 * abs(right - 0.5) - 0.5 * abs(left - right)
        else:
            result += (left - right) ** 2
    if method == "maximin":
        result[np.arange(len(indices)), indices] = np.inf
    return result


def _point_terms(x):
    np = require_numpy()
    centered = abs(x - 0.5)
    return np.prod(1 + 0.5 * centered - 0.5 * centered**2, axis=1)


class _MetricCache:
    """One pair matrix shared by all prefixes; swaps touch two rows/columns."""

    def __init__(self, rows, sizes, method):
        np = require_numpy()
        self.x = np.array(rows, dtype=float, copy=True)
        self.sizes = tuple(sizes)
        self.method = method
        n = len(self.x)
        self.pairs = np.empty((n, n))
        for start in range(0, n, 64):
            indices = np.arange(start, min(start + 64, n))
            self.pairs[indices] = _pair_rows(self.x, indices, method)
        if method == "centered_discrepancy":
            self.terms = _point_terms(self.x)
            self.sums = {size: (float(self.terms[:size].sum()), float(self.pairs[:size, :size].sum())) for size in sizes}
        self.values = {size: self._value(size) for size in sizes}

    def _value(self, size):
        if self.method == "maximin":
            return None if size == 1 else math.sqrt(max(0.0, float(self.pairs[:size, :size].min())))
        terms, pairs = self.sums[size]
        try:
            value = (13 / 12) ** self.x.shape[1] - 2 * terms / size + pairs / size**2
        except OverflowError as exc:
            raise DesignError("Centered discrepancy overflowed at this dimensionality") from exc
        if not math.isfinite(value):
            raise DesignError("Centered discrepancy is not finite at this dimensionality")
        return max(0.0, value)

    def exchange(self, i, j, dimension):
        old_rows = self.pairs[[i, j]].copy()
        old_values = self.values.copy()
        old_sums = self.sums.copy() if self.method == "centered_discrepancy" else None
        old_terms = self.terms[[i, j]].copy() if old_sums is not None else None
        self.x[i, dimension], self.x[j, dimension] = self.x[j, dimension], self.x[i, dimension]
        new_rows = _pair_rows(self.x, [i, j], self.method)
        if old_sums is not None:
            self.terms[[i, j]] = _point_terms(self.x[[i, j]])
            delta = new_rows - old_rows
            term_delta = float(self.terms[[i, j]].sum() - old_terms.sum())
            for size in self.sizes:
                if size <= max(i, j):
                    continue
                # Changed rows and columns count diagonals once and the cross pair twice.
                pair_delta = 2 * float(delta[:, :size].sum()) - delta[0, i] - delta[1, j] - 2 * delta[0, j]
                terms, pairs = self.sums[size]
                self.sums[size] = (terms + term_delta, pairs + float(pair_delta))
        self.pairs[[i, j]] = new_rows
        self.pairs[:, [i, j]] = new_rows.T
        for size in self.sizes:
            if size > max(i, j):
                self.values[size] = self._value(size)
        return old_rows, old_values, old_sums, old_terms

    def undo(self, i, j, dimension, saved):
        rows, self.values, sums, terms = saved
        self.x[i, dimension], self.x[j, dimension] = self.x[j, dimension], self.x[i, dimension]
        self.pairs[[i, j]] = rows
        self.pairs[:, [i, j]] = rows.T
        if sums is not None:
            self.sums = sums
            self.terms[[i, j]] = terms


def _objective(values, references, weights, sizes):
    active = [(size, weight) for size, weight in zip(sizes, weights) if references[size] is not None]
    if not active:
        return None
    total = math.fsum(weight for _, weight in active)
    return math.fsum(
        weight / total * values[size] / (references[size] if references[size] > 0 else 1.0)
        for size, weight in active
    )


def optimize(rows, sizes, frozen_count, method, budget, weights, rng):
    cache = _MetricCache(rows, sizes, method)
    references = cache.values.copy()
    initial = _objective(references, references, weights, sizes)
    current = initial
    start = frozen_count
    blocks = []
    for stop in sizes:
        if stop - start >= 2:
            blocks.append((start, stop))
        start = stop
    accepted = 0
    attempted = 0
    if blocks and initial is not None:
        for _ in range(budget):
            start, stop = rng.choice(blocks)
            i, j = rng.sample(range(start, stop), 2)
            dimension = rng.randrange(cache.x.shape[1])
            saved = cache.exchange(i, j, dimension)
            candidate = _objective(cache.values, references, weights, sizes)
            improved = candidate < current if method == "centered_discrepancy" else candidate > current
            attempted += 1
            if improved:
                current = candidate
                accepted += 1
            else:
                cache.undo(i, j, dimension, saved)
    result = cache.x.tolist()
    del cache  # Do not hold two full pair matrices during the independent check.
    final_cache = _MetricCache(result, sizes, method)
    final = _objective(final_cache.values, references, weights, sizes)
    reverted = initial is not None and (final > initial if method == "centered_discrepancy" else final < initial)
    if reverted:
        result = [row[:] for row in rows]
        final = initial
    return result, {
        "method": method, "initial_objective": initial, "final_objective": final,
        "reference_values": [references[size] for size in sizes],
        "sizes": list(sizes), "level_weights": list(weights),
        "attempted_exchanges": attempted, "accepted_exchanges": accepted,
        "reverted_to_initial": reverted,
    }


def describe(rows, sizes):
    np = require_numpy()
    cache = _MetricCache(rows, sizes, "centered_discrepancy")
    discrepancies = cache.values.copy()
    del cache
    cache = _MetricCache(rows, sizes, "maximin")
    reports = []
    for size in sizes:
        if size == 1:
            correlation = None
        elif cache.x.shape[1] == 1:
            correlation = 0.0
        else:
            correlations = np.abs(np.corrcoef(cache.x[:size], rowvar=False))
            np.fill_diagonal(correlations, 0.0)
            correlation = float(correlations.max())
        reports.append({
            "size": size, "valid": True, "centered_discrepancy": discrepancies[size],
            "minimum_distance": cache.values[size], "max_abs_correlation": correlation,
        })
    return reports
