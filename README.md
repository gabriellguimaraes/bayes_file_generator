# bayes-file-generator

Generate Latin hypercube designs and `bayes_file_<index>.dat` parameter overrides
for iEBE-MUSIC. This repository generates inputs only: iEBE controls simulation
configuration, event execution, and afterburner selection.

## Install on the cluster

Requires Python 3.10+ with `venv` and pip. PyYAML is the only runtime dependency.

```bash
git clone https://github.com/gabriellguimaraes/bayes_file_generator.git
cd bayes_file_generator
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
```

Reactivate the environment with `. .venv/bin/activate` in a new shell.

## Generate files

```bash
bayes-file-generator examples/basic_config.yaml
bayes-file-generator examples/aliases.yaml
bayes-file-generator examples/iebe_11d.yaml --output-dir ./output/my_design
```

`python -m bayes_file_generator CONFIG.yaml` is an equivalent entry point.

| Example | Design points | Output |
| --- | ---: | --- |
| `examples/basic_config.yaml` | 4 | Two parameters; flat `bayes_files/` directory |
| `examples/aliases.yaml` | 8 | One `tau0` sample written as both `maxtime` and `Initial_time_tau_0` |
| `examples/iebe_11d.yaml` | 256 | Eleven parameters; three sets with 256 files each |
| `examples/nested.yaml` | 25 → 50 → 100 → 200 → 400 | Exact LHC at every prefix; two parameters |
| `examples/extend_nested.yaml` | 400 → 800 → 1600 | Extends the preceding example without moving existing points |

The examples default to separate directories under `output/`. Adapt parameter
names, ranges, and simulation settings to your iEBE configuration.

## YAML configuration

```yaml
output_dir: ./output
random_seed: 17

sampling:
  method: latin_hypercube
  n_design_points: 4

parameters:
  - name: tau0
    prior: uniform
    bounds: [0.20, 0.80]
    output_names: [maxtime, Initial_time_tau_0]  # Optional aliases

bayes_file_sets:  # Optional; omit for a flat bayes_files/ directory
  - name: no_afterburner
    fixed_parameters:
      - name: perform_decays
        value: 0
  - name: decays
  - name: urqmd
```

- Only uniform priors and Latin hypercube sampling are supported. Bounds must
  increase, and both bounds and their difference must be finite.
- A fixed `random_seed` reproduces the same design. Omitting it generates a new
  random design on each run.
- YAML output paths are relative to the config file; `--output-dir` paths are
  relative to the current directory. Both accept `~` and `.`. The default is
  `output/` beside the config file.
- CSV columns retain logical parameter names, such as `tau0`. Each `.dat` file
  uses `output_names` when supplied, otherwise the logical name. Fixed values
  appear first in each set's files and are omitted from CSV.
- Parameter names and aliases start with a letter or `_` and contain only ASCII
  letters, digits, and `_`. The logical name `index` is reserved for CSV. Set
  names contain only ASCII letters, digits, `_`, and `-`.
- Unknown keys, duplicate names, output-name collisions, and nonfinite numbers
  are rejected. Fixed parameters cannot override sampled output names.

## Use the generated files

Every CLI run produces `design_points.csv` and a full-precision
`design_state.json` checkpoint. New designs use zero-based indices; imports
retain their existing IDs. The basic examples produce `bayes_files/bayes_file_0.dat`, etc.
The three-set example produces:

```text
output/my_design/
  design_points.csv
  design_state.json
  bayes_files/
    no_afterburner/bayes_file_0.dat ... bayes_file_255.dat
    decays/bayes_file_0.dat ... bayes_file_255.dat
    urqmd/bayes_file_0.dat ... bayes_file_255.dat
```

For design point 0 with decays, select
`output/my_design/bayes_files/decays/bayes_file_0.dat` as the Bayesian parameter
input in your iEBE launch workflow. Use the matching iEBE simulation settings;
directory names alone do not select the afterburner. Equal indices across sets
share the same sampled values. `perform_decays 0` is added only to the
`no_afterburner` set.

Files contain one `parameter value` pair per line, with 12 significant digits.
Generated outputs are ignored by Git.

## Nested Latin hypercubes

A nested design stores its levels as prefixes of one matrix: the first 25 rows
are an exact 25-point LHC, the first 50 an exact 50-point LHC, and so on. Only the
largest level is written to CSV and per-point files; `design_state.json` records
the prefix sizes. Select points by row order, not by an ID threshold after importing
nonsequential IDs.

```bash
bayes-file-generator examples/nested.yaml
bayes-file-generator examples/extend_nested.yaml
```

To use the same construction with eleven parameters, keep the parameters and
file sets in `examples/iebe_11d.yaml` and replace its sampling section with:

```yaml
sampling:
  method: nested_latin_hypercube
  sizes: [25, 50, 100, 200, 400]
```

Each next size must be an integer multiple of the previous size, with a factor
of at least two. `[20, 60, 120, 480]` is valid; `[25, 100, 150, 200]` is not.
This ensures each finer partition subdivides the previous strata, so old points
occupy distinct fine strata. Refinement fills only unoccupied strata. All
construction, optimization, and LHC validation use normalized coordinates in
`[0, 1)` before mapping to physical bounds. A single size is also supported.

### Extend a campaign

Set `sampling.existing_design` to a previous `design_state.json` and list only
the new target sizes in `sampling.sizes`. Paths are relative to the config file.
The first target must be an integer multiple of the imported row count.
Parameters, bounds, output aliases, and file sets must match the checkpoint.
Existing points, IDs, and serialized physical values remain unchanged; new IDs
start above the previous maximum. Both a new output directory and in-place
extension are supported. The source is fully read before output replacement.

