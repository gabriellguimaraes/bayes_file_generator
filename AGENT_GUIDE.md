# bayes_file_generator: guide for coding agents

How to use this library (version 0.1.0) without reading its source. Every snippet and command
below was run. The README has the longer explanations (section 10).

## 1. What it is for

- Latin hypercube (LHS) designs in normalized coordinates `[0, 1)`: plain, nested (each listed
  prefix is an exact LHS), extended (rows appended, old rows untouched), optionally optimized,
  with exact validation and quality diagnostics.
- iEBE-MUSIC inputs from a YAML config: `design_points.csv`, a full-precision
  `design_state.json` checkpoint, and `bayes_file_<ID>.dat` per point and file set.
- It does not run simulations, support non-uniform priors or log scales, or configure iEBE
  (a set folder named `urqmd` does not select the afterburner).

## 2. Install and import

```bash
pip install -e '/path/to/bayes_file_generator[optimization]'   # extra = NumPy
# requirements.txt line: -e /path/to/bayes_file_generator[optimization]
```

- Runtime dependency: PyYAML. NumPy (extra `optimization`) is needed only for optimization and
  diagnostics; without it those calls raise `DesignError` naming `[optimization]`.
- Public names (`__all__`): `generate_nested_lhs`, `extend_lhs`, `validate_lhs`,
  `validate_nested_lhs`, `DesignError`, `run_generation`, `__version__`. Also useful:
  `bayes_file_generator.config.ConfigError` (a `ValueError`, raised for bad configs).
- CLI: `bayes-file-generator CONFIG.yaml [-o OUTPUT_DIR]`, same as
  `python -m bayes_file_generator`. Success prints `Wrote <dir>/design_points.csv and N bayes
  files.` A config, design or file error prints `Error: ...` to stderr and exits 1.

## 3. Concepts

- **Rows.** Functions return a `list` of rows, each a `list` of floats in `[0, 1)`. Map `u`
  to a range yourself: `lo + u * (hi - lo)` (the only map the YAML path applies), or
  `exp(log(lo) + u * (log(hi) - log(lo)))` for a log scale.
- **Exact LHS.** With `n` rows, every column has one point in each stratum `[k/n, (k+1)/n)`.
  Validation is exact, with no tolerance.
- **Nested.** `sizes=[25, 50, 100]` gives 100 rows; `rows[:25]`, `rows[:50]` and `rows[:100]`
  are each an exact LHS. Each size is an integer multiple of the previous one, factor >= 2:
  `[20, 60, 120, 480]` is valid, `[25, 100, 150]` is not. `sizes=[n]` is a plain LHS.
- **Extension.** `extend_lhs` (YAML: `sampling.existing_design`) keeps existing rows and their
  order and appends rows. The first new size must be a multiple (>= 2x) of the row count.
- **Optimization.** `"none"` (default, same as `None`), `"maximin"` (maximize the smallest
  pairwise distance) or `"centered_discrepancy"` (minimize it). A step swaps one coordinate
  between two rows of one increment block, so levels stay exact, and is kept only if the
  weighted objective improves. `optimization_budget` (default 1000) counts attempted swaps;
  `level_weights` has one positive number per requested size (default equal). Extensions
  move only new rows.
- **Determinism.** Same inputs and integer `seed` give the same rows; `seed=None` does not.
  Optimized results repeat only in the same numerical environment (NumPy version).

## 4. Recipes

### 4.1 Plain LHS
```python
from bayes_file_generator import generate_nested_lhs, validate_lhs
rows = generate_nested_lhs(3, [10], seed=1)   # 10 points in 3 dimensions
validate_lhs(rows)                            # None: one point per stratum in every column
```

### 4.2 Nested design and its parts
```python
from bayes_file_generator import generate_nested_lhs, validate_lhs, validate_nested_lhs
sizes = [25, 50, 100]
rows = generate_nested_lhs(5, sizes, seed=7, optimization="maximin")
validate_nested_lhs(rows, sizes)
levels = {n: rows[:n] for n in sizes}                    # each prefix is an exact LHS
starts = [0, *sizes[:-1]]
increments = [rows[a:b] for a, b in zip(starts, sizes)]  # rows 0-24, 25-49, 50-99
```
An increment such as `rows[25:50]` is guaranteed to be an LHS by itself only for factor 2.

### 4.3 Extend a design
```python
from bayes_file_generator import extend_lhs, generate_nested_lhs, validate_nested_lhs
sizes = [25, 50, 100]
rows = generate_nested_lhs(5, sizes, seed=7)
bigger = extend_lhs(rows, [200, 400], seed=8, existing_sizes=sizes)
assert bigger[:100] == rows          # existing rows unchanged, same order
validate_nested_lhs(bigger, sizes + [200, 400])
```
Without `existing_sizes`, the old rows count as one level of their full size.

