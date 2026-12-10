from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import yaml

from .models import AppConfig, BayesFileSet, ParameterSpec, PriorSpec, SamplingConfig
from .lhs import DesignError, _validate_options, _validate_sizes

DEFAULT_OUTPUT_DIR = "output"
SUPPORTED_PRIOR = "uniform"
SUPPORTED_SAMPLING_METHOD = "latin_hypercube"


class ConfigError(ValueError):
    """Raised when the input config is missing required fields or values."""


def load_config(config_path: str | Path) -> AppConfig:
    config_file = Path(config_path).expanduser().resolve()

    try:
        with config_file.open("r", encoding="utf-8") as handle:
            raw_config = yaml.safe_load(handle)
    except FileNotFoundError as exc:
        raise ConfigError(f"Config file not found: {config_file}") from exc
    except (yaml.YAMLError, UnicodeError) as exc:
        raise ConfigError(f"Invalid YAML in config file: {config_file}") from exc
    except OSError as exc:
        raise ConfigError(f"Unable to read config file: {config_file}") from exc

    return parse_config(raw_config, config_file)


def parse_config(raw_config: Any, config_file: Path) -> AppConfig:
    config_data = _require_mapping(
        raw_config,
        "Top-level config",
        {"output_dir", "random_seed", "sampling", "parameters", "bayes_file_sets"},
    )

    output_dir_value = config_data.get("output_dir", DEFAULT_OUTPUT_DIR)
    output_dir = resolve_path(output_dir_value, base_dir=config_file.parent, field_name="output_dir")

    random_seed = config_data.get("random_seed")
    if random_seed is not None and not _is_int(random_seed):
        raise ConfigError("random_seed must be an integer when provided")

    sampling = _parse_sampling(config_data.get("sampling"), config_file.parent, random_seed)

    raw_parameters = _require_list(config_data.get("parameters"), "parameters")
    if not raw_parameters:
        raise ConfigError("parameters must contain at least one entry")

    seen_names: set[str] = set()
    output_names: set[str] = set()
    parameters: list[ParameterSpec] = []
    for index, raw_parameter in enumerate(raw_parameters):
        parameter = _parse_parameter(raw_parameter, index)
        if parameter.name in seen_names:
            raise ConfigError(f"Duplicate parameter name: {parameter.name}")
        seen_names.add(parameter.name)
        for output_name in parameter.output_names or (parameter.name,):
            if output_name in output_names:
                raise ConfigError(f"Duplicate output parameter name: {output_name}")
            output_names.add(output_name)
        parameters.append(parameter)

    file_sets: list[BayesFileSet] = []
    if "bayes_file_sets" in config_data:
        raw_sets = _require_list(config_data["bayes_file_sets"], "bayes_file_sets")
        if not raw_sets:
            raise ConfigError("bayes_file_sets must contain at least one entry when provided")
        set_names: set[str] = set()
        for index, raw_set in enumerate(raw_sets):
            file_set = _parse_file_set(raw_set, index, output_names)
            if file_set.name in set_names:
                raise ConfigError(f"Duplicate bayes file set name: {file_set.name}")
            set_names.add(file_set.name)
            file_sets.append(file_set)

    return AppConfig(
        config_path=config_file,
        output_dir=output_dir,
        random_seed=random_seed,
        sampling=sampling,
        parameters=tuple(parameters),
        bayes_file_sets=tuple(file_sets),
    )


def resolve_path(path_value: str | Path, *, base_dir: Path, field_name: str) -> Path:
    if not isinstance(path_value, (str, Path)):
        raise ConfigError(f"{field_name} must be a path string")

    if isinstance(path_value, str) and not path_value.strip():
        raise ConfigError(f"{field_name} must not be empty")
    if "\x00" in str(path_value):
        raise ConfigError(f"{field_name} must not contain a null character")
    try:
        return (base_dir / Path(path_value).expanduser()).resolve()
    except (RuntimeError, ValueError) as exc:
        raise ConfigError(f"Unable to resolve {field_name}: {path_value}") from exc


def _parse_sampling(raw_sampling: Any, base_dir: Path, seed: int | None) -> SamplingConfig:
    data = _require_mapping(raw_sampling, "sampling", {
        "method", "n_design_points", "sizes", "optimization", "optimization_budget",
        "diagnostics", "existing_design", "existing_sizes", "level_weights",
    })
    method = _require_string(data.get("method"), "sampling.method")
    diagnostics = data.get("diagnostics", False)
    if not isinstance(diagnostics, bool):
        raise ConfigError("sampling.diagnostics must be a boolean")
    if method == SUPPORTED_SAMPLING_METHOD:
        _require_mapping(data, "sampling", {"method", "n_design_points", "diagnostics"})
        count = _require_positive_int(data.get("n_design_points"), "sampling.n_design_points")
        return SamplingConfig(method, count, diagnostics=diagnostics)
    if method != "nested_latin_hypercube":
        raise ConfigError(f"Unsupported sampling method '{method}'")
    if "n_design_points" in data:
        raise ConfigError("Use sampling.sizes instead of n_design_points for nested designs")
    try:
        sizes = _validate_sizes(_require_list(data.get("sizes"), "sampling.sizes"))
        budget = data.get("optimization_budget", 1000)
        optimization, _ = _validate_options(
            data.get("optimization"), budget, data.get("level_weights"), sizes, seed
        )
        existing = None
        if "existing_design" in data:
            existing = resolve_path(data["existing_design"], base_dir=base_dir, field_name="sampling.existing_design")
        existing_sizes = ()
        if "existing_sizes" in data:
            if existing is None:
                raise ConfigError("sampling.existing_sizes requires existing_design")
            existing_sizes = _validate_sizes(_require_list(data["existing_sizes"], "sampling.existing_sizes"))
    except DesignError as exc:
        raise ConfigError(f"sampling: {exc}") from exc
    return SamplingConfig(
        method, sizes[-1], sizes, optimization, budget, diagnostics,
        existing, existing_sizes,
        tuple(float(w) for w in data["level_weights"]) if data.get("level_weights") is not None else None,
    )


