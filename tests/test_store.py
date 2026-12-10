import json
import multiprocessing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from filelock import FileLock, Timeout

from sn00p import store
from sn00p.models import Fact, Finding, RunRecord, ToolStatus
from sn00p.store import (
    SUBJECT_FILE,
    SubjectSchemaError,
    create_subject,
    list_subjects,
    load_subject,
    update_subject,
)


def _append_facts(directory: Path, prefix: str, ready) -> None:
    ready.wait(timeout=15)
    for number in range(20):
        fact = Fact(uuid4().hex[:8], "username", f"{prefix}{number}", "user", None,
                    datetime.now(timezone.utc))
        update_subject(directory, lambda subject: subject.facts.append(fact))


def test_create_and_load_roundtrip(tmp_path):
    subject, directory = create_subject("Jördán Lee", tmp_path)
    assert directory == tmp_path / "jordan-lee"
    assert load_subject(directory) == subject
    assert create_subject("Jordan Lee", tmp_path)[1].name == "jordan-lee-2"

    finding = Finding("account", "https://example.com/profile", None, 0.5, ["tool"], None,
                      attributes={"name": ["Jördán Lee"]}, seed_facts=["1234abcd"])
    now = subject.created_at

    def add_results(current):
        current.facts.append(Fact("1234abcd", "name", current.label, "user", None, now))
        current.findings.append(finding)
        current.verdicts[finding.id] = "confirmed"
        current.runs.append(RunRecord("run1", "1234abcd", now, None,
                                      [ToolStatus("tool", "ok", "done", 0.25)], True, False,
                                      "runs/run1/raw"))
        current.active = True

    saved = update_subject(directory, add_results)
    assert load_subject(directory) == saved
    assert saved.facts[0].added_at == now
    assert saved.runs[0].statuses[0].state == "ok"


@pytest.mark.parametrize(("label", "expected"), [("../CON.txt", "con-t.txt"), ("🙂", "target"),
                                                 ("x" * 300 + ".", "x" * 40)])
def test_subject_slug_is_windows_safe(tmp_path, label, expected):
    subject, directory = create_subject(label, tmp_path)
    assert directory == tmp_path / expected
    assert subject.label == label


def test_update_subject_concurrent_no_lost_writes(tmp_path):
    _, directory = create_subject("Jordan Lee", tmp_path)
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(3)
    prefixes = ("alice", "bob")
    processes = [context.Process(target=_append_facts, args=(directory, prefix, barrier))
                 for prefix in prefixes]
    try:
        for process in processes:
            process.start()
        barrier.wait(timeout=15)
        for process in processes:
            process.join(timeout=15)
            assert process.exitcode == 0
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join()

    facts = load_subject(directory).facts
    assert len(facts) == 40
    assert {fact.value for fact in facts} == {f"{prefix}{n}" for prefix in prefixes for n in range(20)}


@pytest.mark.parametrize("version", [0, 99])
def test_unknown_schema_version_raises_clear_error(tmp_path, version):
    _, directory = create_subject("Jordan Lee", tmp_path)
    path = directory / SUBJECT_FILE
    data = json.loads(path.read_bytes())
    payload = json.dumps({**data, "schema_version": version, "sn00p_version": "9.8.7"})
    path.write_text(payload, encoding="utf-8")

    with pytest.raises(SubjectSchemaError, match=rf"made by sn00p 9\.8\.7, schema {version}\b"):
        update_subject(directory, lambda subject: pytest.fail("incompatible subject was mutated"))
    assert path.read_text(encoding="utf-8") == payload


def test_list_subjects_skips_corrupt_folder(tmp_path):
    subject, good = create_subject("Jordan Lee", tmp_path)
    _, bad = create_subject("Unreadable", tmp_path)
    (bad / SUBJECT_FILE).write_text("{", encoding="utf-8")
    (tmp_path / "unrelated").mkdir()

    [summary] = list_subjects(tmp_path)

    assert (summary.dir, summary.label, summary.fact_count, summary.finding_count) == (
        good, subject.label, 0, 0,
    )
    assert summary.updated_at.tzinfo == timezone.utc


