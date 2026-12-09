"""A local web interface for uploading filings and running recurring analysis.

Runs on the loopback interface only, on the standard library's HTTP server, so
there is nothing to install and nothing is exposed off the machine. Uploads go
to a :class:`~munibond.workspace.Workspace`, which keeps the files, the runs and
the parsing caches together; re-running a statement against a newer trade
extract is then a two-click operation rather than a re-upload.

Start it with ``munibond serve``.
"""

from __future__ import annotations

import json
import os
import threading
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .pipeline import AnalysisOptions, analyze_document, analyze_pdf
from .report import render_console, render_html, render_markdown, write_csvs
from .webui import render_app
from .workspace import MAX_UPLOAD_BYTES, Workspace


# ---------------------------------------------------------------------------
# Running an analysis in the background
# ---------------------------------------------------------------------------
def execute_run(ws: Workspace, run_id: str) -> None:
    """Run the pipeline for *run_id* and write its reports into the run folder."""
    run = ws.run(run_id)
    if run is None:
        return
    statement = ws.file(run.statement_id) if run.statement_id else None
    trades = ws.file(run.trades_id) if run.trades_id else None
    cusips = list(run.cusips or [])
    if statement is None and not cusips:
        ws.update_run(run_id, status="failed",
                      error="neither a statement nor a CUSIP to work from",
                      finished_at=_now())
        return

    ws.update_run(run_id, status="running")
    try:
        # Every extract ever uploaded serves as the price library, so a CUSIP
        # covered by last month's file still resolves when this month's is the
        # one selected for the comparison.
        trade_folder = os.path.join(ws.root, "trades")
        has_library = any(
            n.lower().endswith((".xlsx", ".xlsm", ".csv", ".tsv"))
            for n in os.listdir(trade_folder)
        ) if os.path.isdir(trade_folder) else False

        options = AnalysisOptions(
            cache_dir=ws.cache_dir,
            trades_path=trades.path if trades else None,
            cusips=cusips,
            use_news=bool(run.use_news),
            price_provider=f"trades:{trade_folder}" if has_library else None,
        )
        if statement is not None:
            result = analyze_pdf(statement.path, options)
        else:
            # CUSIPs with no filing: the pipeline runs over an empty document.
            from .pdf import load_text

            result = analyze_document(load_text("(no statement)", ""), options)
        out_dir = ws.run_dir(run_id)
        with open(os.path.join(out_dir, "report.html"), "w", encoding="utf-8") as fh:
            fh.write(render_html(result))
        with open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8") as fh:
            fh.write(render_markdown(result))
        with open(os.path.join(out_dir, "report.txt"), "w", encoding="utf-8") as fh:
            fh.write(render_console(result))
        with open(os.path.join(out_dir, "analysis.json"), "w", encoding="utf-8") as fh:
            json.dump(result.to_dict(), fh, indent=2)
        write_csvs(result, out_dir)

        s = result.summary
        fit = (result.calibration or {}).get("fit") or {}
        ws.update_run(
            run_id,
            status="done",
            finished_at=_now(),
            summary={
                "issuer": s.issuer,
                "obligor": s.obligor,
                "total_par": s.total_par,
                "n_cusips": s.n_cusips,
                "os_date": s.os_date.isoformat() if s.os_date else None,
                "price_score": s.composite_price_score,
                "volume_score": s.composite_volume_score,
                "price_verdict": s.price_verdict,
                "volume_verdict": s.volume_verdict,
                "indicators_found": s.indicators_found,
                "indicators_total": s.indicators_total,
                "mae_bp": fit.get("mae_bp_after"),
                "matched_trades": result.trades.n_matched if result.trades else 0,
                "situation": result.situation.situation if result.situation else None,
                "cusips": cusips,
                "news_items": len(result.situation.news.items)
                if (result.situation and result.situation.news) else 0,
                "warnings": result.warnings,
            },
        )
    except Exception as exc:  # pragma: no cover - surfaced in the UI
        ws.update_run(
            run_id,
            status="failed",
            finished_at=_now(),
            error=f"{type(exc).__name__}: {exc}",
        )
        traceback.print_exc()