def _parse_parameter(raw_parameter: Any, index: int) -> ParameterSpec:
    field_name = f"parameters[{index}]"
    parameter_data = _require_mapping(
        raw_parameter, field_name, {"name", "prior", "bounds", "output_names"}
    )

    name = _require_parameter_name(parameter_data.get("name"), f"{field_name}.name")
    if name == "index":
        raise ConfigError("Parameter name 'index' is reserved for the CSV index column")
    prior_kind = _require_string(parameter_data.get("prior"), f"parameters[{index}].prior")
    if prior_kind != SUPPORTED_PRIOR:
        raise ConfigError(
            f"Unsupported prior '{prior_kind}' for parameter '{name}'. Expected '{SUPPORTED_PRIOR}'."
        )

    lower, upper = _require_bounds(parameter_data.get("bounds"), f"parameters[{index}].bounds")
    output_names: tuple[str, ...] = ()
    if "output_names" in parameter_data:
        raw_names = _require_list(parameter_data["output_names"], f"{field_name}.output_names")
        if not raw_names:
            raise ConfigError(f"{field_name}.output_names must contain at least one name")
        output_names = tuple(
            _require_parameter_name(value, f"{field_name}.output_names[{i}]")
            for i, value in enumerate(raw_names)
        )

    return ParameterSpec(
        name=name,
        prior=PriorSpec(kind=prior_kind, lower=lower, upper=upper),
        output_names=output_names,
    )


def _parse_file_set(raw_set: Any, index: int, output_names: set[str]) -> BayesFileSet:
    field_name = f"bayes_file_sets[{index}]"
    data = _require_mapping(raw_set, field_name, {"name", "fixed_parameters"})
    name = _require_string(data.get("name"), f"{field_name}.name")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ConfigError(f"{field_name}.name must contain only letters, digits, '_' or '-'")

    raw_fixed = _require_list(data.get("fixed_parameters", []), f"{field_name}.fixed_parameters")
    fixed_parameters: list[tuple[str, float]] = []
    seen_names = set(output_names)
    for i, raw_parameter in enumerate(raw_fixed):
        parameter_field = f"{field_name}.fixed_parameters[{i}]"
        parameter = _require_mapping(raw_parameter, parameter_field, {"name", "value"})
        fixed_name = _require_parameter_name(parameter.get("name"), f"{parameter_field}.name")
        if fixed_name in seen_names:
            raise ConfigError(f"Duplicate or conflicting output parameter name in '{name}': {fixed_name}")
        seen_names.add(fixed_name)
        value = _require_finite_number(parameter.get("value"), f"{parameter_field}.value")
        fixed_parameters.append((fixed_name, value))
    return BayesFileSet(name=name, fixed_parameters=tuple(fixed_parameters))


def _require_mapping(value: Any, field_name: str, allowed_keys: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{field_name} must be a mapping")
    unknown = value.keys() - allowed_keys
    if unknown:
        raise ConfigError(f"Unknown keys in {field_name}: {', '.join(sorted(map(str, unknown)))}")
    return value


def _require_list(value: Any, field_name: str) -> list[Any]:
    if not isinstance(value, list):
        raise ConfigError(f"{field_name} must be a list")
    return value


def _require_string(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{field_name} must be a non-empty string")
    return value.strip()


def _require_parameter_name(value: Any, field_name: str) -> str:
    name = _require_string(value, field_name)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ConfigError(f"{field_name} must be a parameter identifier (letters, digits and '_')")
    return name


def _require_positive_int(value: Any, field_name: str) -> int:
    if not _is_int(value) or value <= 0:
        raise ConfigError(f"{field_name} must be a positive integer")
    return value


def _require_bounds(value: Any, field_name: str) -> tuple[float, float]:
    if not isinstance(value, list) or len(value) != 2:
        raise ConfigError(f"{field_name} must be a two-element list")

    lower, upper = (_require_finite_number(bound, field_name) for bound in value)
    if lower >= upper:
        raise ConfigError(f"{field_name} must contain an increasing [min, max] pair")
    if not math.isfinite(upper - lower):
        raise ConfigError(f"{field_name} span must be finite")
    return lower, upper


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_finite_number(value: Any, field_name: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ConfigError(f"{field_name} must contain a finite numeric value")
    try:
        number = float(value)
    except OverflowError as exc:
        raise ConfigError(f"{field_name} must contain a finite numeric value") from exc
    if not math.isfinite(number):
        raise ConfigError(f"{field_name} must contain a finite numeric value")
    return number
