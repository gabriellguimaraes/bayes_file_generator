"""Map normalized designs to physical campaigns and load immutable campaign prefixes."""
from __future__ import annotations

import csv
import json
import math
import re
from random import Random
from typing import Any

from .generator import format_numeric_value
from .lhs import DesignError, _generate, validate_nested_lhs
from .models import AppConfig, DesignPoint
from .sampler import _latin_hypercube_samples, _scale_unit_value


def _configuration(config):
    return {
        "parameters": [
            {"name": p.name, "prior": p.prior.kind, "bounds": [p.prior.lower, p.prior.upper],
             "output_names": list(p.output_names or (p.name,))}
            for p in config.parameters
        ],
        "bayes_file_sets": [
            {"name": s.name, "fixed_parameters": [list(pair) for pair in s.fixed_parameters]}
            for s in config.bayes_file_sets
        ],
    }


def _physical_value(token):
    if not isinstance(token, str) or not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", token):
        raise DesignError("Physical values must be finite numeric tokens without whitespace")
    try:
        value = float(token)
    except ValueError as exc:
        raise DesignError(f"Invalid physical value: {token!r}") from exc
    if not math.isfinite(value):
        raise DesignError("Physical values must be finite")
    return value


def _validate_ids(ids, count):
    if not isinstance(ids, list) or len(ids) != count:
        raise DesignError("Point IDs must match the number of rows")
    if any(not isinstance(i, int) or isinstance(i, bool) or i < 0 for i in ids):
        raise DesignError("Point IDs must be nonnegative integers")
    if len(set(ids)) != count:
        raise DesignError("Point IDs must be unique")


def _load_checkpoint(path, config):
    try:
        with path.open(encoding="utf-8") as handle:
            state = json.load(handle)
        if type(state["version"]) is not int or state["version"] != 1:
            raise DesignError("Unsupported design checkpoint version")
        if state["configuration"] != _configuration(config):
            raise DesignError("Checkpoint parameter order, bounds, aliases, and file sets must match the configuration")
        if config.sampling.existing_sizes:
            raise DesignError("existing_sizes is for CSV imports; checkpoints supply their own nesting sizes")
        rows, ids, tokens, sizes = (state[k] for k in ("normalized", "point_ids", "physical_values", "sizes"))
        validate_nested_lhs(rows, sizes)
        if len(rows[0]) != len(config.parameters):
            raise DesignError("Checkpoint dimensionality does not match the parameters")
        _validate_ids(ids, len(rows))
        if not isinstance(tokens, list) or len(tokens) != len(rows):
            raise DesignError("Checkpoint physical rows must match normalized rows")
        for unit_row, row in zip(rows, tokens):
            if not isinstance(row, list) or len(row) != len(config.parameters):
                raise DesignError("Checkpoint physical rows have inconsistent dimensionality")
            for unit_value, token, parameter in zip(unit_row, row, config.parameters):
                physical = _physical_value(token)
                expected = _scale_unit_value(unit_value, parameter)
                # Permit output rounding and CSV inverse-transform roundoff, not approximate strata.
                roundoff = 4 * max(math.ulp(expected), math.ulp(physical),
                                   math.ulp(parameter.prior.lower), math.ulp(parameter.prior.upper))
                if physical != float(format_numeric_value(expected)) and abs(physical - expected) > roundoff:
                    raise DesignError("Checkpoint physical values disagree with normalized coordinates")
        return rows, ids, tokens, tuple(sizes)
    except DesignError:
        raise
    except (KeyError, TypeError, ValueError, UnicodeError) as exc:
        raise DesignError(f"Invalid design checkpoint: {path}: {exc}") from exc


def _load_csv(path, config):
    rows, ids, tokens = [], [], []
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle, strict=True)
            expected = ["index", *[p.name for p in config.parameters]]
            if next(reader, None) != expected:
                raise DesignError(f"CSV columns must be exactly {expected}")
            for line, row in enumerate(reader, 2):
                if len(row) != len(expected):
                    raise DesignError(f"CSV row {line} has the wrong number of columns")
                if not re.fullmatch(r"[0-9]+", row[0]):
                    raise DesignError(f"CSV row {line} needs a nonnegative integer index")
                try:
                    ids.append(int(row[0]))
                except ValueError as exc:
                    raise DesignError(f"CSV row {line} has an unsupported integer index") from exc
                physical = [_physical_value(token) for token in row[1:]]
                rows.append([
                    (value - p.prior.lower) / (p.prior.upper - p.prior.lower)
                    for value, p in zip(physical, config.parameters)
                ])
                tokens.append(row[1:])
    except (csv.Error, UnicodeError) as exc:
        raise DesignError(f"Invalid design CSV: {path}: {exc}") from exc
    _validate_ids(ids, len(rows))
    sizes = config.sampling.existing_sizes or (len(rows),)
    try:
        validate_nested_lhs(rows, sizes)
    except DesignError as exc:
        raise DesignError(
            f"Imported CSV is not an exact normalized LHC: {exc}. "
            "Check parameter bounds or use the original full-precision checkpoint; values will not be repaired."
        ) from exc
    return rows, ids, tokens, sizes


def build_campaign(config: AppConfig) -> tuple[list[DesignPoint], dict[str, Any]]:
    """Return physical DesignPoints and a JSON-compatible full-precision checkpoint."""
    sampling = config.sampling
    old_rows, ids, tokens, old_sizes = None, [], [], ()
    if sampling.existing_design is not None:
        source = sampling.existing_design
        if source.suffix.lower() == ".json":
            old_rows, ids, tokens, old_sizes = _load_checkpoint(source, config)
        elif source.suffix.lower() == ".csv":
            old_rows, ids, tokens, old_sizes = _load_csv(source, config)
        else:
            raise DesignError("existing_design must be a design_state.json checkpoint or a .csv design")
    if sampling.method == "latin_hypercube":
        rows = _latin_hypercube_samples(sampling.n_design_points, len(config.parameters), Random(config.random_seed))
        sizes = (len(rows),)
        validate_nested_lhs(rows, sizes)
        report = {"levels": [{"size": len(rows), "valid": True}], "optimization": None}
        if sampling.diagnostics:
            from .quality import describe
            report["levels"] = describe(rows, sizes)
    else:
        rows, report = _generate(
            len(config.parameters), sampling.sizes, config.random_seed, sampling.optimization,
            sampling.optimization_budget, sampling.level_weights, sampling.diagnostics,
            old_rows, old_sizes if old_rows is not None else None,
        )
        sizes = old_sizes + sampling.sizes
    frozen_count = len(ids)
    next_id = max(ids, default=-1) + 1
    ids = ids + list(range(next_id, next_id + len(rows) - frozen_count))
    points = []
    for i, row in enumerate(rows):
        if i < frozen_count:
            physical = [_physical_value(token) for token in tokens[i]]
        else:
            physical = [_scale_unit_value(value, p) for value, p in zip(row, config.parameters)]
            tokens.append([format_numeric_value(value) for value in physical])
        points.append(DesignPoint(ids[i], tuple((p.name, value) for p, value in zip(config.parameters, physical))))
    state = {
        "version": 1, "configuration": _configuration(config), "normalized": rows,
        "point_ids": ids, "physical_values": tokens, "sizes": list(sizes),
        "random_seed": config.random_seed, "diagnostics": report,
    }
    return points, state
