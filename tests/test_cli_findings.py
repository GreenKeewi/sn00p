from datetime import datetime, timezone

from rich.console import Console

from sn00p.cli import _print_findings
from sn00p.models import Fact, Finding, Subject

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)


def test_cli_summarises_infrastructure_instead_of_listing_it(tmp_path):
    subject = Subject("x", "example.com", NOW, [Fact("f1", "domain", "example.com", "user", None, NOW)], [
        *(Finding("subdomain", f"h{i}.example.com", None, 0.5, ["subfinder"], None, id=f"s{i}") for i in range(1500)),
        Finding("email", "press@example.com", None, 0.5, ["theHarvester"], None, id="e1"),
    ], {}, [])
    console = Console(record=True, width=120)
    _print_findings(console, subject, tmp_path)
    text = console.export_text()
    assert "Infrastructure: 1,500 subdomains" in text
    assert "press@example.com" in text
    assert "h7.example.com" not in text
