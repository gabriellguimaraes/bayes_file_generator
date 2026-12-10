from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from bayes_file_generator.io import write_output_files
from bayes_file_generator.models import AppConfig, BayesFileSet, DesignPoint, ParameterSpec, PriorSpec, SamplingConfig
from bayes_file_generator.sampler import sample_design_points


def build_config(output_dir: Path) -> AppConfig:
    return AppConfig(
        config_path=Path("config.yaml"),
        output_dir=output_dir,
        random_seed=7,
        sampling=SamplingConfig(method="latin_hypercube", n_design_points=2),
        parameters=(
            ParameterSpec(name="eta_over_s", prior=PriorSpec(kind="uniform", lower=0.08, upper=0.24)),
            ParameterSpec(name="tau0", prior=PriorSpec(kind="uniform", lower=0.2, upper=1.0)),
        ),
    )


def test_write_output_files_creates_expected_csv_and_bayes_files(tmp_path):
    output_dir = tmp_path / "generated"
    config = build_config(output_dir)
    design_points = (
        DesignPoint(index=0, parameter_values=(("eta_over_s", 0.125), ("tau0", 0.45))),
        DesignPoint(index=1, parameter_values=(("eta_over_s", 0.2), ("tau0", 0.8))),
    )

    stale_file = output_dir / "bayes_files" / "bayes_file_99.dat"
    stale_file.parent.mkdir(parents=True, exist_ok=True)
    stale_file.write_text("stale\n", encoding="utf-8")

    design_points_path, bayes_paths = write_output_files(config, design_points)

    assert not stale_file.exists()
    assert design_points_path.exists()
    assert [path.name for path in bayes_paths] == ["bayes_file_0.dat", "bayes_file_1.dat"]
    assert design_points_path.read_text(encoding="utf-8").splitlines() == [
        "index,eta_over_s,tau0",
        "0,0.125,0.45",
        "1,0.2,0.8",
    ]
    assert bayes_paths[0].read_text(encoding="utf-8") == "eta_over_s 0.125\ntau0 0.45\n"


def snapshot(directory):
    return {
        str(path.relative_to(directory)): path.read_bytes()
        for path in directory.rglob("*") if path.is_file()
    }


@pytest.fixture
def existing_output(tmp_path):
    config = build_config(tmp_path / "output")
    write_output_files(config, sample_design_points(config))
    (config.output_dir / "notes.txt").write_text("Keep this file.\n")
    return config


@pytest.mark.parametrize("failed_name", ["design_points.csv", "bayes_file_1.dat"])
def test_staging_failure_leaves_existing_output_unchanged(existing_output, monkeypatch, failed_name):
    before = snapshot(existing_output.output_dir)
    original_open = Path.open

    def fail_open(path, *args, **kwargs):
        if path.name == failed_name and any(p.startswith(".bayes-file-generator-") for p in path.parts):
            raise PermissionError("injected staging failure")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail_open)
    config = replace(existing_output, random_seed=99)
    with pytest.raises(PermissionError, match="staging failure"):
        write_output_files(config, sample_design_points(config))
    assert snapshot(config.output_dir) == before
    assert not list(config.output_dir.glob(".bayes-file-generator-*"))


@pytest.mark.parametrize("failed_step", [1, 2, 3, 4])
def test_each_backup_and_publication_failure_restores_previous_output(existing_output, monkeypatch, failed_step):
    before = snapshot(existing_output.output_dir)
    original_replace = Path.replace
    calls = 0

    def fail_once(path, target):
        nonlocal calls
        calls += 1
        if calls == failed_step:
            raise OSError("injected publication failure")
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", fail_once)
    config = replace(existing_output, random_seed=99)
    with pytest.raises(OSError, match="publication failure"):
        write_output_files(config, sample_design_points(config))
    assert snapshot(config.output_dir) == before
    assert not list(config.output_dir.glob(".bayes-file-generator-*"))