def test_failed_mutation_leaves_saved_subject_intact(tmp_path):
    subject, directory = create_subject("Jordan Lee", tmp_path)

    def fail(current):
        current.label = "Incomplete edit"
        raise ValueError("abort")

    with pytest.raises(ValueError, match="abort"):
        update_subject(directory, fail)
    assert load_subject(directory) == subject


@pytest.fixture
def cases(tmp_path, monkeypatch):
    monkeypatch.setenv("SN00P_HOME", str(tmp_path / "home"))
    return tmp_path / "home" / "cases"


@pytest.mark.parametrize("location", ["outside", "cases root", "missing subject file", "symlink outside"])
def test_delete_refuses_invalid_folder(cases, tmp_path, monkeypatch, location):
    monkeypatch.setattr(store, "send2trash", lambda _: pytest.fail("invalid folder reached trash"))
    cases.mkdir(parents=True)
    if location == "cases root":
        _, subject_folder = create_subject("Subject", cases)
        (subject_folder / SUBJECT_FILE).replace(cases / SUBJECT_FILE)
        folder = cases
    elif location == "missing subject file":
        folder = cases / "empty"
        folder.mkdir()
    else:
        _, folder = create_subject("Outside", tmp_path)
        if location == "symlink outside":
            alias = cases / "alias"
            try:
                alias.symlink_to(folder, target_is_directory=True)
            except OSError as error:
                pytest.skip(f"Cannot create a directory symlink: {error}")
            folder = alias

    with pytest.raises((ValueError, FileNotFoundError)):
        store.delete_subject(folder, permanent=True)
    assert folder.is_dir()


def test_delete_refuses_existing_subject_lock(cases, monkeypatch):
    _, folder = create_subject("Test", cases)
    monkeypatch.setattr(store, "send2trash", lambda _: pytest.fail("locked subject reached trash"))
    with FileLock(folder / ".lock"):
        with pytest.raises(OSError, match=r"This subject is open in another sn00p window\. Close it first\."):
            store.delete_subject(folder)
    assert (folder / SUBJECT_FILE).is_file()


def test_delete_moves_whole_folder_holding_guard(cases, tmp_path, monkeypatch):
    _, folder = create_subject("Test", cases)
    (folder / "report.md").write_text("Report", encoding="utf-8")
    trash = tmp_path / "trash"

    def move(source):
        assert source == folder.resolve()
        with pytest.raises(Timeout), FileLock(cases / f".{folder.name}.lock", timeout=0):
            pytest.fail("subject guard was released before moving")
        source.rename(trash)

    monkeypatch.setattr(store, "send2trash", move)
    assert store.delete_subject(folder) == "trash"
    assert not folder.exists()
    assert (trash / "report.md").is_file()
    assert (trash / SUBJECT_FILE).is_file()
    with pytest.raises(FileNotFoundError):
        update_subject(folder, lambda _: pytest.fail("deleted subject was rewritten"))
    assert not folder.exists()


def test_delete_permanently_only_when_allowed(cases, monkeypatch):
    _, folder = create_subject("Test", cases)

    def no_trash(_):
        raise OSError("Trash unavailable")

    monkeypatch.setattr(store, "send2trash", no_trash)
    with pytest.raises(store.TrashUnavailableError, match="Could not move this subject to the trash"):
        store.delete_subject(folder)
    assert (folder / SUBJECT_FILE).is_file()
    assert store.delete_subject(folder, permanent=True) == "deleted"
    assert not folder.exists()


def test_delete_refuses_subject_replaced_after_preview(cases, tmp_path, monkeypatch):
    subject, folder = create_subject("Test", cases)
    folder.rename(tmp_path / "original")
    replacement, _ = create_subject("Test", cases)
    monkeypatch.setattr(store, "send2trash", lambda _: pytest.fail("replacement subject reached trash"))
    with pytest.raises(ValueError, match="This subject changed"):
        store.delete_subject(folder, expected_id=subject.id)
    assert load_subject(folder) == replacement
