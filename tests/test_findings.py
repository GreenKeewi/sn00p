from trawl.findings import merge_findings, suggest_next
from trawl.models import Finding, Target


def _finding(value, source, *, kind="email", url=None, confidence=0.5):
    return Finding(kind, value, url, confidence, [source], None)


def test_merge_dedups_case_insensitive_email():
    first = _finding("Alice@example.com", "first")
    second = _finding("alice@example.com", "second", confidence=1.0)

    [finding] = merge_findings([first, second])

    assert finding.value == first.value
    assert finding.confidence == 1.0
    assert first.confidence == 0.5


def test_merge_keeps_all_sources():
    first = _finding("alice@example.com", "z")
    second = _finding("alice@example.com", "a", url="https://example.com/")
    third = _finding("alice@example.com", "z", url="https://other.example.com/")

    [finding] = merge_findings([first, second, third])

    assert finding.sources == ["a", "z"]
    assert finding.url == second.url
    assert first.sources == ["z"]


def test_suggest_next_excludes_self_and_caps_10():
    target = Target("email", "alice@example.com", "alice@example.com")
    findings = [
        _finding("ALICE@example.com", "a"),
        _finding("alice2@example.com", "a"),
        _finding("ALICE2@example.com", "b"),
        _finding("https://example.com/", "a", kind="url"),
        *[_finding(f"user{i}", "b", kind="username") for i in range(20)],
    ]

    suggestions = suggest_next(target, findings)

    assert len(suggestions) == 10
    assert [(item.kind, item.value) for item in suggestions] == [
        ("email", "alice2@example.com"), *[("username", f"user{i}") for i in range(9)]
    ]
