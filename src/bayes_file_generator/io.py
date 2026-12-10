from __future__ import annotations

import csv
import shutil
import tempfile
from pathlib import Path
from typing import Sequence

from .generator import bayes_file_name, build_design_points_rows, render_bayes_file
from .models import AppConfig, BayesFileSet, DesignPoint


def write_output_files(
    config: AppConfig,
    design_points: Sequence[DesignPoint],
) -> tuple[Path, tuple[Path, ...]]:
    output_dir = config.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    _check_destinations(output_dir)

    staging_dir = Path(tempfile.mkdtemp(prefix=".bayes-file-generator-", dir=output_dir))
    backup_dir = staging_dir / "previous"
    preserve_backup = False
    backed_up: list[str] = []
    published: list[str] = []
    try:
        relative_paths = _write_staged_files(config, design_points, staging_dir)
        backup_dir.mkdir()
        _check_destinations(output_dir)
        try:
            for name in ("design_points.csv", "bayes_files"):
                destination = output_dir / name
                if destination.exists():
                    destination.replace(backup_dir / name)
                    backed_up.append(name)
            for name in ("design_points.csv", "bayes_files"):
                (staging_dir / name).replace(output_dir / name)
                published.append(name)
        except BaseException as publish_error:
            try:
                for name in reversed(published):
                    (output_dir / name).replace(staging_dir / name)
                for name in reversed(backed_up):
                    (backup_dir / name).replace(output_dir / name)
            except BaseException as rollback_error:
                preserve_backup = True
                raise OSError(
                    f"Output publication failed ({publish_error}); restoration also failed "
                    f"({rollback_error}). Recovery files retained at {staging_dir}"
                ) from rollback_error
            raise
    finally:
        if not preserve_backup:
            shutil.rmtree(staging_dir)

    return output_dir / "design_points.csv", tuple(output_dir / path for path in relative_paths)


def _check_destinations(output_dir: Path) -> None:
    for name, is_directory in (("design_points.csv", False), ("bayes_files", True)):
        destination = output_dir / name
        if destination.is_symlink():
            raise OSError(f"Refusing symlink at managed output destination: {destination}")
        valid_type = destination.is_dir() if is_directory else destination.is_file()
        if destination.exists() and not valid_type:
            expected = "directory" if is_directory else "regular file"
            raise OSError(f"Output destination must be a {expected}: {destination}")


def _write_staged_files(
    config: AppConfig,
    design_points: Sequence[DesignPoint],
    staging_dir: Path,
) -> tuple[Path, ...]:
    parameter_names = [parameter.name for parameter in config.parameters]
    rows = build_design_points_rows(parameter_names, design_points)
    with (staging_dir / "design_points.csv").open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerows(rows)

    aliases = {
        parameter.name: parameter.output_names or (parameter.name,)
        for parameter in config.parameters
    }
    bayes_paths: list[Path] = []
    for file_set in config.bayes_file_sets or (BayesFileSet(name=""),):
        relative_dir = Path("bayes_files") / file_set.name
        (staging_dir / relative_dir).mkdir(parents=True)
        for design_point in design_points:
            values = file_set.fixed_parameters + tuple(
                (output_name, value)
                for name, value in design_point.parameter_values
                for output_name in aliases.get(name, (name,))
            )
            relative_path = relative_dir / bayes_file_name(design_point.index)
            (staging_dir / relative_path).write_text(
                render_bayes_file(DesignPoint(index=design_point.index, parameter_values=values)),
                encoding="utf-8",
            )
            bayes_paths.append(relative_path)
    return tuple(bayes_paths)
