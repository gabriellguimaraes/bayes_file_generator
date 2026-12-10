"""Exact nested Latin hypercubes in normalized coordinates (no NumPy required)."""
from __future__ import annotations

import math
from numbers import Real
from random import Random
from typing import Sequence

from .sampler import _latin_hypercube_samples, _stratum_value


class DesignError(ValueError):
    """Invalid design, refinement, or optimization request."""


def _positive_int(value, name):
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise DesignError(f"{name} must be a positive integer")
    return value


def _validate_sizes(sizes, previous=None):
    if isinstance(sizes, (str, bytes)):
        raise DesignError("sizes must be a nonempty sequence of positive integers")
    try:
        sizes = tuple(sizes)
    except TypeError as exc:
        raise DesignError("sizes must be a nonempty sequence of positive integers") from exc
    if not sizes:
        raise DesignError("sizes must contain at least one level")
    for size in sizes:
        _positive_int(size, "design size")
        if previous is not None and (size <= previous or size % previous):
            raise DesignError(
                f"Size {size} must be an integer multiple of {previous}, with refinement factor >= 2"
            )
        previous = size
    return sizes


def _copy_design(design):
    try:
        rows = [list(row) for row in design]
    except TypeError as exc:
        raise DesignError("design must be a nonempty rectangular matrix") from exc
    if not rows or not rows[0]:
        raise DesignError("design must have at least one point and one dimension")
    dimension = len(rows[0])
    for i, row in enumerate(rows):
        if len(row) != dimension:
            raise DesignError(f"Row {i} has inconsistent dimensionality")
        for j, value in enumerate(row):
            if isinstance(value, bool) or not isinstance(value, Real):
                raise DesignError(f"Coordinate ({i}, {j}) must be a finite number in [0, 1)")
            try:
                value = float(value)
            except OverflowError as exc:
                raise DesignError(f"Coordinate ({i}, {j}) is not finite") from exc
            if not math.isfinite(value) or not 0 <= value < 1:
                raise DesignError(f"Coordinate ({i}, {j}) must be finite and in [0, 1)")
            row[j] = value
    return rows


def _validate_prefix(rows, size):
    for j in range(len(rows[0])):
        occupied = {math.floor(size * rows[i][j]) for i in range(size)}
        if len(occupied) != size or min(occupied) < 0 or max(occupied) >= size:
            raise DesignError(f"Level {size}, dimension {j}: expected exactly one point per stratum")


def validate_lhs(design: Sequence[Sequence[float]]) -> None:
    """Raise DesignError unless every column occupies every stratum exactly once."""
    rows = _copy_design(design)
    _validate_prefix(rows, len(rows))


def validate_nested_lhs(design: Sequence[Sequence[float]], sizes: Sequence[int]) -> None:
    """Validate all prefix levels; the last size must equal the matrix row count."""
    rows = _copy_design(design)
    sizes = _validate_sizes(sizes)
    if sizes[-1] != len(rows):
        raise DesignError("The final nesting size must equal the number of design rows")
    for size in sizes:
        _validate_prefix(rows, size)


def _validate_options(optimization, budget, weights, sizes, seed):
    method = "none" if optimization is None else optimization
    if not isinstance(method, str) or method not in ("none", "centered_discrepancy", "maximin"):
        raise DesignError("optimization must be none, centered_discrepancy, or maximin")
    if not isinstance(budget, int) or isinstance(budget, bool) or budget < 0:
        raise DesignError("optimization_budget must be a nonnegative integer")
    if seed is not None and (not isinstance(seed, int) or isinstance(seed, bool)):
        raise DesignError("seed must be an integer or None")
    if weights is None:
        weights = [1.0] * len(sizes)
    try:
        if isinstance(weights, (str, bytes)) or len(weights) != len(sizes):
            raise DesignError("level_weights must have one positive finite value per requested size")
        if any(isinstance(w, bool) or not isinstance(w, Real) for w in weights):
            raise DesignError("level_weights must contain positive finite numbers")
        weights = [float(w) for w in weights]
    except (TypeError, OverflowError) as exc:
        raise DesignError("level_weights must contain positive finite numbers") from exc
    if any(not math.isfinite(w) or w <= 0 for w in weights):
        raise DesignError("level_weights must contain positive finite numbers")
    # Scale before summing to avoid overflow for large, otherwise valid weights.
    largest = max(weights)
    weights = [w / largest for w in weights]
    if any(w == 0 for w in weights):
        raise DesignError("level_weights have an unrepresentable relative scale")
    total = math.fsum(weights)
    return method, tuple(w / total for w in weights)


