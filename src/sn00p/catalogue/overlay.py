from dataclasses import dataclass
from importlib.resources import files

import yaml

from sn00p.catalogue.framework import FrameworkEntry


@dataclass(frozen=True)
class OverlayEntry:
    match_url: str | None
    match_name: str | None
    query_template: dict[str, str]
    extra: FrameworkEntry | None
    credit_author: str | None
    credit_license: str | None


def _extra_entry(data: dict) -> FrameworkEntry:
    return FrameworkEntry(
        name=data["name"],
        url=data["url"],
        category_path=tuple(data["category_path"]),
        description=data.get("description"),
        status=data.get("status"),
        pricing=data.get("pricing"),
        opsec=data.get("opsec"),
        registration=data.get("registration"),
        api=data.get("api"),
        local_install=data.get("local_install"),
        deprecated=data.get("deprecated"),
        input=data.get("input"),
    )


def load_overlay() -> list[OverlayEntry]:
    resource = files("sn00p.catalogue").joinpath("overlay.yaml")
    records = yaml.safe_load(resource.read_text(encoding="utf-8"))
    return [
        OverlayEntry(
            match_url=record.get("match_url"),
            match_name=record.get("match_name"),
            query_template=record.get("query_template", {}),
            extra=_extra_entry(record["extra"]) if "extra" in record else None,
            credit_author=record.get("credit_author"),
            credit_license=record.get("credit_license"),
        )
        for record in records
    ]
