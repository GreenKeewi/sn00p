from functools import lru_cache
from importlib.resources import files

import yaml


@lru_cache(maxsize=1)
def _mapping() -> dict[str, list[str]]:
    resource = files("trawl.catalogue").joinpath("category_map.yaml")
    return yaml.safe_load(resource.read_text(encoding="utf-8"))


def types_for_path(path: tuple[str, ...]) -> set[str]:
    mapping = _mapping()
    for length in range(len(path), 0, -1):
        key = "/".join(path[:length])
        if key in mapping:
            return set(mapping[key])
    return {"general"}
