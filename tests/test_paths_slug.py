import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest

from sn00p.models import Target
from sn00p.paths import case_dir_for

NOW = datetime(2026, 12, 9, 4, 5, 6)
RESERVED = {"con", "prn", "aux", "nul", "com1", "lpt1"}


@pytest.mark.parametrize("raw", ["../x", "CON", "COM1.txt", "a:b|c", "🙂🙂", "x" * 300, "name."])
def test_slug_hostile_targets(raw, tmp_path):
    path = case_dir_for(Target("name", raw, raw), tmp_path, NOW)

    assert path.parent == tmp_path
    assert re.fullmatch(r"\d{8}-\d{6}-[a-z0-9._-]{1,40}", path.name)
    assert not path.name.endswith(".")
    assert path.name.split("-", 2)[2].split(".")[0] not in RESERVED
    assert path.is_dir()


def test_slug_unique_suffix(tmp_path):
    target = Target("username", "x" * 100, "x" * 100)
    first = case_dir_for(target, tmp_path, NOW)

    second = case_dir_for(target, tmp_path, NOW)
    third = case_dir_for(target, tmp_path, NOW)

    assert len({first, second, third}) == 3
    assert second.name.endswith("-2")
    assert third.name.endswith("-3")
    assert len(third.name.split("-", 2)[2]) <= 40


def test_case_directory_is_reserved_for_each_concurrent_run(tmp_path):
    target = Target("username", "torvalds", "torvalds")

    with ThreadPoolExecutor(max_workers=4) as pool:
        paths = list(pool.map(lambda _: case_dir_for(target, tmp_path, NOW), range(8)))

    assert len(set(paths)) == 8
    assert all(path.is_dir() for path in paths)
