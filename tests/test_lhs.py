from copy import deepcopy
from random import Random
import math
import sys

import pytest

from bayes_file_generator import DesignError, extend_lhs, generate_nested_lhs, validate_lhs, validate_nested_lhs
from bayes_file_generator.sampler import _latin_hypercube_samples, _stratum_value


@pytest.mark.parametrize("dimension,sizes", [
    (1, [1]), (1, [1, 2, 6, 12]), (3, [20, 60, 120, 480]),
    (11, [25, 50, 100, 200, 400]), (2, [50, 500]),
])
def test_exact_nested_designs(dimension, sizes):
    rows = generate_nested_lhs(dimension, sizes, seed=42)
    assert len(rows) == sizes[-1]
    assert all(len(row) == dimension for row in rows)
    validate_nested_lhs(rows, sizes)
    for n in sizes:
        for j in range(dimension):
            assert sorted(math.floor(n * row[j]) for row in rows[:n]) == list(range(n))


def test_first_level_and_unoptimized_prefixes_keep_existing_rng_behavior():
    rows = generate_nested_lhs(4, [5, 10, 30], seed=17)
    assert rows[:5] == _latin_hypercube_samples(5, 4, Random(17))
    assert rows[:10] == generate_nested_lhs(4, [5, 10], seed=17)
    assert rows == generate_nested_lhs(4, [5, 10, 30], seed=17)
    assert rows != generate_nested_lhs(4, [5, 10, 30], seed=18)


@pytest.mark.parametrize("sizes", [[], [0], [-1], [True], [1.5], [5, 5], [10, 5], [25, 100, 150, 200], None, "5"])
def test_invalid_sizes(sizes):
    with pytest.raises(DesignError):
        generate_nested_lhs(2, sizes)


@pytest.mark.parametrize("dimension", [0, -1, 1.5, True, None])
def test_invalid_dimension(dimension):
    with pytest.raises(DesignError, match="dimension"):
        generate_nested_lhs(dimension, [4])


@pytest.mark.parametrize("rows", [
    [], [[]], [[0.2], [0.4, 0.8]], [[float("nan")]], [[float("inf")]],
    [[-0.1]], [[1.0]], [[True]], [["0.2"]], [[0.1], [0.2]], [1, 2], None,
])
def test_invalid_existing_designs(rows):
    with pytest.raises(DesignError):
        validate_lhs(rows)
    with pytest.raises(DesignError):
        extend_lhs(rows, [8])


def test_extension_preserves_ordinary_and_nested_inputs():
    ordinary = _latin_hypercube_samples(5, 3, Random(3))
    before = deepcopy(ordinary)
    nested = extend_lhs(ordinary, [15, 30], seed=7)
    validate_nested_lhs(nested, [5, 15, 30])
    assert nested[:5] == before == ordinary
    again = extend_lhs(nested, [60, 120], seed=8, existing_sizes=[5, 15, 30])
    validate_nested_lhs(again, [5, 15, 30, 60, 120])
    assert again[:30] == nested
    assert again == extend_lhs(nested, [60, 120], seed=8, existing_sizes=[5, 15, 30])
    assert again != extend_lhs(nested, [60, 120], seed=9, existing_sizes=[5, 15, 30])
    again[0][0] = 0.99
    assert nested[0][0] == ordinary[0][0]


@pytest.mark.parametrize("sizes,existing_sizes", [([7], None), ([5], None), ([10], [2, 5]), ([10], [1]), ([10], [])])
def test_invalid_extension_sizes(sizes, existing_sizes):
    with pytest.raises(DesignError):
        extend_lhs(generate_nested_lhs(2, [5]), sizes, existing_sizes=existing_sizes)


@pytest.mark.parametrize("options", [
    {"optimization": "unknown"}, {"optimization_budget": -1}, {"optimization_budget": True},
    {"optimization_budget": 1.5}, {"level_weights": []}, {"level_weights": [1]},
    {"level_weights": [1, 0]}, {"level_weights": [1, float("nan")]},
    {"level_weights": [1, float("inf")]}, {"level_weights": [True, 1]},
    {"level_weights": "11"}, {"seed": True}, {"return_diagnostics": "yes"},
])
def test_invalid_options(options):
    with pytest.raises(DesignError):
        generate_nested_lhs(2, [4, 8], **options)


