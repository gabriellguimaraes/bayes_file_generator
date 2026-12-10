import math
from random import Random

import pytest

np = pytest.importorskip("numpy")

from bayes_file_generator import generate_nested_lhs
from bayes_file_generator.quality import _MetricCache, describe


def scalar_discrepancy(rows):
    n, d = len(rows), len(rows[0])
    first = math.fsum(math.prod(1 + abs(x - 0.5) / 2 - abs(x - 0.5)**2 / 2 for x in row) for row in rows)
    second = math.fsum(
        math.prod(1 + abs(x - 0.5) / 2 + abs(y - 0.5) / 2 - abs(x - y) / 2 for x, y in zip(a, b))
        for a in rows for b in rows
    )
    return (13 / 12)**d - 2 * first / n + second / n**2


def scalar_distance(rows):
    return min(math.dist(a, b) for i, a in enumerate(rows) for b in rows[i + 1:])


def test_discrepancy_matches_documented_scipy_reference():
    # SciPy qmc.discrepancy documentation's six-point, two-dimensional example.
    rows = [[(x - 0.5) / 6, (y - 0.5) / 6] for x, y in [(1, 3), (2, 6), (3, 2), (4, 5), (5, 1), (6, 4)]]
    report = describe(rows, [6])[0]
    assert report["centered_discrepancy"] == pytest.approx(0.008142039609053464, abs=1e-14)
    assert report["minimum_distance"] == pytest.approx(scalar_distance(rows))
    expected_corr = abs(float(np.corrcoef(np.array(rows), rowvar=False)[0, 1]))
    assert report["max_abs_correlation"] == pytest.approx(expected_corr)


@pytest.mark.parametrize("method", ["centered_discrepancy", "maximin"])
def test_cached_exchanges_match_independent_full_calculations(method):
    sizes = [4, 8, 16]
    rows = generate_nested_lhs(3, sizes, seed=3)
    cache = _MetricCache(rows, sizes, method)
    rng = Random(4)
    for iteration in range(50):
        start, stop = rng.choice([(0, 4), (4, 8), (8, 16)])
        i, j = rng.sample(range(start, stop), 2)
        dimension = rng.randrange(3)
        before = cache.x.copy()
        old_values = cache.values.copy()
        saved = cache.exchange(i, j, dimension)
        current = cache.x.tolist()
        for size in sizes:
            if size <= start:
                assert cache.values[size] == old_values[size]
            expected = scalar_discrepancy(current[:size]) if method == "centered_discrepancy" else scalar_distance(current[:size])
            assert cache.values[size] == pytest.approx(expected, abs=2e-13)
        if iteration % 2:
            cache.undo(i, j, dimension, saved)
            np.testing.assert_array_equal(cache.x, before)
            assert cache.values == old_values


@pytest.mark.parametrize("method", ["centered_discrepancy", "maximin"])
def test_reported_objective_matches_independent_calculation(method):
    sizes, weights = [4, 8, 16], [1, 2, 3]
    initial = generate_nested_lhs(3, sizes, seed=11)
    rows, report = generate_nested_lhs(3, sizes, seed=11, optimization=method,
        optimization_budget=100, level_weights=weights, return_diagnostics=True)
    metric = scalar_discrepancy if method == "centered_discrepancy" else scalar_distance
    expected = math.fsum(w / sum(weights) * metric(rows[:n]) / metric(initial[:n]) for n, w in zip(sizes, weights))
    assert report["optimization"]["initial_objective"] == pytest.approx(1)
    assert report["optimization"]["final_objective"] == pytest.approx(expected, abs=1e-12)


def test_final_verification_reverts_if_objective_has_drifted(monkeypatch):
    from bayes_file_generator import quality
    real_objective = quality._objective
    calls = 0

    def drifted_objective(*args):
        nonlocal calls
        calls += 1
        value = real_objective(*args)
        return value + 1 if calls == 2 else value

    monkeypatch.setattr(quality, "_objective", drifted_objective)
    original = generate_nested_lhs(2, [4, 8], seed=11)
    rows, report = generate_nested_lhs(2, [4, 8], seed=11, optimization="centered_discrepancy",
        optimization_budget=0, return_diagnostics=True)
    assert rows == original
    assert report["optimization"]["reverted_to_initial"]
    assert report["optimization"]["final_objective"] == report["optimization"]["initial_objective"]
