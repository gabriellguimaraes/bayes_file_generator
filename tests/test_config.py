from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from bayes_file_generator.config import ConfigError, load_config, parse_config, resolve_path


def write_config(tmp_path, content: str):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(textwrap.dedent(content).strip() + "\n", encoding="utf-8")
    return config_path


def test_load_config_accepts_valid_yaml(tmp_path):
    config_path = write_config(
        tmp_path,
        """
        output_dir: ./run_output
        random_seed: 5

        sampling:
          method: latin_hypercube
          n_design_points: 3

        parameters:
          - name: eta_over_s
            prior: uniform
            bounds: [0.08, 0.24]
          - name: tau0
            prior: uniform
            bounds: [0.2, 1.0]
        """,
    )

    config = load_config(config_path)

    assert config.output_dir == (tmp_path / "run_output").resolve()
    assert config.random_seed == 5
    assert config.sampling.method == "latin_hypercube"
    assert config.sampling.n_design_points == 3
    assert [parameter.name for parameter in config.parameters] == ["eta_over_s", "tau0"]
    assert config.parameters[0].prior.lower == 0.08
    assert config.parameters[0].prior.upper == 0.24


def test_load_config_rejects_unsupported_sampling_method(tmp_path):
    config_path = write_config(
        tmp_path,
        """
        sampling:
          method: sobol
          n_design_points: 3

        parameters:
          - name: eta_over_s
            prior: uniform
            bounds: [0.08, 0.24]
        """,
    )

    with pytest.raises(ConfigError, match="Unsupported sampling method"):
        load_config(config_path)


def test_load_config_rejects_duplicate_parameter_names(tmp_path):
    config_path = write_config(
        tmp_path,
        """
        sampling:
          method: latin_hypercube
          n_design_points: 3

        parameters:
          - name: eta_over_s
            prior: uniform
            bounds: [0.08, 0.24]
          - name: eta_over_s
            prior: uniform
            bounds: [0.1, 0.3]
        """,
    )

    with pytest.raises(ConfigError, match="Duplicate parameter name"):
        load_config(config_path)


@pytest.fixture
def raw_config():
    return {
        "sampling": {"method": "latin_hypercube", "n_design_points": 4},
        "parameters": [{"name": "tau0", "prior": "uniform", "bounds": [0.2, 0.8]}],
    }


def test_config_defaults_preserve_flat_output(raw_config, tmp_path):
    config = parse_config(raw_config, tmp_path / "config.yaml")
    assert config.output_dir == tmp_path / "output"
    assert config.random_seed is None
    assert config.parameters[0].output_names == ()
    assert config.bayes_file_sets == ()


def test_config_accepts_aliases_and_independent_file_sets(raw_config, tmp_path):
    raw_config["parameters"][0]["output_names"] = ["maxtime", "Initial_time_tau_0"]
    raw_config["bayes_file_sets"] = [
        {"name": "no_afterburner", "fixed_parameters": [{"name": "perform_decays", "value": 0}]},
        {"name": "decays", "fixed_parameters": [{"name": "perform_decays", "value": 1}]},
        {"name": "urqmd"},
    ]
    config = parse_config(raw_config, tmp_path / "config.yaml")
    assert config.parameters[0].output_names == ("maxtime", "Initial_time_tau_0")
    assert config.bayes_file_sets[0].fixed_parameters == (("perform_decays", 0.0),)
    assert config.bayes_file_sets[1].fixed_parameters == (("perform_decays", 1.0),)
    assert config.bayes_file_sets[2].fixed_parameters == ()


@pytest.mark.parametrize("location", [(), ("sampling",), ("parameters", 0),
    ("bayes_file_sets", 0), ("bayes_file_sets", 0, "fixed_parameters", 0)])
def test_unknown_keys_are_rejected_at_every_level(raw_config, tmp_path, location):
    raw_config["bayes_file_sets"] = [
        {"name": "decays", "fixed_parameters": [{"name": "perform_decays", "value": 1}]}
    ]
    target = raw_config
    for key in location:
        target = target[key]
    target["typo"] = 1
    with pytest.raises(ConfigError, match="Unknown keys"):
        parse_config(raw_config, tmp_path / "config.yaml")


