from __future__ import annotations

import csv
import textwrap
from pathlib import Path

import pytest

from bayes_file_generator.cli import main, run_generation

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_main_generates_outputs_from_yaml_config(tmp_path, capsys):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        textwrap.dedent(
            """
            output_dir: ./generated_output
            random_seed: 9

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
            """
        ).strip()
        + "\n",
        encoding="utf-8",
    )

    exit_code = main([str(config_path)])

    assert exit_code == 0

    output_dir = tmp_path / "generated_output"
    design_points_path = output_dir / "design_points.csv"
    bayes_dir = output_dir / "bayes_files"

    assert design_points_path.exists()
    assert design_points_path.read_text(encoding="utf-8").splitlines()[0] == "index,eta_over_s,tau0"
    assert sorted(path.name for path in bayes_dir.glob("bayes_file_*.dat")) == [
        "bayes_file_0.dat",
        "bayes_file_1.dat",
        "bayes_file_2.dat",
    ]
    assert "Wrote" in capsys.readouterr().out


@pytest.mark.parametrize("example, point_count, file_count", [
    ("basic_config.yaml", 4, 4), ("aliases.yaml", 8, 8), ("iebe_11d.yaml", 256, 768),
])
def test_examples_generate_expected_outputs_outside_checkout(tmp_path, monkeypatch, example, point_count, file_count):
    monkeypatch.chdir(tmp_path)
    csv_path, paths = run_generation(EXAMPLES / example, "design with spaces")
    assert csv_path.parent == tmp_path / "design with spaces"
    with csv_path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == point_count
    assert [row["index"] for row in rows] == [str(i) for i in range(point_count)]
    assert len(paths) == file_count
    assert set(paths) == set(csv_path.parent.rglob("*.dat"))

    for path in paths:
        content = path.read_text()
        assert content.endswith("\n")
        pairs = [line.split() for line in content.splitlines()]
        assert all(len(pair) == 2 for pair in pairs)
        values = dict(pairs)
        index = int(path.stem.removeprefix("bayes_file_"))
        row = rows[index]
        expected = {key: value for key, value in row.items() if key != "index"}
        if example != "basic_config.yaml":
            tau0 = expected.pop("tau0")
            expected.update(maxtime=tau0, Initial_time_tau_0=tau0)
        if example == "iebe_11d.yaml" and path.parent.name == "no_afterburner":
            expected["perform_decays"] = "0"
            assert pairs[0] == ["perform_decays", "0"]
        assert values == expected
        assert len(pairs) == len(expected)

    if example == "iebe_11d.yaml":
        assert {path.parent.name for path in paths} == {"no_afterburner", "decays", "urqmd"}
        assert len(rows[0]) == 12  # index plus eleven sampled parameters
        assert rows[0]["QsmuRatio"] == "0.742121707917"
        assert rows[0]["tau0"] == "0.566737038536"
        assert rows[0]["T_freeze"] == "0.138545145417"
        assert rows[0]["bulk_viscosity_10_T_peak"] == "0.209385346462"


def test_cli_accepts_current_directory_output(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main([str(EXAMPLES / "basic_config.yaml"), "-o", "."]) == 0
    assert (tmp_path / "design_points.csv").is_file()
    assert len(list((tmp_path / "bayes_files").glob("*.dat"))) == 4


def test_cli_rejects_empty_output_override(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main([str(EXAMPLES / "basic_config.yaml"), "-o", ""]) == 1
    assert "must not be empty" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("bounds", ["[.nan, 1]", "[0, .inf]", "[-1.0e+308, 1.0e+308]"])
def test_cli_rejects_invalid_bounds_without_creating_output(tmp_path, capsys, bounds):
    config = tmp_path / "invalid.yaml"
    config.write_text(
        "sampling:\n  method: latin_hypercube\n  n_design_points: 2\n"
        "parameters:\n  - name: x\n    prior: uniform\n    bounds: " + bounds + "\n"
    )
    assert main([str(config)]) == 1
    assert "bounds" in capsys.readouterr().err
    assert not (tmp_path / "output").exists()
