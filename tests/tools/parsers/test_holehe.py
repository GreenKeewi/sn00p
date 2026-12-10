import shutil
from pathlib import Path

import pytest

from trawl.models import Target, finding_id
from trawl.tools.manifest import load_manifests

FIXTURES = Path(__file__).parents[2] / "fixtures" / "holehe"
CSV_NAME = "holehe_1796871665_test@example.com_results.csv"


def _parse(tmp_path, csv_fixture=None, stdout=b"", exit_code=1):
    from trawl.tools.parsers import ParseContext, parse

    if csv_fixture is not None:
        shutil.copyfile(FIXTURES / csv_fixture, tmp_path / CSV_NAME)
    (tmp_path / "stdout.txt").write_bytes(stdout)
    target = Target("email", "test@example.com", "test@example.com")
    return parse("holehe", ParseContext(target, tmp_path / "stdout.txt", tmp_path / "stderr.txt", tmp_path, exit_code))


def test_holehe_recorded_run_has_no_accounts(tmp_path):
    stdout = (FIXTURES / "recorded_stdout.txt").read_bytes()
    assert _parse(tmp_path, "recorded_results.csv", stdout).findings == []


def test_holehe_parses_fixture(tmp_path):
    findings = _parse(tmp_path, "used_results.csv").findings

    assert [f.value for f in findings] == [
        "https://github.com", "https://en.gravatar.com", "https://mail.ru", "https://protonmail.ch",
    ]
    assert all(f.kind == "account" and f.url == f.value and f.sources == ["holehe"] for f in findings)
    by_value = {f.value: f for f in findings}

    github = by_value["https://github.com"]
    assert github.id == finding_id("account", "https://github.com")
    assert github.attributes == {}
    assert Path(github.raw_ref) == tmp_path / CSV_NAME

    # Masked recovery values stay visible but are kept out of emails/phones (leads and scoring).
    assert by_value["https://mail.ru"].attributes == {
        "masked_emails": ["f***@example.org", "t***@example.net"],
        "masked_phones": ["+7 (***) ***-**-12"],
    }
    assert by_value["https://en.gravatar.com"].attributes == {
        "name": ["Fixture Person"], "urls": ["https://gravatar.com/fixtureperson"],
    }
    assert by_value["https://protonmail.ch"].attributes == {"created": ["2016-03-04 05:06:07"]}


def test_holehe_unmasked_recovery_values_are_emails_and_phones(tmp_path):
    (tmp_path / CSV_NAME).write_text(
        "name,domain,method,frequent_rate_limit,rateLimit,exists,emailrecovery,phoneNumber,others\r\n"
        'adobe,adobe.com,password recovery,False,False,True,"backup@example.org, b***@example.net",+15555550100,\r\n',
        encoding="utf-8",
    )
    from trawl.tools.parsers import ParseContext, parse

    target = Target("email", "test@example.com", "test@example.com")
    ctx = ParseContext(target, tmp_path / "stdout.txt", tmp_path / "stderr.txt", tmp_path, 1)
    [finding] = parse("holehe", ctx).findings
    assert finding.value == "https://adobe.com"
    assert finding.attributes == {
        "emails": ["backup@example.org"], "masked_emails": ["b***@example.net"], "phones": ["+15555550100"],
    }


def test_holehe_falls_back_to_stdout_when_csv_export_crashed(tmp_path):
    # Issue #330: export_csv can raise after print_result already listed the used sites.
    stdout = b"\n".join([
        b"Twitter : @palenath",
        b"**********************",
        b"   test@example.com",
        b"[+] github.com",
        b"[+] mail.ru f***@example.org / +7 (***) ***-**-12",
        b"[+] github.com",
        b"[+] Email used, [-] Email not used, [x] Rate limit",
        b"117 websites checked in 2.03 seconds",
    ])
    findings = _parse(tmp_path, stdout=stdout).findings

    assert [f.value for f in findings] == ["https://github.com", "https://mail.ru"]


@pytest.mark.parametrize("stdout", [b"", b"\x00\xff garbage [+]", b"[+] not a domain\n[+] ../etc"])
def test_holehe_empty_or_malformed_output_no_crash(tmp_path, stdout):
    assert _parse(tmp_path, stdout=stdout).findings == []


def test_holehe_stdout_missing_no_crash(tmp_path):
    from trawl.tools.parsers import ParseContext, parse

    target = Target("email", "test@example.com", "test@example.com")
    ctx = ParseContext(target, tmp_path / "missing.txt", tmp_path / "stderr.txt", tmp_path, 1)
    assert parse("holehe", ctx).findings == []


@pytest.mark.parametrize("content", [
    "",
    "name,domain\n",
    "not,a,holehe\ncsv,file,at all\n",
    'name,domain,exists,others\nx,"unterminated,True,{\n',
    "name,domain,exists,rateLimit,others\nx,evil..com,True,False,\"__import__('os')\"\n",
])
def test_holehe_malformed_csv_no_crash(tmp_path, content):
    (tmp_path / CSV_NAME).write_text(content, encoding="utf-8")
    (tmp_path / "stdout.txt").write_bytes(b"")
    from trawl.tools.parsers import ParseContext, parse

    target = Target("email", "test@example.com", "test@example.com")
    ctx = ParseContext(target, tmp_path / "stdout.txt", tmp_path / "stderr.txt", tmp_path, 1)
    assert parse("holehe", ctx).findings == []


def test_holehe_manifest_valid():
    from trawl.tools.parsers import REGISTRY

    manifest = load_manifests()["holehe"]
    assert manifest.parser in REGISTRY
    assert manifest.author == "megadose"
    assert manifest.license == "GPL-3.0"
    assert manifest.repo == "https://github.com/megadose/holehe"
    assert manifest.version == "1.61"
    assert manifest.install.package == "holehe"
    assert manifest.maintained is False
    assert manifest.success_exit_codes == [0, 1]
    assert manifest.proxy == "env"

    passive = manifest.modes_for("email", active=False)
    assert [mode.name for mode in passive] == ["default"]
    assert passive[0].args[:1] == ["-NP"]
    # -NP must come before "--", or argparse would read it as a second email and ignore it.
    assert passive[0].args.index("-NP") < passive[0].args.index("--")
    active = [mode for mode in manifest.modes_for("email", active=True) if mode.opsec == "active"]
    assert [mode.name for mode in active] == ["active"]
    assert "-NP" not in active[0].args and "-NP" not in manifest.command
    assert manifest.modes_for("username", active=True) == []
