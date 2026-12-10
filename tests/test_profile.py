from datetime import datetime, timezone

from sn00p.models import Fact, Finding, Subject
from sn00p.profile import ProfileSource, build_profile


def test_profile_uses_user_facts_and_only_confirmed_findings():
    now = datetime(2026, 12, 9, tzinfo=timezone.utc)
    url = "https://example.com/jordan"
    confirmed = Finding("account", url, url, 1, [], None, attributes={
        "site": ["Example"], "name": ["jordan lee", "Jordan Li"], "location": ["Montréal"],
        "usernames": ["jlee"], "emails": ["jordan@example.com"], "phones": ["+14165550100"],
        "created": ["2020-04-03"], "joined": ["2018-06"], "image": ["https://example.com/p.png"],
    })
    unknown = Finding("email", "unknown@example.org", None, 1, [], None)
    rejected = Finding("name", "Another Person", None, 1, [], None)
    subject = Subject("s", "Subject label", now, [
        Fact("n", "name", "Jordan Lee", "user", None, now),
        Fact("l", "location", "Toronto", "user", None, now),
        Fact("x", "email", "lead@example.org", "lead", unknown.id, now),
    ], [unknown, rejected, confirmed], {confirmed.id: "confirmed", rejected.id: "rejected"}, [])

    profile = build_profile(subject)
    assert list(profile.sections) == ["names", "usernames", "emails", "phones", "locations", "websites", "photos", "dates"]
    assert [item.value for item in profile.sections["emails"]] == ["jordan@example.com"]
    assert [item.value for item in profile.sections["names"]] == ["Jordan Lee", "Jordan Li"]
    assert profile.sections["names"][0].sources == [ProfileSource("fact you added"), ProfileSource(url, url)]
    assert [(item.value, item.url) for item in profile.sections["websites"]] == [("Example", url)]
    assert profile.sections["photos"][0].url == "https://example.com/p.png"
    assert [item.value for item in profile.sections["dates"]] == ["2018-06 · joined", "2020-04-03 · created"]
    assert list(profile.to_check) == ["names", "locations"]
    assert [item.value for item in profile.to_check["locations"]] == ["Toronto", "Montréal"]


def test_profile_omits_empty_sections_and_rejects_unsafe_links():
    finding = Finding("account", "javascript:bad()", None, 1, [], None, attributes={
        "urls": ["https://"], "image": ["file:///file.png"],
    })
    subject = Subject("s", "Label alone", datetime.now(timezone.utc), [], [finding], {finding.id: "confirmed"}, [])
    profile = build_profile(subject)
    assert not profile.sections
    assert not profile.to_check