def _now() -> str:
    import datetime as dt

    return dt.datetime.now().replace(microsecond=0).isoformat()


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "munibond"
    workspace: Workspace  # set on the server instance

    # Quieter logs: one line per request, no HTML noise.
    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        if self.path.startswith("/api/runs/") and self.command == "GET":
            return  # status polling
        print(f"  {self.command} {self.path}")

    # -- routing --------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        ws = self.server.workspace  # type: ignore[attr-defined]

        if path in ("/", "/index.html"):
            return self._html(render_app(ws))
        if path == "/api/state":
            return self._json(state(ws))
        if path.startswith("/api/runs/"):
            run = ws.run(path.rsplit("/", 1)[-1])
            return self._json(run.to_dict() if run else {"error": "unknown run"},
                              200 if run else 404)
        if path.startswith("/runs/"):
            return self._run_file(ws, path)
        return self._text("not found", 404)

    def do_PUT(self) -> None:  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        ws = self.server.workspace  # type: ignore[attr-defined]
        if not path.startswith("/api/upload/"):
            return self._text("not found", 404)

        filename = urllib.parse.unquote(path[len("/api/upload/"):])
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return self._json({"error": "empty upload"}, 400)
        if length > MAX_UPLOAD_BYTES:
            return self._json(
                {"error": f"file is over the {MAX_UPLOAD_BYTES / 1e6:.0f} MB limit"}, 413
            )
        data = self._read_exactly(length)
        try:
            stored = ws.add_file(filename, data)
        except ValueError as exc:
            return self._json({"error": str(exc)}, 400)
        return self._json({"file": stored.to_dict()})

    def do_POST(self) -> None:  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        ws = self.server.workspace  # type: ignore[attr-defined]
        payload = self._body_json()

        if path == "/api/run":
            from .situations import normalise_cusips

            cusips = normalise_cusips([payload.get("cusips") or ""])
            bad = [c for c in cusips if not (len(c) == 9 and c.isalnum())]
            if bad:
                return self._json(
                    {"error": "not a CUSIP (expected 9 characters): "
                              + ", ".join(bad)}, 400)

            statement = None
            if payload.get("statement_id"):
                statement = ws.file(payload["statement_id"])
                if statement is None or statement.kind != "statement":
                    return self._json({"error": "unknown statement"}, 400)
            if statement is None and not cusips:
                return self._json(
                    {"error": "choose a statement, enter a CUSIP, or both"}, 400)
            trades = None
            if payload.get("trades_id"):
                trades = ws.file(payload["trades_id"])
                if trades is None or trades.kind != "trades":
                    return self._json({"error": "unknown trade file"}, 400)
            run = ws.add_run(statement, trades, cusips=cusips,
                             use_news=bool(payload.get("use_news", True)))
            threading.Thread(
                target=execute_run, args=(ws, run.id), daemon=True
            ).start()
            return self._json({"run": run.to_dict()})

        if path == "/api/delete-file":
            ok = ws.delete_file(payload.get("id", ""))
            return self._json({"ok": ok}, 200 if ok else 404)

        if path == "/api/delete-run":
            ok = ws.delete_run(payload.get("id", ""))
            return self._json({"ok": ok}, 200 if ok else 404)

        if path == "/api/rerun-all":
            # Re-run every statement against the newest trade extract: the
            # recurring case, when a fresh month of trade data arrives.
            trade_files = ws.files("trades")
            newest = trade_files[0] if trade_files else None
            started = []
            for statement in ws.files("statement"):
                run = ws.add_run(statement, newest, use_news=True)
                threading.Thread(
                    target=execute_run, args=(ws, run.id), daemon=True
                ).start()
                started.append(run.id)
            return self._json({"started": started,
                               "trades": newest.name if newest else None})

        return self._text("not found", 404)

    # -- helpers --------------------------------------------------------
    def _read_exactly(self, length: int) -> bytes:
        chunks = []
        remaining = length
        while remaining > 0:
            chunk = self.rfile.read(min(remaining, 1 << 20))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _body_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self._read_exactly(length) or b"{}")
        except json.JSONDecodeError:
            return {}

    def _run_file(self, ws: Workspace, path: str) -> None:
        parts = [p for p in path.split("/") if p]
        if len(parts) < 3:
            return self._text("not found", 404)
        run_id, name = parts[1], parts[2]
        if ws.run(run_id) is None:
            return self._text("not found", 404)
        safe = os.path.basename(name)
        target = os.path.join(ws.run_dir(run_id), safe)
        # Confine reads to the run's own folder.
        if not os.path.abspath(target).startswith(os.path.abspath(ws.run_dir(run_id))):
            return self._text("not found", 404)
        if not os.path.exists(target):
            return self._text("not found", 404)
        ctype = {
            ".html": "text/html; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".csv": "text/csv; charset=utf-8",
            ".md": "text/markdown; charset=utf-8",
            ".txt": "text/plain; charset=utf-8",
        }.get(os.path.splitext(safe)[1], "application/octet-stream")
        with open(target, "rb") as fh:
            body = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _html(self, text: str, code: int = 200) -> None:
        self._send(text.encode("utf-8"), "text/html; charset=utf-8", code)

    def _json(self, payload, code: int = 200) -> None:
        self._send(json.dumps(payload).encode("utf-8"),
                   "application/json; charset=utf-8", code)

    def _text(self, text: str, code: int = 200) -> None:
        self._send(text.encode("utf-8"), "text/plain; charset=utf-8", code)

    def _send(self, body: bytes, ctype: str, code: int) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:  # pragma: no cover - client went away
            pass


def state(ws: Workspace) -> dict:
    """Everything the page needs to draw itself."""
    return {
        "root": ws.root,
        "statements": [
            {**f.to_dict(), "last_run": (lr.to_dict() if (lr := ws.last_run_for(f.id)) else None)}
            for f in ws.files("statement")
        ],
        "trades": [f.to_dict() for f in ws.files("trades")],
        "runs": [r.to_dict() for r in ws.runs(limit=50)],
    }


def serve(root: str | None = None, port: int = 8787, host: str = "127.0.0.1",
          open_browser: bool = True) -> None:
    ws = Workspace(root)
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.workspace = ws  # type: ignore[attr-defined]
    url = f"http://{host}:{port}/"
    print(f"Muni Bond Tool interface on {url}")
    print(f"  workspace: {ws.root}")
    print("  press Ctrl-C to stop")
    if open_browser:
        threading.Timer(0.6, _open, args=(url,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()


def _open(url: str) -> None:  # pragma: no cover - convenience
    import webbrowser

    try:
        webbrowser.open(url)
    except Exception:
        pass