@pytest.mark.parametrize("bounds", [
    [float("nan"), 1], [0, float("nan")], [0, float("inf")], [-float("inf"), 1],
    [-1e308, 1e308], [0, 10**400], [True, 1], [0, "one"], [1, 1], [2, 1], [], [0], None,
])
def test_invalid_bounds_are_rejected(raw_config, tmp_path, bounds):
    raw_config["parameters"][0]["bounds"] = bounds
    with pytest.raises(ConfigError, match="bounds"):
        parse_config(raw_config, tmp_path / "config.yaml")


@pytest.mark.parametrize("name", ["eta over s", "eta\nover_s", "eta\tover_s", "index", "1x", "a/b", "", True])
def test_invalid_parameter_names_are_rejected(raw_config, tmp_path, name):
    raw_config["parameters"][0]["name"] = name
    with pytest.raises(ConfigError):
        parse_config(raw_config, tmp_path / "config.yaml")


@pytest.mark.parametrize("names", [[], "maxtime", None, ["x", "x"], ["x y"], ["x\ny"], [False]])
def test_invalid_aliases_are_rejected(raw_config, tmp_path, names):
    raw_config["parameters"][0]["output_names"] = names
    with pytest.raises(ConfigError):
        parse_config(raw_config, tmp_path / "config.yaml")


def test_alias_collision_between_parameters_is_rejected(raw_config, tmp_path):
    raw_config["parameters"][0]["output_names"] = ["maxtime"]
    raw_config["parameters"].append({"name": "maxtime", "prior": "uniform", "bounds": [0, 1]})
    with pytest.raises(ConfigError, match="Duplicate output parameter name"):
        parse_config(raw_config, tmp_path / "config.yaml")


@pytest.mark.parametrize("name", [".", "..", "../escape", "/absolute", "with space", "a/b", "a\\b", ""])
def test_unsafe_set_names_are_rejected(raw_config, tmp_path, name):
    raw_config["bayes_file_sets"] = [{"name": name}]
    with pytest.raises(ConfigError):
        parse_config(raw_config, tmp_path / "config.yaml")


@pytest.mark.parametrize("sets", [[], None, {}, [{"name": "same"}, {"name": "same"}]])
def test_invalid_file_sets_are_rejected(raw_config, tmp_path, sets):
    raw_config["bayes_file_sets"] = sets
    with pytest.raises(ConfigError):
        parse_config(raw_config, tmp_path / "config.yaml")


@pytest.mark.parametrize("fixed", [
    [{"name": "maxtime", "value": 0}],
    [{"name": "x", "value": 0}, {"name": "x", "value": 1}],
    [{"name": "bad name", "value": 0}],
    [{"name": "x", "value": float("nan")}],
    [{"name": "x", "value": float("inf")}],
    [{"name": "x", "value": 10**400}],
    [{"name": "x", "value": True}],
    [{"name": "x", "value": "0"}],
    [{"name": "x"}],
])
def test_invalid_fixed_parameters_are_rejected(raw_config, tmp_path, fixed):
    raw_config["parameters"][0]["output_names"] = ["maxtime"]
    raw_config["bayes_file_sets"] = [{"name": "decays", "fixed_parameters": fixed}]
    with pytest.raises(ConfigError):
        parse_config(raw_config, tmp_path / "config.yaml")


@pytest.mark.parametrize("count", [0, -1, True, 1.5, None])
def test_invalid_point_counts_are_rejected(raw_config, tmp_path, count):
    raw_config["sampling"]["n_design_points"] = count
    with pytest.raises(ConfigError, match="positive integer"):
        parse_config(raw_config, tmp_path / "config.yaml")


@pytest.mark.parametrize("seed", [True, 1.5, "7"])
def test_invalid_seeds_are_rejected(raw_config, tmp_path, seed):
    raw_config["random_seed"] = seed
    with pytest.raises(ConfigError, match="random_seed"):
        parse_config(raw_config, tmp_path / "config.yaml")


def test_paths_accept_dot_and_expand_home(tmp_path):
    assert resolve_path(".", base_dir=tmp_path, field_name="output_dir") == tmp_path
    assert resolve_path(Path("."), base_dir=tmp_path, field_name="output_dir") == tmp_path
    assert resolve_path("~/design", base_dir=tmp_path, field_name="output_dir") == Path("~/design").expanduser()
    assert resolve_path(str(tmp_path / "absolute"), base_dir=tmp_path / "other", field_name="output_dir") == tmp_path / "absolute"


@pytest.mark.parametrize("value", ["", "  ", "bad\x00path", None])
def test_invalid_paths_are_rejected(tmp_path, value):
    with pytest.raises(ConfigError):
        resolve_path(value, base_dir=tmp_path, field_name="output_dir")
