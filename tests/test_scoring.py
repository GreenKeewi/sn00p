from datetime import datetime, timezone

import pytest

from trawl.models import Fact, Finding, Subject
from trawl.scoring import score_finding

NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)


def _subject(*facts):
    return Subject("jordan", "Jordan Lee", NOW,
                   [Fact(kind, kind, value, "user", None, NOW) for kind, value in facts], [], {}, [])


def _finding(attributes, seeds=(), url=None):
    return Finding("account", "https://example.org/jordan", url, 0.5, [], None,
                   attributes=attributes, seed_facts=list(seeds))


@pytest.mark.parametrize(("emails", "level", "reasons"), [
    ([], "possible", ["name matches", "city matches"]),
    (["JORDAN@example.com"], "strong", ["name matches", "city matches", "email matches"]),
])
def test_name_and_city_match_is_strong_with_email(emails, level, reasons):
    subject = _subject(("name", "Jordan Lee"), ("location", "Toronto"), ("email", "jordan@example.com"))
    finding = _finding({"name": ["Lee, Jordan M."], "location": ["Toronto, Canada"], "emails": emails})

    match = score_finding(finding, subject)

    assert (match.level, match.reasons) == (level, reasons)
    assert match.evidence == ["name", "location", "email"][:len(reasons)]
    assert subject.verdicts == {}


def test_only_username_is_unverified_with_reason():
    subject = _subject(("username", "jlee"))
    finding = _finding({"usernames": ["jlee"], "urls": ["https://example.com/jlee"]}, ["username"])

    match = score_finding(finding, subject)

    assert (match.level, match.reasons, match.evidence) == ("unverified", ["only shares the username"], [])


def test_duplicate_of_seed_username_is_not_a_different_username():
    subject = _subject(("username", "jlee"))
    subject.facts.append(Fact("duplicate", "username", "JLEE", "user", None, NOW))
    finding = _finding({"usernames": ["jlee"]}, ["username"])

    match = score_finding(finding, subject)
    assert (match.level, match.reasons, match.evidence) == ("unverified", ["only shares the username"], [])


def test_seed_fact_not_used_as_evidence():
    subject = _subject(("email", "jordan@example.com"))
    match = score_finding(_finding({"emails": ["jordan@example.com"]}, ["email"]), subject)

    assert (match.level, match.reasons, match.evidence) == ("unverified", ["only found from your email"], [])


@pytest.mark.parametrize(("known", "name", "level"), [
    ("Jordan", "Jordan Lee", "unverified"),
    ("José Núñez", "Nunez, JOSE", "possible"),
    ("Jordan Lee", "Jordan Leeman", "unverified"),
])
def test_name_matching_requires_all_whole_tokens_in_one_name(known, name, level):
    match = score_finding(_finding({"name": [name]}), _subject(("name", known)))
    assert match.level == level
    assert match.evidence == (["name"] if level == "possible" else [])


@pytest.mark.parametrize(("kind", "fact", "attributes", "url", "level"), [
    ("phone", "+1 (415) 555-2671", {"phones": ["+14155552671"]}, None, "possible"),
    ("domain", "www.example.co.uk", {"urls": ["https://staff.example.co.uk/a"]}, None, "possible"),
    ("domain", "example.co.uk", {"urls": ["https://example.co.uk.other.org/a"]}, None, "unverified"),
    ("url", "http://example.com/MyPage/", {}, "https://EXAMPLE.COM/MyPage", "possible"),
    ("url", "https://example.com/MyPage", {}, "https://example.com/mypage", "unverified"),
    ("username", "other_user", {"urls": ["https://example.com/users/Other%5FUser"]}, None, "possible"),
    ("username", "jlee", {"urls": ["https://jlee.example.com/users/jlee-dev?q=jlee"]}, None, "unverified"),
    ("location", "Montréal, Canada", {"location": ["Montreal"]}, None, "possible"),
    ("location", "Ottawa, Canada", {"location": ["Can"]}, None, "unverified"),
])
def test_attribute_matching(kind, fact, attributes, url, level):
    match = score_finding(_finding(attributes, url=url), _subject((kind, fact)))
    assert match.level == level


def test_two_seed_facts_is_strong_evidence():
    subject = _subject(("email", "jordan@example.com"), ("username", "jlee"), ("location", "Toronto"))
    finding = _finding({}, ["email", "username", "username", "missing"])

    match = score_finding(finding, subject)
    assert (match.level, match.reasons, match.evidence) == (
        "possible", ["found from 2 of your facts"], ["email", "username"],
    )

    finding.attributes["location"] = ["Toronto"]
    assert score_finding(finding, subject).level == "strong"


def test_rejected_lead_fact_not_evidence():
    subject = _subject(("username", "jlee"))
    subject.facts.append(Fact("email", "email", "jordan@example.com", "lead", "origin", NOW))
    subject.verdicts["origin"] = "rejected"
    finding = _finding({"emails": ["jordan@example.com"]}, ["username"])

    assert score_finding(finding, subject).level == "unverified"
    finding.seed_facts.append("email")
    assert score_finding(finding, subject).evidence == []


def test_accepted_leads_from_a_finding_do_not_corroborate_it():
    subject = _subject(("username", "jlee"))
    finding = _finding({"emails": ["jordan@example.com"], "phones": ["+14155552671"]}, ["username"])
    subject.facts.extend([
        Fact("email", "email", "jordan@example.com", "lead", finding.id, NOW),
        Fact("phone", "phone", "+14155552671", "lead", finding.id, NOW),
    ])

    assert score_finding(finding, subject).level == "unverified"
    finding.seed_facts.append("email")
    assert score_finding(finding, subject).evidence == []


def test_rejected_finding_has_no_evidence():
    subject = _subject(("email", "jordan@example.com"))
    finding = _finding({"emails": ["jordan@example.com"]})
    subject.verdicts[finding.id] = "rejected"
    match = score_finding(finding, subject)
    assert (match.level, match.evidence) == ("unverified", [])


@pytest.mark.parametrize(("kind", "values", "level"), [
    ("email", ["one@example.com", "two@example.com"], "strong"),
    ("location", ["Old Town", "Toronto", "Ontario"], "strong"),
    ("email", ["one@example.com", "ONE@example.com"], "possible"),
])
def test_independent_match_count(kind, values, level):
    subject = _subject()
    subject.facts = [Fact(str(i), kind, value, "user", None, NOW) for i, value in enumerate(values)]
    match = score_finding(_finding({"emails" if kind == "email" else kind: values}), subject)
    assert match.level == level
