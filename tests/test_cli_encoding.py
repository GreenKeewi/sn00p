import os
import subprocess
import sys


def test_cli_survives_a_console_that_cannot_print_symbols(tmp_path):
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "SN00P_HOME": str(tmp_path)}
    script = "from sn00p import cli; print('\\u2713 done'); print('\\u25cf\\u25cf\\u25cf strong')"
    result = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert b"done" in result.stdout and b"strong" in result.stdout
