from __future__ import annotations

import json
from typing import TYPE_CHECKING

from trawl.models import Finding, finding_id

if TYPE_CHECKING:
    from trawl.tools.parsers import ParseContext


def _text_values(tags: dict, names: set[str]) -> list[str]:
    values = []
    for tag, value in tags.items():
        if tag.rsplit(":", 1)[-1] in names:
            items = value if isinstance(value, list) else [value]
            values.extend(item.strip() for item in items if isinstance(item, str) and item.strip())
    return list(dict.fromkeys(values))


def _coordinates(tags: dict) -> list[str]:
    for group in ("Composite", "EXIF"):
        lat = tags.get(f"{group}:GPSLatitude")
        lon = tags.get(f"{group}:GPSLongitude")
        if type(lat) not in (float, int) or type(lon) not in (float, int):
            continue
        if not (abs(lat) <= 90 and abs(lon) <= 180):
            continue
        if group == "EXIF":
            if tags.get("EXIF:GPSLatitudeRef") == "S":
                lat = -abs(lat)
            if tags.get("EXIF:GPSLongitudeRef") == "W":
                lon = -abs(lon)
        return [f"{lat}, {lon}"]
    return []


def parse_exiftool(ctx: ParseContext) -> list[Finding]:
    try:
        output = ctx.stdout_path.read_text(encoding="utf-8-sig").strip()
    except FileNotFoundError:
        return []
    if not output:
        return []

    records = json.loads(output)
    if not isinstance(records, list) or len(records) > 1:
        raise ValueError("expected an ExifTool JSON array for a single file")
    if not records:
        return []
    tags = records[0]
    if not isinstance(tags, dict):
        raise ValueError("expected an ExifTool JSON object for the input file")
    if not tags or "ExifTool:Error" in tags or "Error" in tags:
        return []

    attributes = {
        "name": _text_values(tags, {"Artist", "Author", "Creator"}),
        "location": _coordinates(tags),
        "software": _text_values(tags, {"Software", "CreatorTool"}),
    }
    return [Finding(
        kind="metadata",
        value=ctx.target.value,
        url=None,
        confidence=1.0,
        sources=["exiftool"],
        raw_ref=str(ctx.stdout_path),
        id=finding_id("metadata", ctx.target.value),
        attributes={key: values for key, values in attributes.items() if values},
    )]
