from datetime import datetime, timezone

from trawl.leads import Lead, leads_for
from trawl.models import Fact, Finding, Subject
from trawl.store import add_lead, create_subject, load_subject, update_subject

NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)


def _subject():
    return Subject("jordan", "Jordan Lee", NOW, [
        Fact("name", "name", "Jordan Lee", "user", None, NOW),
        Fact("email", "email", "jordan@example.com", "user", None, NOW),
    ], [], {}, [])


def _finding(profile, **attributes):
    return Finding("account", f"https://example.org/{profile}", None, 0.5, [], None, attributes=attributes)


def test_leads_exclude_existing_facts_rejected_findings_and_invalid_values():
    subject = _subject()
    subject.facts.append(Fact("url", "url", "http://example.net/contact/", "user", None, NOW))
    subject.facts.append(Fact("domain", "domain", "www.example.net", "user", None, NOW))
    accepted = _finding("one", emails=["JORDAN@example.com", "bad-email", "alt@example.com"],
                        phones=["+1 (415) 555-2671", "+10"], usernames=["bad value", ""],
                        urls=["https://EXAMPLE.NET/contact", "https://example.com:bad/", "javascript:alert(1)"])
    rejected = _finding("two", emails=["rejected@example.com"])
    subject.findings = [accepted, rejected]
    subject.verdicts[rejected.id] = "rejected"

    assert leads_for(subject) == [Lead("email", "alt@example.com", accepted.id, "strong"),
                                  Lead("phone", "+14155552671", accepted.id, "strong")]


def test_leads_skip_big_platform_domains():
    subject = _subject()
    finding = _finding("one", urls=["https://www.github.com/jlee", "https://staff.example.co.uk/about"])
    subject.findings = [finding]

    assert {(lead.kind, lead.value) for lead in leads_for(subject)} == {("domain", "example.co.uk")}


def test_leads_sorted_by_level_and_keeps_best_source():
    subject = _subject()
    weak = _finding("one", usernames=["weak", "SHARED"])
    possible = _finding("two", name=["Jordan Lee"], usernames=["middle"])
    strong = _finding("three", name=["Jordan Lee"], emails=["jordan@example.com"], usernames=["shared"])
    subject.findings = [weak, possible, strong]

    assert leads_for(subject) == [Lead("username", "shared", strong.id, "strong"),
                                  Lead("username", "middle", possible.id, "possible"),
                                  Lead("username", "weak", weak.id, "unverified")]


def test_add_lead_creates_lead_fact(tmp_path):
    _, directory = create_subject("Jordan Lee", tmp_path)
    finding = _finding("one", emails=["Alt@example.com"])
    update_subject(directory, lambda subject: subject.findings.append(finding))
    [lead] = leads_for(load_subject(directory))

    fact = add_lead(directory, lead)
    assert (fact.kind, fact.value, fact.source, fact.from_finding) == (
        "email", "Alt@example.com", "lead", finding.id,
    )
    assert len(fact.id) == 8 and int(fact.id, 16) >= 0
    assert load_subject(directory).facts == [fact]
    assert add_lead(directory, Lead("email", "alt@example.com", finding.id, "unverified")) == fact
    assert load_subject(directory).facts == [fact]


def test_found_emails_become_leads_but_infrastructure_never_does():
    subject = _subject()
    subject.findings = [
        Finding("email", "press@lee.dev", None, 0.5, ["theHarvester"], None),
        Finding("subdomain", "mail.lee.dev", None, 0.5, ["subfinder"], None, attributes={"emails": ["x@lee.dev"]}),
    ]
    assert [(lead.kind, lead.value) for lead in leads_for(subject)] == [("email", "press@lee.dev")]
