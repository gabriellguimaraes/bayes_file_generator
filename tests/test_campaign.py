import csv
import json
from pathlib import Path
import sys

import pytest
import yaml

from bayes_file_generator import DesignError, run_generation, validate_nested_lhs
from bayes_file_generator.cli import main
from bayes_file_generator.config import ConfigError, load_config
from bayes_file_generator.io import write_output_files
from bayes_file_generator.sampler import sample_design_points


def config_data(sampling=None):
    return {
        "random_seed": 17,
        "sampling": sampling or {"method": "nested_latin_hypercube", "sizes": [2, 4]},
        "parameters": [{"name": "tau0", "prior": "uniform", "bounds": [0, 1],
                        "output_names": ["maxtime", "Initial_time_tau_0"]}],
        "bayes_file_sets": [{"name": "off", "fixed_parameters": [{"name": "perform_decays", "value": 0}]},
                            {"name": "on"}],
    }


def write_config(tmp_path, data):
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


def read_state(output):
    return json.loads((output / "design_state.json").read_text())


def snapshot(output):
    return {str(path.relative_to(output)): path.read_bytes() for path in output.rglob("*") if path.is_file()}


def test_nested_configuration_and_relative_source_path(tmp_path):
    data = config_data()
    data["sampling"].update(existing_design="previous/design_state.json", optimization="maximin",
                            optimization_budget=30, level_weights=[1, 3], diagnostics=True)
    sampling = load_config(write_config(tmp_path, data)).sampling
    assert sampling.n_design_points == 4
    assert sampling.sizes == (2, 4)
    assert sampling.existing_design == tmp_path / "previous/design_state.json"
    assert sampling.level_weights == (1.0, 3.0)
    assert sampling.optimization == "maximin"
    assert sampling.diagnostics


@pytest.mark.parametrize("changes", [
    {"sizes": [2, 3]}, {"sizes": []}, {"sizes": [2, True]}, {"n_design_points": 4},
    {"sizes": None}, {"optimization": "random"}, {"optimization_budget": -1},
    {"optimization_budget": True}, {"diagnostics": "true"}, {"level_weights": [1]},
    {"existing_sizes": [1, 2]}, {"existing_design": ""}, {"unknown": 1},
])
def test_invalid_nested_configurations(tmp_path, changes):
    data = config_data()
    data["sampling"].update(changes)
    with pytest.raises(ConfigError):
        load_config(write_config(tmp_path, data))


@pytest.mark.parametrize("ordinary", [False, True])
def test_checkpoint_extension_in_place_keeps_points_ids_and_files(tmp_path, ordinary):
    output = tmp_path / "output"
    data = config_data({"method": "latin_hypercube", "n_design_points": 4} if ordinary else None)
    config = write_config(tmp_path, data)
    run_generation(config, output)
    before = snapshot(output)
    initial = read_state(output)
    data["sampling"] = {"method": "nested_latin_hypercube", "sizes": [8, 16],
                        "existing_design": str(output / "design_state.json")}
    _, paths = run_generation(write_config(tmp_path, data), output)
    final = read_state(output)
    validate_nested_lhs(final["normalized"], final["sizes"])
    assert final["sizes"] == ([4, 8, 16] if ordinary else [2, 4, 8, 16])
    for field in ("point_ids", "normalized", "physical_values"):
        assert final[field][:4] == initial[field]
    for name, contents in before.items():
        if name.endswith(".dat"):
            assert (output / name).read_bytes() == contents
    assert len(paths) == 32
    assert not list(output.glob(".bayes-file-generator-*"))


