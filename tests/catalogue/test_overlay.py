from trawl.catalogue.overlay import load_overlay
from trawl.detect import ALL_TYPES


def test_overlay_yaml_valid():
    for entry in load_overlay():
        assert all(kind in ALL_TYPES for kind in entry.query_template)
        assert all("{value}" in template for template in entry.query_template.values())
        if entry.extra:
            assert entry.credit_author and entry.credit_license
            assert entry.match_name is entry.match_url is None
        else:
            assert entry.match_name or entry.match_url
