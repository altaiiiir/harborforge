"""Unit tests for harborforge.cli — the `harborforge` command-line entry point."""

import json

import pytest

from harborforge import __version__
from harborforge.cli import main


class TestVersion:
    def test_version_flag_exits_zero(self, capsys):
        with pytest.raises(SystemExit) as exc_info:
            main(["--version"])
        assert exc_info.value.code == 0

    def test_version_flag_prints_version(self, capsys):
        with pytest.raises(SystemExit):
            main(["--version"])
        assert __version__ in capsys.readouterr().out


class TestNoCommand:
    def test_no_args_prints_help_and_returns_nonzero(self, capsys):
        exit_code = main([])
        assert exit_code != 0
        assert "usage" in capsys.readouterr().out.lower()


class TestRegistryCommand:
    def test_generates_registry_json(self, tmp_path, capsys):
        tasks_dir = tmp_path / "tasks"
        (tasks_dir / "daeval" / "0").mkdir(parents=True)
        registry_path = tmp_path / "registry.json"

        exit_code = main(["registry", str(tasks_dir), str(registry_path)])

        assert exit_code == 0
        parsed = json.loads(registry_path.read_text())
        assert parsed[0]["name"] == "daeval"

    def test_prints_summary(self, tmp_path, capsys):
        tasks_dir = tmp_path / "tasks"
        (tasks_dir / "daeval" / "0").mkdir(parents=True)
        registry_path = tmp_path / "registry.json"

        main(["registry", str(tasks_dir), str(registry_path)])

        assert "1 tasks across 1 datasets" in capsys.readouterr().out
