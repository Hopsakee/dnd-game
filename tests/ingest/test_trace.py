"""trace: the record of a conversion, and whether a checker's findings are all
answered (BUILD_PLAN 8.4)."""

import hashlib

import yaml

from adventure_ingest.cli import main

from .conftest import TEST_BOOK, Folder

BOOK = TEST_BOOK / "book" / "book.pdf"
FINDING = {"id": "f1", "stage": "items", "kind": "missing",
           "passage": "p. 3: a rusty handaxe", "problem": "no handaxe in room 1"}


def _folder(tmp_path, *findings, checker="claude-opus-5-6") -> Folder:
    folder = Folder(tmp_path / "millers_cellar")
    assert main(["trace", str(folder.path), str(BOOK), "--converter", "claude-fable-5-2"]) == 0
    if checker:
        folder.write("findings.yaml", {"checker": checker, "findings": list(findings)})
    return folder


def _problems(folder, capsys) -> str:
    capsys.readouterr()
    code = main(["check", "trace", str(folder.path)])
    out = capsys.readouterr().out
    assert (code == 0) == ("passed" in out)
    return out


def test_a_trace_names_its_book_by_checksum_the_model_and_the_skills(tmp_path):
    trace = _folder(tmp_path).read("trace.yaml")
    assert trace["sources"] == [
        {"file": "book.pdf", "sha256": hashlib.sha256(BOOK.read_bytes()).hexdigest()}]
    assert (trace["book_id"], trace["converter"]) == ("millers_cellar", "claude-fable-5-2")
    assert trace["skills_commit"]


def test_a_second_start_does_not_wipe_the_calls(tmp_path, capsys):
    folder = _folder(tmp_path)
    before = folder.read("trace.yaml")
    assert main(["trace", str(folder.path), str(BOOK), "--converter", "x"]) == 1
    assert folder.read("trace.yaml") == before


def test_every_finding_needs_an_answer_and_a_rejection_a_reason(tmp_path, capsys):
    folder = _folder(tmp_path, FINDING, {**FINDING, "id": "f2", "answer": "rejected"},
                     {**FINDING, "id": "f3", "answer": "fixed"})
    out = _problems(folder, capsys)
    assert "'f1' has no answer" in out and "'f2' is rejected without a reason" in out
    assert "f3" not in out


def test_an_answered_trace_passes(tmp_path, capsys):
    folder = _folder(tmp_path, {**FINDING, "answer": "fixed"})
    assert "check trace: passed" in _problems(folder, capsys)


def test_a_checker_of_the_converters_own_model_is_not_enough(tmp_path, capsys):
    same = _folder(tmp_path / "a", checker="claude-fable-5-2")
    none = _folder(tmp_path / "b", checker=None)
    for folder in (same, none):
        assert "no checker other than" in _problems(folder, capsys)
    same.write("findings_gemini.yaml", {"checker": "gemini", "findings": []})
    assert "passed" in _problems(same, capsys)


def test_a_play_flag_points_at_the_call_behind_it(tmp_path, capsys):
    folder = _folder(tmp_path)
    call = {"id": "stuck_door_dc", "stage": "items", "passage": "p. 3: a stuck door, no DC",
            "open": "how hard it is", "choice": "DC 10", "reason": "simple wood"}
    flag = {"date": "2027-01-01", "flag": "the door was too easy", "cause": "stuck_door_dc"}
    folder.edit("trace.yaml", lambda t: t.update(calls=[call], play_flags=[flag]))
    assert "passed" in _problems(folder, capsys)
    folder.edit("trace.yaml", lambda t: t["play_flags"][0].update(cause="nothing"))
    assert "'nothing', which is no call or finding" in _problems(folder, capsys)


def test_problems_never_quote_the_book(tmp_path, capsys):
    """Jelle sees the command's output, and may still have to play the book."""
    folder = _folder(tmp_path, FINDING, {**FINDING, "id": "f2", "kind": "strange"})
    folder.edit("trace.yaml", lambda t: t.update(calls=[{"id": "x", "passage": "the handaxe"}]))
    assert "handaxe" not in _problems(folder, capsys)
    assert yaml.safe_load((folder.path / "trace.yaml").read_text())["calls"]
