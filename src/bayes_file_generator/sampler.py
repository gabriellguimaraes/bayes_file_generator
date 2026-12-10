from __future__ import annotations

import math
from random import Random

from .models import AppConfig, DesignPoint, ParameterSpec


def sample_design_points(config: AppConfig) -> list[DesignPoint]:
    from .campaign import build_campaign
    points, _ = build_campaign(config)
    return points


def _latin_hypercube_samples(n_samples: int, n_dimensions: int, rng: Random, *, exact=False) -> list[list[float]]:
    columns: list[list[float]] = []

    for _ in range(n_dimensions):
        column = [
            _stratum_value(i, n_samples, rng.random()) if exact else (i + rng.random()) / n_samples
            for i in range(n_samples)
        ]
        rng.shuffle(column)
        columns.append(column)

    return [
        [columns[dimension_index][sample_index] for dimension_index in range(n_dimensions)]
        for sample_index in range(n_samples)
    ]


def _stratum_value(index: int, size: int, jitter: float) -> float:
    value = (index + jitter) / size
    # Correct only rounding of newly sampled coordinates, never imported points.
    for _ in range(4):
        stratum = math.floor(size * value)
        if stratum == index and value < 1:
            return value
        value = math.nextafter(value, -math.inf if stratum > index else math.inf)
    raise ValueError(f"Cannot represent a coordinate in stratum {index} of {size}")


def _scale_unit_value(unit_value: float, parameter: ParameterSpec) -> float:
    lower = parameter.prior.lower
    upper = parameter.prior.upper
    return lower + (upper - lower) * unit_value
