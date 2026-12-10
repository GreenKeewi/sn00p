import ipaddress
import re
from pathlib import Path
from urllib.parse import urlsplit

import phonenumbers
from tldextract import TLDExtract

from trawl.models import Target

TOOL_TYPES = {"username", "email", "domain", "url", "ip", "phone", "file"}
LAUNCHER_TYPES = {"name", "company", "crypto", "location", "vehicle", "general"}
ALL_TYPES = TOOL_TYPES | LAUNCHER_TYPES

_EMAIL = re.compile(r"[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+")
_CRYPTO = re.compile(
    r"0x[0-9a-fA-F]{40}|[13][1-9A-HJ-NP-Za-km-z]{25,34}|"
    r"(?:bc1[02-9ac-hj-np-z]{11,71}|BC1[02-9AC-HJ-NP-Z]{11,71})"
)
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_DOMAIN_SHAPE = re.compile(rf"(?:{_LABEL}\.)+[a-z]{{2,63}}", re.IGNORECASE | re.ASCII)
_PHONE = re.compile(r"\+?[0-9(). -]+")
_PUBLIC_SUFFIXES = TLDExtract(cache_dir=None, suffix_list_urls=())


def _is_file(value: str) -> bool:
    # Probing a Windows UNC path can contact the share before the user opts in.
    if value.replace("\\", "/").startswith("//"):
        return False
    try:
        return Path(value).is_file()
    except (OSError, ValueError):
        return False


def _is_url(value: str) -> bool:
    try:
        parts = urlsplit(value)
        return bool(parts.scheme and parts.hostname and not any(char.isspace() for char in value))
    except ValueError:
        return False


def _phone_value(value: str, region: str | None) -> str | None:
    if not (region or value.startswith("+")) or not _PHONE.fullmatch(value):
        return None
    try:
        number = phonenumbers.parse(value, region.upper() if region else None)
    except phonenumbers.NumberParseException:
        return None
    if phonenumbers.is_valid_number(number):
        return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)
    return None


def detect(raw: str, forced: str | None = None, region: str | None = None) -> Target:
    value = raw.strip()
    if forced is not None:
        if forced not in ALL_TYPES:
            raise ValueError(f"unknown target type {forced!r}; choose from {', '.join(sorted(ALL_TYPES))}")
        if forced == "phone":
            value = _phone_value(value, region) or value
        return Target(forced, value, raw)

    if _is_file(value):
        return Target("file", value, raw)
    if _is_url(value):
        return Target("url", value, raw)
    if _EMAIL.fullmatch(value):
        return Target("email", value, raw)
    try:
        ipaddress.ip_address(value)
    except ValueError:
        pass
    else:
        return Target("ip", value, raw)
    if _CRYPTO.fullmatch(value):
        return Target("crypto", value, raw)
    phone = _phone_value(value, region)
    if phone is not None:
        return Target("phone", phone, raw)
    if len(value) <= 253 and _DOMAIN_SHAPE.fullmatch(value):
        if _PUBLIC_SUFFIXES(value).suffix:
            return Target("domain", value, raw)
        return Target("username", value, raw, guessed=True, hint="use --type name if this is a person")
    if any(char.isspace() for char in value):
        return Target("name", value, raw)
    return Target("username", value, raw)