### 4.4 Validate
```python
from bayes_file_generator import DesignError, validate_lhs, validate_nested_lhs
validate_lhs([[0.1, 0.6], [0.7, 0.2]])                 # returns None
try:
    validate_nested_lhs([[0.1], [0.3]], [1, 2])        # level 2: both points in stratum 0
except DesignError as exc:                             # DesignError is a ValueError
    print(exc)    # Level 2, dimension 0: expected exactly one point per stratum
```

### 4.5 Diagnostics (needs NumPy)
```python
from bayes_file_generator import generate_nested_lhs
rows, report = generate_nested_lhs(5, [25, 50], seed=7, optimization="maximin",
                                   optimization_budget=500, return_diagnostics=True)
for level in report["levels"]:
    print(level)    # size, valid, centered_discrepancy, minimum_distance, max_abs_correlation
print(report["optimization"])   # None when optimization is "none"
```
Optimization keys: `method`, `initial_objective` (1.0: metrics are divided by the initial
design's), `final_objective` (maximin: higher is better; discrepancy: lower), `reference_values`,
`sizes`, `level_weights`, `attempted_exchanges`, `accepted_exchanges`, `reverted_to_initial`.

### 4.6 Map to physical ranges and write design.csv
```python
import csv
import math
from bayes_file_generator import generate_nested_lhs

ranges = {"R_n": (6.4, 7.0), "a_n": (0.45, 0.65), "eta_s": (1e-3, 1e-1)}
log_scaled = {"eta_s"}      # the library has no log option: map it yourself
sizes = [25, 50]
rows = generate_nested_lhs(len(ranges), sizes, seed=2026, optimization="maximin")
def to_physical(u, lo, hi, log=False):
    if log:
        return math.exp(math.log(lo) + u * (math.log(hi) - math.log(lo)))
    return lo + u * (hi - lo)
with open("design.csv", "w", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow(["design_id", "level", *ranges])
    for i, row in enumerate(rows):
        level = next(n for n in sizes if i < n)     # smallest prefix containing row i
        values = [to_physical(u, lo, hi, name in log_scaled)
                  for u, (name, (lo, hi)) in zip(row, ranges.items())]
        writer.writerow([i, level, *map(repr, values)])  # repr keeps full precision
```
To extend later you need the exact normalized `rows`: save them too (for example as JSON).

### 4.7 YAML and CLI with the shipped examples
Their `output_dir` is `../output/<name>` relative to the config file: copy them out first.
```bash
mkdir work && cd work && cp -r /path/to/bayes_file_generator/examples .
bayes-file-generator examples/basic_config.yaml    # output/basic: 4 points, flat bayes_files/
bayes-file-generator examples/nested.yaml          # output/nested: 400 points, levels 25..400
bayes-file-generator examples/extend_nested.yaml   # output/extended: 1600 points, first 400 kept
bayes-file-generator examples/iebe_11d.yaml -o output/my_design   # 3 sets x 256 files
```
`output/basic/design_points.csv` starts `index,QsmuRatio,T_freeze` / `0,0.708085442998,...`;
`output/basic/bayes_files/bayes_file_0.dat` is `QsmuRatio 0.708085442998` and
`T_freeze 0.136866773295` on two lines. `extend_nested.yaml` needs `nested.yaml` run first.

### 4.8 iEBE-MUSIC bayes files for your own design
`design.yaml`:
```yaml
output_dir: runs/design_v1        # relative to this file
random_seed: 2026
sampling:
  method: nested_latin_hypercube
  sizes: [20, 40]
  optimization: maximin             # needs NumPy
  optimization_budget: 2000
  diagnostics: true
parameters:
  - name: tau0
    prior: uniform
    bounds: [0.2, 0.8]
    output_names: [maxtime, Initial_time_tau_0]
  - name: T_freeze
    prior: uniform
    bounds: [0.135, 0.165]
bayes_file_sets:
  - name: no_afterburner
    fixed_parameters:
      - name: perform_decays
        value: 0
  - name: urqmd
```
`bayes-file-generator design.yaml` writes 80 files (40 points x 2 sets).
`runs/design_v1/bayes_files/no_afterburner/bayes_file_0.dat`:
```text
perform_decays 0
maxtime 0.734502840586
Initial_time_tau_0 0.734502840586
T_freeze 0.15540024787
```
`urqmd/bayes_file_0.dat` has the same lines without `perform_decays`. To grow the design in
place to 80 points, copy the config, change `random_seed`, and under `sampling` replace
`sizes: [20, 40]` with `existing_design: runs/design_v1/design_state.json` and `sizes: [80]`.
From Python (raises `ConfigError`, `DesignError` or `OSError`):
```python
from bayes_file_generator import run_generation
csv_path, dat_paths = run_generation("design.yaml", output_dir_override="runs/design_v2")
```

## 5. API quick reference

| Signature | Returns / raises |
|---|---|
| `generate_nested_lhs(dimension: int, sizes: Sequence[int], seed: int \| None = None, optimization: str \| None = None, *, optimization_budget: int = 1000, level_weights: Sequence[float] \| None = None, return_diagnostics: bool = False)` | `list[list[float]]`, or `(rows, report)` with `return_diagnostics=True`. `DesignError` for bad sizes, dimension, seed or options, or missing NumPy |
| `extend_lhs(existing_design: Sequence[Sequence[float]], sizes: Sequence[int], seed: int \| None = None, optimization: str \| None = None, *, existing_sizes: Sequence[int] \| None = None, optimization_budget: int = 1000, level_weights: Sequence[float] \| None = None, return_diagnostics: bool = False)` | A new list starting with the input rows (input never mutated; NumPy arrays accepted). `sizes` and `level_weights` cover new sizes only; `existing_sizes` must end at `len(existing_design)`. `report["levels"]` lists old and new levels |
| `validate_lhs(design)` | `None`; `DesignError` unless the whole design is an exact LHS |
| `validate_nested_lhs(design, sizes)` | `None`; `DesignError` unless each prefix is; `sizes[-1]` must equal the row count |
| `run_generation(config_path, output_dir_override=None)` | `(csv_path, tuple_of_dat_paths)` as absolute `Path`s. The override is relative to the current directory. Raises `ConfigError`, `DesignError`, `OSError` |
| `class DesignError(ValueError)` | Invalid design, sizes, options or checkpoint |

## 6. YAML config reference

Unknown keys are rejected at every level. Numbers must be YAML numbers, not strings or booleans.

| Key | Type | Default | Rules |
|---|---|---|---|
| `output_dir` | path | `output` | Relative to the config file; `~` expanded; `-o` overrides it |
| `random_seed` | int | none | Missing: a new design on every run |
| `sampling.method` | string | required | `latin_hypercube` or `nested_latin_hypercube` |
| `sampling.n_design_points` | int > 0 | required | `latin_hypercube` only; rejected for nested |
| `sampling.diagnostics` | bool | `false` | Both methods; needs NumPy when `true` |
| `sampling.sizes` | list of int | required | Nested only; each a multiple (>= 2x) of the previous |
| `sampling.optimization` | string | `none` | Nested only: `none`, `centered_discrepancy`, `maximin` |
| `sampling.optimization_budget` | int >= 0 | `1000` | Nested only |
| `sampling.level_weights` | list of numbers > 0 | equal | Nested only; one per entry of `sizes` |
| `sampling.existing_design` | path | none | Nested only; `.json` checkpoint or `.csv` (by suffix); relative to the config file |
| `sampling.existing_sizes` | list of int | none | Only with a `.csv` design; must end at its row count |
| `parameters[].name` | identifier | required | `[A-Za-z_][A-Za-z0-9_]*`, unique, not `index` |
| `parameters[].prior` | string | required | Only `uniform` |
| `parameters[].bounds` | `[lo, hi]` | required | Finite, `lo < hi`, finite `hi - lo` |
| `parameters[].output_names` | list of identifiers | `[name]` | Names written to `.dat`, all with the same value; unique across parameters |
| `bayes_file_sets[].name` | string | required | `[A-Za-z0-9_-]+`, unique; becomes a subfolder |
| `bayes_file_sets[].fixed_parameters` | list of `{name, value}` | `[]` | Identifier and finite number; no clash with sampled output names |

Omit `bayes_file_sets` for a flat `bayes_files/`; if present it needs at least one entry.
`latin_hypercube` accepts only `method`, `n_design_points` and `diagnostics`; to optimize or
extend, use `nested_latin_hypercube` (one size is fine). With the same seed, a
`latin_hypercube` run has the same normalized rows as `generate_nested_lhs(d, [N], seed=...)`.

## 7. Files written

```text
<output_dir>/
  design_points.csv                       index,<parameter names>; rows in design order
  design_state.json                       checkpoint (authoritative)
  bayes_files/bayes_file_<ID>.dat         without bayes_file_sets
  bayes_files/<set>/bayes_file_<ID>.dat   one folder per set
```

- `.dat` lines are `name value`: fixed parameters first (as floats: `0` stays `0`,
  `123456789012345` becomes `1.23456789012e+14`), then each sampled parameter in config order,
  once per output name. CSV and `.dat` values have 12 significant digits; imported rows keep
  their original text.
- `design_state.json` keys: `version` (1), `configuration` (parameters and file sets),
  `normalized` (full precision), `point_ids` (row order), `physical_values` (strings as
  written), `sizes` (all levels), `random_seed` (latest run only), `diagnostics`.
- New designs use IDs 0..N-1; extensions continue from the largest ID + 1. File names use the
  ID, not the row position.
- Every successful run replaces `design_points.csv`, `design_state.json` and the whole
  `bayes_files/` tree, deleting stale points, stale sets and anything you put in
  `bayes_files/`. Other files in `output_dir` are kept. A symlink or wrong-type object at
  those three names is refused (`OSError`, nothing changed). A larger existing design is not.
- Work is staged in `<output_dir>/.bayes-file-generator-*`, removed afterwards (kept only if
  restoring the old output fails; the error names it). Config and design errors stop the run
  before anything is written.

## 8. Pitfalls

- **Size rules.** `[25, 50, 75]` fails. Extending 400 rows: `[800, 1600]` works, `[600]` fails.
- **Select levels by row order, not by ID.** Level `n` is `rows[:n]`, the first `n` data
  rows of `design_points.csv`, or `point_ids[:n]`. After a CSV import with IDs 10, 3, 7, 20,
  the new IDs are 21..24, so `index < 4` would select only point 3.
- **Do not regenerate to grow a design.** With optimization on, adding a size and
  regenerating changes the earlier levels; turning optimization on changes the rows. Grow with
  `extend_lhs` or `existing_design`, and store designs instead of relying on regeneration.
- **Outputs and git.** This repo's `.gitignore` ignores `output/`, `bayes_files/`,
  `design_points.csv` and `design_state.json`, so files generated inside the checkout never
  show in `git status`. A project repo tracks them unless its own `.gitignore` says otherwise.
- **Path bases differ.** YAML `output_dir` and `existing_design` are relative to the config
  file; `-o` and `output_dir_override` to the current directory. A shipped example run
  without `-o` writes into the library checkout.
- **YAML exponents.** PyYAML reads `1e-3` as a string (`bounds must contain a finite numeric
  value`). Write `1.0e-3`.
- **Types.** `dimension`, `sizes`, `seed` and `optimization_budget` must be Python `int`
  (NumPy integers raise `DesignError`; use `int()`). Coordinates must be in `[0, 1)`.
- **Frozen checkpoint config.** Extending a checkpoint needs the same parameter order, names,
  bounds, `output_names` and file sets (fixed values included), else `DesignError`. A CSV
  import trusts the bounds you give (wrong ones can pass on small designs) and can fail at
  stratum edges after 12-digit rounding. Prefer the checkpoint.
- **Reruns overwrite.** A rerun replaces the output without warning, even an extended 1600-point
  design with a 400-point one. Without `random_seed`, the rerun's design is also different.

## 9. Checking results and tests

- Checkpoint: `validate_nested_lhs(state["normalized"], state["sizes"])` raises if any level
  is not exact. Physical CSV only: normalize with `(x - lo) / (hi - lo)`, then validate.
- Quality: per-level `minimum_distance`, `centered_discrepancy`, `max_abs_correlation`;
  `final_objective` versus 1.0 and `accepted_exchanges` > 0 for optimization.
- Extension: old `normalized`, `physical_values` and `point_ids` equal the first entries of
  the new checkpoint; old `.dat` files are byte-identical. Keep the library commit with designs.
- Tests: from the repo root, with `pytest` (extra `dev`): `python -m pytest -q` (228 tests;
  the numerical ones are skipped without NumPy).

## 10. Where to read more

- [YAML configuration](README.md#yaml-configuration), [Reruns](README.md#reruns),
  [Use the generated files](README.md#use-the-generated-files), [Python API](README.md#python-api)
- [Nested Latin hypercubes](README.md#nested-latin-hypercubes), [Extend a campaign](README.md#extend-a-campaign)
  (CSV import), [Optimization and diagnostics](README.md#optional-optimization-and-diagnostics)
- [Cost and limitations](README.md#cost-and-limitations): optimization and diagnostics use O(N²)
  memory (about 8 MB at 1,000 points, 200 MB at 5,000). [Development](README.md#development).
