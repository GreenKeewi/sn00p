from dataclasses import dataclass
from urllib.parse import urlsplit

from sn00p.tools.manifest import ToolManifest

_PROXY_SCHEMES = {"http", "https", "socks5", "socks5h"}


@dataclass(frozen=True)
class ProxySettings:
    url: str | None


def parse_proxy(url: str) -> ProxySettings:
    if not isinstance(url, str):
        raise ValueError("proxy must be a URL")
    url = url.strip()
    try:
        parts = urlsplit(url)
        valid_port = parts.port is None or parts.port > 0
        if (parts.scheme in _PROXY_SCHEMES and parts.hostname and valid_port
                and not any(char.isspace() or ord(char) < 32 for char in url)):
            return ProxySettings(url)
    except ValueError:
        pass
    raise ValueError("proxy must be an http, https, socks5, or socks5h URL with a valid host and port")


def apply_proxy(
    manifest: ToolManifest,
    argv: list[str],
    env: dict[str, str],
    proxy: ProxySettings,
) -> tuple[list[str], dict[str, str]] | None:
    if proxy.url is None:
        return argv, env
    if manifest.proxy == "none":
        return None

    proxied_env = {key: value for key, value in env.items() if key.lower() != "no_proxy"}
    if manifest.proxy == "env":
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            proxied_env[key] = proxied_env[key.lower()] = proxy.url
        return argv, proxied_env

    flags = manifest.proxy_flag or []
    if not any("{proxy}" in flag for flag in flags):
        return None
    extra = [flag.replace("{proxy}", proxy.url) for flag in flags]
    # Options after a "--" separator would be read as the target, so insert them before it.
    if "--" in argv:
        cut = argv.index("--")
        return [*argv[:cut], *extra, *argv[cut:]], proxied_env
    return [*argv, *extra], proxied_env
