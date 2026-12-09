"""The local interface: upload, run, and serve reports.

Each test starts a real server on an ephemeral port and talks to it over HTTP,
so routing, the upload path and the report handler are all exercised as the
browser would use them.
"""

import json
import os
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from munibond.server import Handler, execute_run, state
from munibond.webui import render_app
from munibond.workspace import Workspace

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


@pytest.fixture()
def live(tmp_path):
    ws = Workspace(str(tmp_path / "ws"))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.workspace = ws
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        yield base, ws
    finally:
        httpd.shutdown()
        httpd.server_close()


def get(url, expect=200):
    try:
        with urllib.request.urlopen(url) as res:
            return res.status, res.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()


def put(url, data):
    req = urllib.request.Request(url, data=data, method="PUT")
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def post(url, payload):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), method="POST"
    )
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


# -- page --------------------------------------------------------------------
def test_index_renders(live):
    base, _ws = live
    code, body = get(base + "/")
    assert code == 200
    text = body.decode()
    assert text.startswith("<!doctype html>")
    assert "Drop files here" in text
    assert "Run an analysis" in text


def test_page_has_no_external_assets(tmp_path):
    """The interface must work offline, so nothing may be fetched remotely."""
    page = render_app(Workspace(str(tmp_path / "ws")))
    for needle in ("src=\"http", "href=\"http", "cdn.", "googleapis"):
        assert needle not in page


def test_page_escapes_the_workspace_path(tmp_path):
    ws = Workspace(str(tmp_path / "<script>"))
    assert "<script>alert" not in render_app(ws)
    assert "&lt;script&gt;" in render_app(ws)


def test_unknown_path_is_404(live):
    base, _ = live
    assert get(base + "/nope")[0] == 404


# -- uploads -----------------------------------------------------------------
def test_upload_a_statement(live):
    base, ws = live
    code, body = put(base + "/api/upload/statement.pdf", b"%PDF-1.4 hello")
    assert code == 200
    assert body["file"]["kind"] == "statement"
    assert len(ws.files("statement")) == 1


def test_upload_a_trade_file(live):
    base, ws = live
    code, body = put(base + "/api/upload/trades.csv", b"cusip,trade_date,par_traded\n")
    assert code == 200
    assert body["file"]["kind"] == "trades"
    assert len(ws.files("trades")) == 1


def test_upload_rejects_an_unsupported_type(live):
    base, _ = live
    code, body = put(base + "/api/upload/notes.docx", b"data")
    assert code == 400
    assert "unsupported file type" in body["error"]


def test_upload_rejects_an_empty_body(live):
    base, _ = live
    code, body = put(base + "/api/upload/a.pdf", b"")
    assert code == 400
    assert "empty" in body["error"]


def test_upload_cannot_write_outside_the_workspace(live):
    base, ws = live
    code, body = put(base + "/api/upload/..%2F..%2F..%2Fevil.pdf", b"%PDF x")
    assert code == 200
    stored = os.path.abspath(body["file"]["path"])
    assert stored.startswith(os.path.abspath(ws.root))
    assert body["file"]["name"] == "evil.pdf"


def test_upload_to_a_wrong_route_is_404(live):
    base, _ = live
    req = urllib.request.Request(base + "/api/nope", data=b"x", method="PUT")
    try:
        urllib.request.urlopen(req)
        raise AssertionError("expected 404")
    except urllib.error.HTTPError as err:
        assert err.code == 404


# -- state -------------------------------------------------------------------
def test_state_lists_files_and_runs(live):
    base, ws = live
    put(base + "/api/upload/s.pdf", b"%PDF x")
    put(base + "/api/upload/t.csv", b"cusip\n")
    code, body = get(base + "/api/state")
    payload = json.loads(body)
    assert code == 200
    assert len(payload["statements"]) == 1
    assert len(payload["trades"]) == 1
    assert payload["root"] == ws.root


def test_state_reports_the_last_run_per_statement(tmp_path):
    ws = Workspace(str(tmp_path / "ws"))
    stored = ws.add_file("s.pdf", b"%PDF x")
    ws.add_run(stored, None)
    payload = state(ws)
    assert payload["statements"][0]["last_run"]["statement_id"] == stored.id


# -- running -----------------------------------------------------------------
def test_run_requires_a_statement_or_a_cusip(live):
    base, _ = live
    code, body = post(base + "/api/run", {})
    assert code == 400
    assert "statement" in body["error"] and "CUSIP" in body["error"]


def test_run_rejects_an_unknown_statement(live):
    base, _ = live
    code, body = post(base + "/api/run", {"statement_id": "missing"})
    assert code == 400
    assert "unknown statement" in body["error"]


def test_run_accepts_cusips_with_no_statement(live):
    base, ws = live
    code, body = post(base + "/api/run", {"cusips": "167593L42, 167593L59"})
    assert code == 200
    run = ws.run(body["run"]["id"])
    assert run.cusips == ["167593L42", "167593L59"]
    assert run.statement_id is None


def test_run_rejects_a_malformed_cusip(live):
    base, _ = live
    code, body = post(base + "/api/run", {"cusips": "TOOSHORT"})
    assert code == 400
    assert "not a CUSIP" in body["error"]


def test_run_carries_the_news_preference(live):
    base, ws = live
    _c, body = post(base + "/api/run", {"cusips": "167593L42", "use_news": False})
    assert ws.run(body["run"]["id"]).use_news is False


