"""The persistent workspace behind the upload interface."""

import json
import os

import pytest

from munibond.workspace import (
    MAX_UPLOAD_BYTES,
    Workspace,
    default_root,
    safe_filename,
)


@pytest.fixture()
def ws(tmp_path):
    return Workspace(str(tmp_path / "wsroot"))


# -- filename safety ---------------------------------------------------------
@pytest.mark.parametrize(
    "given,expected",
    [
        ("statement.pdf", "statement.pdf"),
        ("../../../etc/passwd", "passwd"),
        ("..\\..\\windows\\system32\\evil.pdf", "evil.pdf"),
        ("/absolute/path/file.pdf", "file.pdf"),
        ("name with spaces.pdf", "name_with_spaces.pdf"),
        ("odd;rm -rf ~.pdf", "odd_rm_-rf_.pdf"),
        ("....pdf", "pdf"),
        ("", "upload"),
    ],
)
def test_safe_filename(given, expected):
    assert safe_filename(given) == expected


def test_safe_filename_is_length_capped():
    assert len(safe_filename("x" * 500 + ".pdf")) <= 150


def test_upload_cannot_escape_the_workspace(ws):
    stored = ws.add_file("../../../evil.pdf", b"%PDF-1.4 test")
    assert os.path.abspath(stored.path).startswith(os.path.abspath(ws.root))
    assert stored.name == "evil.pdf"
    assert os.path.dirname(stored.path) == os.path.join(ws.root, "statements")


# -- file kinds --------------------------------------------------------------
def test_kind_is_inferred_from_the_extension(ws):
    assert ws.kind_for("a.pdf") == "statement"
    assert ws.kind_for("a.xlsx") == "trades"
    assert ws.kind_for("a.csv") == "trades"
    assert ws.kind_for("a.docx") is None


def test_unsupported_type_is_rejected(ws):
    with pytest.raises(ValueError, match="unsupported file type"):
        ws.add_file("notes.docx", b"data")


def test_empty_file_is_rejected(ws):
    with pytest.raises(ValueError, match="empty"):
        ws.add_file("a.pdf", b"")


def test_oversize_file_is_rejected(ws, monkeypatch):
    monkeypatch.setattr("munibond.workspace.MAX_UPLOAD_BYTES", 10)
    with pytest.raises(ValueError, match="limit"):
        ws.add_file("a.pdf", b"x" * 11)


# -- storage -----------------------------------------------------------------
def test_files_are_stored_and_listed(ws):
    stmt = ws.add_file("statement.pdf", b"%PDF-1.4 one")
    trade = ws.add_file("trades.csv", b"cusip,trade_date,par_traded\n")
    assert [f.id for f in ws.files("statement")] == [stmt.id]
    assert [f.id for f in ws.files("trades")] == [trade.id]
    assert len(ws.files()) == 2
    assert ws.file(stmt.id).name == "statement.pdf"
    assert ws.file("nope") is None


def test_reuploading_identical_content_updates_in_place(ws):
    first = ws.add_file("s.pdf", b"%PDF same")
    second = ws.add_file("s.pdf", b"%PDF same")
    assert first.id == second.id
    assert len(ws.files("statement")) == 1


def test_a_different_file_with_the_same_name_is_kept_separately(ws):
    first = ws.add_file("s.pdf", b"%PDF one")
    second = ws.add_file("s.pdf", b"%PDF two")
    assert first.id != second.id
    assert first.name != second.name
    assert len(ws.files("statement")) == 2
    # Neither original is lost.
    assert open(first.path, "rb").read() == b"%PDF one"
    assert open(second.path, "rb").read() == b"%PDF two"


def test_delete_removes_the_file_and_the_record(ws):
    stored = ws.add_file("s.pdf", b"%PDF x")
    assert ws.delete_file(stored.id) is True
    assert not os.path.exists(stored.path)
    assert ws.files("statement") == []
    assert ws.delete_file(stored.id) is False


# -- runs --------------------------------------------------------------------
def test_run_lifecycle(ws):
    stmt = ws.add_file("s.pdf", b"%PDF x")
    trade = ws.add_file("t.csv", b"cusip\n")
    run = ws.add_run(stmt, trade)
    assert run.status == "queued"
    assert run.trades_name == "t.csv"

    ws.update_run(run.id, status="done", summary={"n_cusips": 34})
    assert ws.run(run.id).status == "done"
    assert ws.run(run.id).summary["n_cusips"] == 34
    assert ws.last_run_for(stmt.id).id == run.id

    assert ws.delete_run(run.id) is True
    assert ws.run(run.id) is None


def test_run_without_trades(ws):
    stmt = ws.add_file("s.pdf", b"%PDF x")
    run = ws.add_run(stmt, None)
    assert run.trades_id is None
    assert run.trades_name is None


def test_runs_are_newest_first(ws):
    stmt = ws.add_file("s.pdf", b"%PDF x")
    ids = [ws.add_run(stmt, None).id for _ in range(3)]
    assert [r.id for r in ws.runs()][0] in ids
    assert len(ws.runs(limit=2)) == 2


# -- persistence -------------------------------------------------------------
def test_index_survives_a_restart(tmp_path):
    root = str(tmp_path / "ws")
    first = Workspace(root)
    stored = first.add_file("s.pdf", b"%PDF x")
    first.add_run(stored, None)

    second = Workspace(root)
    assert [f.id for f in second.files()] == [stored.id]
    assert len(second.runs()) == 1


def test_a_corrupt_index_does_not_prevent_startup(tmp_path):
    root = tmp_path / "ws"
    Workspace(str(root))
    (root / "index.json").write_text("{ not json")
    ws = Workspace(str(root))
    assert ws.files() == []
    stored = ws.add_file("s.pdf", b"%PDF x")
    assert json.loads((root / "index.json").read_text())["files"][0]["id"] == stored.id


def test_default_root_follows_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("MUNIBOND_HOME", str(tmp_path / "custom"))
    assert default_root() == str(tmp_path / "custom")
    monkeypatch.delenv("MUNIBOND_HOME")
    assert default_root().endswith(".munibond")


def test_upload_limit_is_sane():
    assert MAX_UPLOAD_BYTES >= 64 * 1024 * 1024
