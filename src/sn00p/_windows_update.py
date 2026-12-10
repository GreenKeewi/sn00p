"""Run outside the uv tool environment so Windows can replace its executables."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def _wait_for_exit(pid: int) -> None:
    if not pid:
        return
    import _winapi

    try:
        handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, pid)
    except OSError as error:
        if error.winerror == 87:  # The process already exited.
            return
        raise
    try:
        if _winapi.WaitForSingleObject(handle, 30_000) != _winapi.WAIT_OBJECT_0:
            raise OSError("sn00p did not exit in time")
    finally:
        _winapi.CloseHandle(handle)


def main() -> int:
    pid, redirector, install_args, review_args, work_dir = sys.argv[1:]
    install = json.loads(install_args)
    try:
        _wait_for_exit(int(pid))
        _wait_for_exit(int(redirector))
        with TemporaryDirectory(prefix="sn00p-update-", dir=work_dir) as directory:
            uv = Path(directory) / "uv.exe"
            shutil.copyfile(install[0], uv)
            subprocess.run([str(uv), *install[1:]], check=True)
        return subprocess.run(json.loads(review_args)).returncode
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"Update failed. {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
