import pytest

from trawl import detect as detection
from trawl.detect import detect


@pytest.mark.parametrize(
    ("raw", "region", "kind", "expected"),
    [
        ("alice@example.com", None, "email", "alice@example.com"),
        ("example.com", None, "domain", "example.com"),
        ("https://example.com/a", None, "url", "https://example.com/a"),
        ("8.8.8.8", None, "ip", "8.8.8.8"),
        ("2001:db8::1", None, "ip", "2001:db8::1"),
        ("+14155552671", None, "phone", "+14155552671"),
        ("4155552671", "US", "phone", "+14155552671"),
        ("bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq", None, "crypto", "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq"),
        ("0x52908400098527886E0F7030069857D2E4169EE7", None, "crypto", "0x52908400098527886E0F7030069857D2E4169EE7"),
        ("John Smith", None, "name", "John Smith"),
        ("torvalds", None, "username", "torvalds"),
    ],
)
def test_detect_kind(raw, region, kind, expected):
    target = detect(raw, region=region)

    assert (target.kind, target.value, target.raw) == (kind, expected, raw)


def test_detect_existing_file(tmp_path):
    file = tmp_path / "evidence report.txt"
    file.touch()

    assert detect(str(file)).kind == "file"


def test_john_dot_smith_is_guessed_username():
    target = detect("john.smith")

    assert target.kind == "username"
    assert target.guessed
    assert "--type name" in target.hint


def test_forced_type_wins():
    assert detect("example.com", forced="company").kind == "company"


def test_unknown_forced_raises():
    with pytest.raises(ValueError, match="type"):
        detect("example.com", forced="other")


def test_whitespace_trimmed():
    target = detect("  torvalds  ")

    assert target.value == "torvalds"
    assert target.raw == "  torvalds  "


@pytest.mark.parametrize("raw", [r"\\server\share\file.txt", "//server/share/file.txt", r"\\?\UNC\server\share\file.txt"])
def test_detect_does_not_probe_unc_paths(monkeypatch, raw):
    def prohibited_stat(value):
        pytest.fail("auto-detection probed a UNC path")

    monkeypatch.setattr(detection, "Path", prohibited_stat)

    assert detect(raw).kind == "username"
    assert detect(raw, forced="file").kind == "file"