def test_run_rejects_a_trade_id_that_is_a_statement(live):
    base, _ = live
    _c, stmt = put(base + "/api/upload/s.pdf", b"%PDF x")
    code, body = post(
        base + "/api/run",
        {"statement_id": stmt["file"]["id"], "trades_id": stmt["file"]["id"]},
    )
    assert code == 400
    assert "trade file" in body["error"]


def test_a_failing_run_is_recorded_not_raised(tmp_path):
    """An unreadable PDF must land as a failed run the interface can show."""
    ws = Workspace(str(tmp_path / "ws"))
    stored = ws.add_file("broken.pdf", b"not really a pdf at all")
    run = ws.add_run(stored, None)
    execute_run(ws, run.id)
    done = ws.run(run.id)
    assert done.status == "failed"
    assert done.error
    assert done.finished_at


def test_a_run_whose_statement_vanished_fails_cleanly(tmp_path):
    ws = Workspace(str(tmp_path / "ws"))
    stored = ws.add_file("s.pdf", b"%PDF x")
    run = ws.add_run(stored, None)
    ws.delete_file(stored.id)
    execute_run(ws, run.id)
    assert ws.run(run.id).status == "failed"


def test_end_to_end_run_produces_every_report(tmp_path, sample_text):
    """A statement through the interface yields the full set of artefacts."""
    ws = Workspace(str(tmp_path / "ws"))
    # The pipeline reads PDFs, so drive execute_run against a text statement by
    # pointing the workspace at a cached extraction of it.
    stored = ws.add_file("sample.pdf", b"%PDF-1.4 placeholder")
    os.makedirs(ws.cache_dir, exist_ok=True)
    with open(os.path.join(ws.cache_dir, "sample.pages.txt"), "w", encoding="utf-8") as fh:
        fh.write(sample_text)
    # Make the cache look newer than the source so it is used.
    os.utime(os.path.join(ws.cache_dir, "sample.pages.txt"), (time.time() + 10,) * 2)

    run = ws.add_run(stored, None)
    execute_run(ws, run.id)
    done = ws.run(run.id)
    assert done.status == "done", done.error
    assert done.summary["n_cusips"] == 7
    assert done.summary["total_par"] == 150_000_000

    out = ws.run_dir(run.id)
    for name in ("report.html", "report.md", "report.txt", "analysis.json",
                 "indicators.csv", "predictions.csv"):
        assert os.path.getsize(os.path.join(out, name)) > 100, name


def test_reports_are_served_and_confined_to_their_run(live, tmp_path):
    base, ws = live
    stored = ws.add_file("s.pdf", b"%PDF x")
    run = ws.add_run(stored, None)
    out = ws.run_dir(run.id)
    with open(os.path.join(out, "report.html"), "w", encoding="utf-8") as fh:
        fh.write("<p>hello</p>")

    code, body = get(f"{base}/runs/{run.id}/report.html")
    assert code == 200 and b"hello" in body
    # The index sits two levels up and must not be reachable.
    assert get(f"{base}/runs/{run.id}/..%2F..%2Findex.json")[0] == 404
    assert get(f"{base}/runs/{run.id}/missing.html")[0] == 404
    assert get(f"{base}/runs/unknownrun/report.html")[0] == 404


def test_run_status_endpoint(live):
    base, ws = live
    stored = ws.add_file("s.pdf", b"%PDF x")
    run = ws.add_run(stored, None)
    code, body = get(f"{base}/api/runs/{run.id}")
    assert code == 200
    assert json.loads(body)["id"] == run.id
    assert get(f"{base}/api/runs/nope")[0] == 404


# -- recurring analysis --------------------------------------------------------
def test_rerun_all_pairs_every_statement_with_the_newest_trades(live):
    base, ws = live
    put(base + "/api/upload/a.pdf", b"%PDF a")
    put(base + "/api/upload/b.pdf", b"%PDF b")
    put(base + "/api/upload/old.csv", b"cusip,trade_date,par_traded\n")
    put(base + "/api/upload/new.csv", b"cusip,trade_date,par_traded\n1,2,3\n")

    code, body = post(base + "/api/rerun-all", {})
    assert code == 200
    assert len(body["started"]) == 2
    # The newest upload is the one every statement is paired with.
    assert body["trades"] == ws.files("trades")[0].name
    for run_id in body["started"]:
        assert ws.run(run_id).trades_name == body["trades"]


def test_rerun_all_with_no_trade_files_still_runs(live):
    base, _ws = live
    put(base + "/api/upload/a.pdf", b"%PDF a")
    code, body = post(base + "/api/rerun-all", {})
    assert code == 200
    assert body["trades"] is None
    assert len(body["started"]) == 1


def test_delete_endpoints(live):
    base, ws = live
    _c, stmt = put(base + "/api/upload/s.pdf", b"%PDF x")
    file_id = stmt["file"]["id"]
    run = ws.add_run(ws.file(file_id), None)

    assert post(base + "/api/delete-run", {"id": run.id})[1]["ok"] is True
    assert post(base + "/api/delete-run", {"id": run.id})[0] == 404
    assert post(base + "/api/delete-file", {"id": file_id})[1]["ok"] is True
    assert post(base + "/api/delete-file", {"id": file_id})[0] == 404