def test_csv_import_preserves_nonsequential_ids_and_exact_physical_tokens(tmp_path):
    source = tmp_path / "old.csv"
    source.write_text("index,tau0\n9,1.2345678901234567e-1\n3,.87654321098765433\n")
    data = config_data({"method": "nested_latin_hypercube", "sizes": [4, 8], "existing_design": str(source)})
    output = tmp_path / "extended"
    run_generation(write_config(tmp_path, data), output)
    state = read_state(output)
    assert state["point_ids"] == [9, 3, 10, 11, 12, 13, 14, 15]
    assert state["physical_values"][:2] == [["1.2345678901234567e-1"], [".87654321098765433"]]
    with (output / "design_points.csv").open(newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[1:3] == [["9", "1.2345678901234567e-1"], ["3", ".87654321098765433"]]
    assert (output / "bayes_files/off/bayes_file_9.dat").read_text() == (
        "perform_decays 0\nmaxtime 1.2345678901234567e-1\nInitial_time_tau_0 1.2345678901234567e-1\n"
    )
    validate_nested_lhs(state["normalized"], [2, 4, 8])
    assert source.read_text() == "index,tau0\n9,1.2345678901234567e-1\n3,.87654321098765433\n"


def test_csv_import_validates_known_previous_prefixes(tmp_path):
    source = tmp_path / "old.csv"
    source.write_text("index,tau0\n0,0.1\n1,0.6\n2,0.3\n3,0.9\n")
    data = config_data({"method": "nested_latin_hypercube", "sizes": [8],
                        "existing_design": str(source), "existing_sizes": [2, 4]})
    output = tmp_path / "extended"
    run_generation(write_config(tmp_path, data), output)
    assert read_state(output)["sizes"] == [2, 4, 8]
    source.write_text("index,tau0\n0,0.1\n1,0.3\n2,0.6\n3,0.9\n")
    with pytest.raises(DesignError, match="Level 2"):
        run_generation(write_config(tmp_path, data), output)


@pytest.mark.parametrize("content", [
    "index,tau0\n0,0.1\n0,0.6\n", "index,tau0\n-1,0.1\n1,0.6\n",
    "index,tau0\n0,0.1\n1,0.2\n", "index,tau0\n0,0.1\n1,1\n",
    "index,tau0\n0,nan\n1,0.6\n", "index,tau0\n0,1_0\n1,0.6\n",
    "index,tau0\n0,-0.1\n1,0.6\n", "index,x\n0,0.1\n1,0.6\n",
    "index,tau0\n", "index,tau0\n0,0.1,extra\n1,0.6\n",
])
def test_invalid_csv_imports_do_not_touch_output(tmp_path, content):
    output = tmp_path / "output"
    run_generation(write_config(tmp_path, config_data()), output)
    before = snapshot(output)
    source = tmp_path / "invalid.csv"
    source.write_text(content)
    data = config_data({"method": "nested_latin_hypercube", "sizes": [4], "existing_design": str(source)})
    with pytest.raises(DesignError):
        run_generation(write_config(tmp_path, data), output)
    assert snapshot(output) == before


@pytest.mark.parametrize("field,value", [("version", 2), ("version", True), ("sizes", [3]),
    ("point_ids", [0, 0, 1, 2]), ("normalized", [[1.0]] * 4),
    ("physical_values", [["nan"]] * 4), ("physical_values", [["9999"]] * 4)])
def test_invalid_checkpoints(tmp_path, field, value):
    output = tmp_path / "output"
    run_generation(write_config(tmp_path, config_data()), output)
    state = read_state(output)
    state[field] = value
    source = tmp_path / "invalid.json"
    source.write_text(json.dumps(state))
    data = config_data({"method": "nested_latin_hypercube", "sizes": [8], "existing_design": str(source)})
    with pytest.raises(DesignError):
        run_generation(write_config(tmp_path, data), tmp_path / "new")


@pytest.mark.parametrize("change", ["bounds", "aliases", "sets", "existing_sizes"])
def test_checkpoint_configuration_changes_are_rejected(tmp_path, change):
    output = tmp_path / "output"
    data = config_data()
    run_generation(write_config(tmp_path, data), output)
    data["sampling"] = {"method": "nested_latin_hypercube", "sizes": [8],
                        "existing_design": str(output / "design_state.json")}
    if change == "bounds":
        data["parameters"][0]["bounds"] = [0, 2]
    elif change == "aliases":
        data["parameters"][0]["output_names"] = ["different"]
    elif change == "sets":
        data["bayes_file_sets"] = [{"name": "different"}]
    else:
        data["sampling"]["existing_sizes"] = [2, 4]
    with pytest.raises(DesignError):
        run_generation(write_config(tmp_path, data), tmp_path / "new")


def test_checkpoint_retains_coordinates_that_round_to_upper_bound(tmp_path):
    output = tmp_path / "output"
    data = config_data({"method": "nested_latin_hypercube", "sizes": [1]})
    run_generation(write_config(tmp_path, data), output)
    state = read_state(output)
    state["normalized"] = [[0.9999999999999]]
    state["physical_values"] = [["1"]]
    source = output / "design_state.json"
    source.write_text(json.dumps(state))
    data["sampling"] = {"method": "nested_latin_hypercube", "sizes": [2, 4], "existing_design": str(source)}
    run_generation(write_config(tmp_path, data), output)
    final = read_state(output)
    assert final["normalized"][0] == [0.9999999999999]
    assert final["physical_values"][0] == ["1"]
    validate_nested_lhs(final["normalized"], [1, 2, 4])


@pytest.mark.parametrize("failed_step", range(1, 7))
def test_all_three_artifacts_roll_back_on_publication_failure(tmp_path, monkeypatch, failed_step):
    output = tmp_path / "output"
    data = config_data()
    run_generation(write_config(tmp_path, data), output)
    before = snapshot(output)
    data["sampling"] = {"method": "nested_latin_hypercube", "sizes": [8],
                        "existing_design": str(output / "design_state.json")}
    original_replace = Path.replace
    calls = 0

    def fail_once(path, target):
        nonlocal calls
        calls += 1
        if calls == failed_step:
            raise OSError("injected publish error")
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", fail_once)
    with pytest.raises(OSError, match="injected publish error"):
        run_generation(write_config(tmp_path, data), output)
    assert snapshot(output) == before
    assert not list(output.glob(".bayes-file-generator-*"))


def test_checkpoint_staging_failure_preserves_output(tmp_path, monkeypatch):
    output = tmp_path / "output"
    config = write_config(tmp_path, config_data())
    run_generation(config, output)
    before = snapshot(output)
    original = Path.write_text

    def fail_checkpoint(path, *args, **kwargs):
        if path.name == "design_state.json":
            raise OSError("injected checkpoint write error")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", fail_checkpoint)
    with pytest.raises(OSError, match="checkpoint write error"):
        run_generation(config, output)
    assert snapshot(output) == before


def test_stale_checkpoint_is_removed_by_legacy_writer_call(tmp_path):
    data = config_data()
    data["output_dir"] = str(tmp_path / "output")
    path = write_config(tmp_path, data)
    run_generation(path)
    config = load_config(path)
    write_output_files(config, sample_design_points(config))
    assert not (config.output_dir / "design_state.json").exists()


def test_missing_numpy_is_a_clean_cli_error(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "numpy", None)
    data = config_data()
    data["sampling"]["optimization"] = "maximin"
    assert main([str(write_config(tmp_path, data)), "-o", str(tmp_path / "output")]) == 1
    assert "[optimization]" in capsys.readouterr().err
    assert not (tmp_path / "output").exists()


def test_failed_checkpoint_restoration_retains_recovery_files(tmp_path, monkeypatch):
    output = tmp_path / "output"
    config = write_config(tmp_path, config_data())
    run_generation(config, output)
    before = snapshot(output)
    original = Path.replace

    def fail_checkpoint(path, target):
        if path.name == "design_state.json" and path.parent != output:
            raise OSError("injected checkpoint publication and restoration failure")
        return original(path, target)

    monkeypatch.setattr(Path, "replace", fail_checkpoint)
    with pytest.raises(OSError, match="Recovery files retained at") as error:
        run_generation(config, output)
    recovery, = output.glob(".bayes-file-generator-*")
    assert str(recovery) in str(error.value)
    assert snapshot(recovery / "previous") == before


@pytest.mark.parametrize("method", ["centered_discrepancy", "maximin"])
def test_optimized_campaign_extension_keeps_normalized_and_physical_prefix(tmp_path, method):
    pytest.importorskip("numpy")
    data = config_data()
    data["parameters"].append({"name": "T_freeze", "prior": "uniform", "bounds": [0.135, 0.165]})
    data["sampling"].update(optimization=method, optimization_budget=30, level_weights=[1, 3])
    output = tmp_path / "output"
    run_generation(write_config(tmp_path, data), output)
    initial = read_state(output)
    from bayes_file_generator import generate_nested_lhs
    expected = generate_nested_lhs(2, [2, 4], seed=17, optimization=method,
        optimization_budget=30, level_weights=[1, 3])
    assert initial["normalized"] == expected
    data["sampling"].update(sizes=[8, 16], existing_design=str(output / "design_state.json"))
    run_generation(write_config(tmp_path, data), output)
    final = read_state(output)
    for field in ("normalized", "physical_values", "point_ids"):
        assert final[field][:4] == initial[field]
    assert len(final["diagnostics"]["levels"]) == 4
    assert final["diagnostics"]["optimization"]["method"] == method
