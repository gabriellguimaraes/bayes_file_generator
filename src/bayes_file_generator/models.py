from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PriorSpec:
    kind: str
    lower: float
    upper: float


@dataclass(frozen=True)
class ParameterSpec:
    name: str
    prior: PriorSpec
    output_names: tuple[str, ...] = ()


@dataclass(frozen=True)
class BayesFileSet:
    name: str
    fixed_parameters: tuple[tuple[str, float], ...] = ()


@dataclass(frozen=True)
class SamplingConfig:
    method: str
    n_design_points: int
    sizes: tuple[int, ...] = ()
    optimization: str = "none"
    optimization_budget: int = 1000
    diagnostics: bool = False
    existing_design: Path | None = None
    existing_sizes: tuple[int, ...] = ()
    level_weights: tuple[float, ...] | None = None


@dataclass(frozen=True)
class AppConfig:
    config_path: Path
    output_dir: Path
    random_seed: int | None
    sampling: SamplingConfig
    parameters: tuple[ParameterSpec, ...]
    bayes_file_sets: tuple[BayesFileSet, ...] = ()


@dataclass(frozen=True)
class DesignPoint:
    index: int
    parameter_values: tuple[tuple[str, float], ...]