def _refine(rows, size, rng):
    old_size, dimension = len(rows), len(rows[0])
    columns = []
    for j in range(dimension):
        occupied = {math.floor(size * row[j]) for row in rows}
        if len(occupied) != old_size:
            raise DesignError(f"Existing points collide at refinement size {size}, dimension {j}")
        empty = [stratum for stratum in range(size) if stratum not in occupied]
        rng.shuffle(empty)
        columns.append([_stratum_value(i, size, rng.random()) for i in empty])
    rows.extend([list(row) for row in zip(*columns)])
    _validate_prefix(rows, size)


def _generate(dimension, sizes, seed, optimization, budget, weights, diagnostics,
              existing=None, existing_sizes=None):
    dimension = _positive_int(dimension, "dimension")
    frozen = _copy_design(existing) if existing is not None else []
    previous_sizes = ()
    if frozen:
        previous_sizes = _validate_sizes(existing_sizes if existing_sizes is not None else [len(frozen)])
        validate_nested_lhs(frozen, previous_sizes)
    sizes = _validate_sizes(sizes, len(frozen) if frozen else None)
    method, weights = _validate_options(optimization, budget, weights, sizes, seed)
    if not isinstance(diagnostics, bool):
        raise DesignError("diagnostics must be a boolean")
    if method != "none" or diagnostics:
        from .quality import require_numpy
        require_numpy()  # Fail before construction if the optional extra is missing.
    rng = Random(seed)
    if frozen:
        rows = [row[:] for row in frozen]
        targets = sizes
    else:
        rows = _latin_hypercube_samples(sizes[0], dimension, rng, exact=True)
        _validate_prefix(rows, sizes[0])
        targets = sizes[1:]
    for size in targets:
        _refine(rows, size, rng)

    all_sizes = previous_sizes + sizes
    optimization_report = None
    if method != "none":
        from .quality import optimize
        rows, optimization_report = optimize(rows, sizes, len(frozen), method, budget, weights, rng)
    validate_nested_lhs(rows, all_sizes)
    if rows[:len(frozen)] != frozen:
        raise DesignError("Extension changed existing points")
    if method != "none" or diagnostics:
        from .quality import describe
        levels = describe(rows, all_sizes)
    else:
        levels = [{"size": size, "valid": True} for size in all_sizes]
    return rows, {"levels": levels, "optimization": optimization_report}


def generate_nested_lhs(
    dimension: int,
    sizes: Sequence[int],
    seed: int | None = None,
    optimization: str | None = None,
    *,
    optimization_budget: int = 1000,
    level_weights: Sequence[float] | None = None,
    return_diagnostics: bool = False,
) -> list[list[float]] | tuple[list[list[float]], dict[str, object]]:
    """Generate normalized prefix-nested LHCs; optionally return (rows, report)."""
    rows, report = _generate(dimension, sizes, seed, optimization, optimization_budget,
                             level_weights, return_diagnostics)
    return (rows, report) if return_diagnostics else rows


def extend_lhs(
    existing_design: Sequence[Sequence[float]],
    sizes: Sequence[int],
    seed: int | None = None,
    optimization: str | None = None,
    *,
    existing_sizes: Sequence[int] | None = None,
    optimization_budget: int = 1000,
    level_weights: Sequence[float] | None = None,
    return_diagnostics: bool = False,
) -> list[list[float]] | tuple[list[list[float]], dict[str, object]]:
    """Append to an exact LHC, preserving every existing coordinate and row order."""
    existing = _copy_design(existing_design)
    rows, report = _generate(len(existing[0]), sizes, seed, optimization, optimization_budget,
                             level_weights, return_diagnostics, existing, existing_sizes)
    return (rows, report) if return_diagnostics else rows
