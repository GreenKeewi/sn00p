from importlib.resources import files

import httpx

from sn00p.catalogue.category_map import types_for_path
from sn00p.catalogue.framework import load_framework
from sn00p.detect import ALL_TYPES


def test_every_top_level_category_is_mapped(monkeypatch, tmp_path):
    monkeypatch.setenv("SN00P_HOME", str(tmp_path))
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(503))) as client:
        entries = load_framework(client=client).entries
    top_levels = {entry.category_path[0] for entry in entries}
    mapping = files("sn00p.catalogue").joinpath("category_map.yaml").read_text(encoding="utf-8")

    assert top_levels
    for name in top_levels:
        assert f'"{name}":' in mapping
        assert types_for_path((name,)) <= ALL_TYPES
        assert types_for_path((name,))


def test_longest_prefix_wins():
    assert types_for_path(("Social Networks",)) == {"username", "name"}
    assert types_for_path(("Social Networks", "Twitter", "Profiles")) == {"username"}
    assert types_for_path(("Unmapped",)) == {"general"}
