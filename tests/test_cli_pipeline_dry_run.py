from __future__ import annotations

from typer.testing import CliRunner

from src.cli import app


def test_pipeline_dry_run_exits_zero():
    runner = CliRunner()
    result = runner.invoke(app, ["pipeline", "run", "--dry-run"])
    assert result.exit_code == 0
    assert "PIPELINE PLAN" in result.stdout