An older `design_points.csv` is also accepted. It must have `index` followed by
the configured parameter columns in order, unique nonnegative integer IDs, and
finite numeric values. Optionally specify `sampling.existing_sizes: [25, 50]`
to validate known previous prefixes, ending with the imported row count. Without
it, only the complete CSV is recorded as a known level. Checkpoints already
contain this metadata and do not accept `existing_sizes` overrides.

CSV import cannot recover pre-rounding coordinates: its physical values are
normalized using the supplied bounds and must pass **exact** LHC validation.
Invalid designs are rejected, never repaired. Prefer checkpoints for subsequent
extensions, especially near stratum boundaries. Physical `.dat` and CSV output
still use 12 significant digits for new points; checkpoint coordinates retain
full floating-point precision. Imported numeric tokens are preserved verbatim.
For CSV imports, aliases and fixed values come from the supplied configuration.

### Optional optimization and diagnostics

Plain construction, validation, and extension require no NumPy. Install the
optional extra to enable optimization or numerical diagnostics:

```bash
python -m pip install '.[optimization]'
```

```yaml
sampling:
  method: nested_latin_hypercube
  sizes: [25, 50, 100, 200, 400]
  optimization: centered_discrepancy  # none (default), centered_discrepancy, maximin
  optimization_budget: 1000         # attempted exchanges; 0 keeps the initial design
  level_weights: [1, 1, 1, 1, 1]    # optional positive weights, one per requested size
  diagnostics: true                # optional when optimization is none
```

The greedy optimizer minimizes weighted normalized centered discrepancy or
maximizes weighted normalized minimum Euclidean distance. Reference values come
from the initial construction and remain fixed; default weights are uniform.
It swaps one coordinate between two points in the same increment block, preserving
every nesting level. Individual levels may trade quality while the aggregate
improves. A final independent objective check prevents returning a worse aggregate.

Generating a new design may optimize all its levels. **Extending a design freezes
every imported row** and optimizes only new increment blocks, with an objective
over the requested new levels. Earlier levels are still validated and reported.
Results are reproducible for identical inputs, seeds, and settings in the same
numerical environment; optimization is a bounded heuristic, not a global optimum.

The checkpoint's `diagnostics` field reports each level's size and validity.
When diagnostics or optimization are enabled, it also includes centered
discrepancy (without a square root, matching SciPy's `CD` convention), minimum
distance, and maximum absolute off-diagonal correlation. Optimization reports
include initial/final objectives and attempted/accepted exchanges. Distance and
correlation are `null` for singleton levels, which are excluded from maximin
objectives. With one dimension and at least two points, off-diagonal correlation
is zero. An ordinary `latin_hypercube` run can also request `diagnostics: true`.

### Python API

```python
from bayes_file_generator import generate_nested_lhs, extend_lhs, validate_nested_lhs

sizes = [25, 50, 100, 200, 400]
design = generate_nested_lhs(dimension=11, sizes=sizes, seed=42)
small_design = design[:25]
extended, report = extend_lhs(
    design, sizes=[800, 1600], existing_sizes=sizes, seed=43,
    optimization="maximin", optimization_budget=100,
    return_diagnostics=True,
)
assert extended[:400] == design
validate_nested_lhs(extended, sizes + [800, 1600])
```

Both generation functions return independent lists of normalized rows, or
`(rows, report)` with `return_diagnostics=True`. That option requests numerical
diagnostics and requires NumPy. Both accept `level_weights` and
`optimization_budget`; `optimization=None` is equivalent to `"none"`.
`extend_lhs` accepts ordinary LHCs as well as nested designs and never mutates
the input. `validate_lhs` and `validate_nested_lhs` return `None` on success and
raise `DesignError`, a `ValueError` subclass, on invalid designs.

### Cost and limitations

Unoptimized construction and exact validation scale approximately as `O(N d)`
for the final size `N` and dimension `d`. Quality calculations initialize pairwise
matrices in chunks with `O(N² d)` work and `O(N²)` storage; one float64 pair matrix
uses about 8 MB for 1,000 points or 200 MB for 5,000 points. Coordinate exchanges
update only two rows/columns. Discrepancy uses incremental sums; maximin still
reduces affected prefix matrices in `O(N²)` per proposal. Budgets count attempts,
not wall-clock seconds. Choose small budgets first for large campaigns.

The integer-multiple restriction is intentional. The implementation does not
claim arbitrary-size nesting or use unconstrained optimizers that move evaluated
points. Standard floating-point precision applies; the checkpoint is authoritative
for normalized stratification, not the rounded physical files.

References: [Qian (2009), *Nested Latin hypercube designs*](https://doi.org/10.1093/biomet/asp045),
[Rennen et al. (2010), *Nested maximin Latin hypercube designs*](https://doi.org/10.1007/s00158-009-0432-y).
The implementation uses the integer-refinement and within-block exchange
construction described above, rather than reproducing every method in those papers.

## Reruns

The generator owns `design_points.csv`, `design_state.json`, and the **entire**
`bayes_files/` tree in the chosen destination. A successful rerun replaces them, removing old points
and sets. Keep other files outside that tree; unrelated files beside it are
preserved. Symlinks and incompatible objects at managed destinations are
rejected. The legacy `write_output_files(config, points)` Python call still works;
without checkpoint metadata it removes any stale checkpoint during replacement.

New output is staged on the same filesystem before replacement. Publication
failures trigger restoration of the previous output. If restoration fails, the
error reports where recovery files were retained. Use one writer per output
directory. Replacement is not an atomic multi-artifact transaction across power
loss or forced process termination; use separate run directories when needed.

## Development

```bash
python -m pip install -e '.[dev,optimization]'
python -m pytest
```

Without the optimization extra, numerical tests are skipped and the core tests
still run. No generated campaign outputs belong in Git.
