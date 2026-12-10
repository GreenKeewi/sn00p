from typer.testing import CliRunner

from sn00p.cli import app


def test_version_flag():
    result = CliRunner().invoke(app, ["--version"])

    assert result.exit_code == 0
    assert result.stdout.startswith("sn00p ")