def test_optional_dependency_is_not_needed_for_construction(monkeypatch):
    monkeypatch.setitem(sys.modules, "numpy", None)
    rows = generate_nested_lhs(3, [4, 8], seed=2)
    validate_nested_lhs(extend_lhs(rows, [16]), [4, 8, 16])
    for options in ({"optimization": "maximin"}, {"return_diagnostics": True}):
        with pytest.raises(DesignError, match=r"\[optimization\]"):
            generate_nested_lhs(3, [4, 8], **options)


def test_new_coordinate_rounding_stays_in_its_stratum():
    for size in (3, 25, 400):
        for i in range(size):
            for jitter in (0.0, math.nextafter(1.0, 0.0)):
                x = _stratum_value(i, size, jitter)
                assert 0 <= x < 1
                assert math.floor(size * x) == i


@pytest.mark.parametrize("method", ["centered_discrepancy", "maximin"])
def test_joint_optimization_preserves_nesting_and_never_degrades(method):
    pytest.importorskip("numpy")
    options = dict(seed=42, optimization=method, optimization_budget=60, return_diagnostics=True)
    rows, report = generate_nested_lhs(11, [25, 50, 100, 200, 400], **options)
    validate_nested_lhs(rows, [25, 50, 100, 200, 400])
    assert (rows, report) == generate_nested_lhs(11, [25, 50, 100, 200, 400], **options)
    initial, final = (report["optimization"][k] for k in ("initial_objective", "final_objective"))
    assert final <= initial if method == "centered_discrepancy" else final >= initial
    assert len(report["levels"]) == 5


@pytest.mark.parametrize("method", ["centered_discrepancy", "maximin"])
def test_optimized_extension_freezes_existing_rows(method):
    pytest.importorskip("numpy")
    old = generate_nested_lhs(3, [4, 8], seed=8)
    before = deepcopy(old)
    result, report = extend_lhs(old, [16, 32], seed=9, optimization=method,
        existing_sizes=[4, 8], optimization_budget=80, level_weights=[1, 3], return_diagnostics=True)
    assert old == before == result[:8]
    validate_nested_lhs(result, [4, 8, 16, 32])
    assert report["optimization"]["sizes"] == [16, 32]
    assert [level["size"] for level in report["levels"]] == [4, 8, 16, 32]
    initial, final = (report["optimization"][k] for k in ("initial_objective", "final_objective"))
    assert final <= initial if method == "centered_discrepancy" else final >= initial


@pytest.mark.parametrize("method", ["centered_discrepancy", "maximin"])
def test_zero_budget_and_degenerate_levels(method):
    pytest.importorskip("numpy")
    rows, report = generate_nested_lhs(1, [1, 2, 4], seed=1, optimization=method,
        optimization_budget=0, return_diagnostics=True)
    assert rows == generate_nested_lhs(1, [1, 2, 4], seed=1)
    assert report["levels"][0]["minimum_distance"] is None
    assert report["levels"][0]["max_abs_correlation"] is None
    assert report["levels"][1]["max_abs_correlation"] == 0
    singleton, singleton_report = generate_nested_lhs(2, [1], seed=1,
        optimization=method, return_diagnostics=True)
    assert singleton == generate_nested_lhs(2, [1], seed=1)
    assert singleton_report["optimization"]["attempted_exchanges"] == 0
    if method == "maximin":
        assert singleton_report["optimization"]["final_objective"] is None


def test_numpy_inputs_are_copied():
    np = pytest.importorskip("numpy")
    original = np.array(generate_nested_lhs(2, [4], seed=3))
    before = original.copy()
    extended = extend_lhs(original, [8], seed=4)
    assert extended[:4] == before.tolist()
    np.testing.assert_array_equal(original, before)
