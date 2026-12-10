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

Every run produces `design_points.csv` with zero-based indices and all sampled
parameters. The basic examples produce `bayes_files/bayes_file_0.dat`, etc.
The three-set example produces:

```text
output/my_design/
  design_points.csv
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

## Reruns

The generator owns `design_points.csv` and the **entire** `bayes_files/` tree in
the chosen destination. A successful rerun replaces both, removing old points
and sets. Keep other files outside that tree; unrelated files beside it are
preserved. Symlinks and incompatible objects at these two destinations are
rejected.

New output is staged on the same filesystem before replacement. Publication
failures trigger restoration of the previous output. If restoration fails, the
error reports where recovery files were retained. Use one writer per output
directory. Replacement is not an atomic two-artifact transaction across power
loss or forced process termination; use separate run directories when needed.

## Development

```bash
python -m pip install -e '.[dev]'
python -m pytest
```