@pytest.mark.parametrize("old_artifact", [None, "design_points.csv", "bayes_files"])
def test_publication_failure_restores_absent_or_partial_previous_output(tmp_path, monkeypatch, old_artifact):
    config = build_config(tmp_path / "output")
    config.output_dir.mkdir()
    if old_artifact == "design_points.csv":
        (config.output_dir / old_artifact).write_text("previous CSV\n")
    elif old_artifact == "bayes_files":
        (config.output_dir / old_artifact).mkdir()
        (config.output_dir / old_artifact / "old.dat").write_text("previous data\n")
    before = snapshot(config.output_dir)
    original_replace = Path.replace

    def fail_publish_tree(path, target):
        if path.name == "bayes_files" and path.parent.name.startswith(".bayes-file-generator-"):
            raise OSError("injected publication failure")
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", fail_publish_tree)
    with pytest.raises(OSError, match="publication failure"):
        write_output_files(config, sample_design_points(config))
    assert snapshot(config.output_dir) == before
    assert (config.output_dir / "design_points.csv").exists() == (old_artifact == "design_points.csv")
    assert (config.output_dir / "bayes_files").exists() == (old_artifact == "bayes_files")


def test_rollback_failure_preserves_and_reports_recovery_files(existing_output, monkeypatch):
    before = snapshot(existing_output.output_dir)
    original_replace = Path.replace

    def fail_publish_and_restore(path, target):
        if path.name == "bayes_files" and path.parent.name.startswith(".bayes-file-generator-"):
            raise OSError("injected publication failure")
        if path.parent.name == "previous":
            raise OSError("injected restoration failure")
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", fail_publish_and_restore)
    config = replace(existing_output, random_seed=99)
    with pytest.raises(OSError, match="Recovery files retained at") as error:
        write_output_files(config, sample_design_points(config))
    recovery, = config.output_dir.glob(".bayes-file-generator-*")
    assert str(recovery) in str(error.value)
    assert snapshot(recovery / "previous") == {
        name: content for name, content in before.items() if name != "notes.txt"
    }
    assert (config.output_dir / "notes.txt").read_text() == "Keep this file.\n"


def test_reruns_remove_stale_points_and_sets_but_preserve_siblings(existing_output):
    config = replace(existing_output, bayes_file_sets=(BayesFileSet("decays"), BayesFileSet("urqmd")))
    points = sample_design_points(config)
    write_output_files(config, points)
    assert not (config.output_dir / "bayes_files/bayes_file_0.dat").exists()

    config = replace(config, bayes_file_sets=(BayesFileSet("decays"),))
    _, paths = write_output_files(config, points[:1])
    assert paths == (config.output_dir / "bayes_files/decays/bayes_file_0.dat",)
    assert list((config.output_dir / "bayes_files").rglob("*.dat")) == list(paths)
    assert not (config.output_dir / "bayes_files/urqmd").exists()

    _, paths = write_output_files(existing_output, points[:1])
    assert paths == (config.output_dir / "bayes_files/bayes_file_0.dat",)
    assert not (config.output_dir / "bayes_files/decays").exists()
    assert (config.output_dir / "notes.txt").read_text() == "Keep this file.\n"


@pytest.mark.parametrize("artifact", ["design_points.csv", "bayes_files", "design_state.json"])
@pytest.mark.parametrize("kind", ["symlink", "dangling_symlink", "wrong_type"])
def test_incompatible_managed_destinations_are_rejected(tmp_path, artifact, kind):
    config = build_config(tmp_path / "output")
    config.output_dir.mkdir()
    destination = config.output_dir / artifact
    outside = tmp_path / "outside"
    if kind == "symlink":
        if artifact == "bayes_files":
            outside.mkdir()
        else:
            outside.write_text("keep me")
        destination.symlink_to(outside)
    elif kind == "dangling_symlink":
        destination.symlink_to(outside)
    elif artifact == "bayes_files":
        destination.write_text("not a directory")
    else:
        destination.mkdir()
    with pytest.raises(OSError, match="destination"):
        write_output_files(config, sample_design_points(config))
    assert not list(config.output_dir.glob(".bayes-file-generator-*"))
    if kind in ("symlink", "dangling_symlink"):
        assert destination.is_symlink()
        assert outside.exists() == (kind == "symlink")
