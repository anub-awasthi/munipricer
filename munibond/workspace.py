"""A persistent workspace for recurring analysis.

Holds the uploaded official statements and trade extracts, the runs produced
from them, and the parsing caches that make a repeat run fast. Everything lives
in one directory so a workspace can be moved, backed up or shared as a unit.

    <root>/
        statements/   uploaded official statement PDFs
        trades/       uploaded trade extracts
        runs/<id>/    the reports produced by one analysis
        cache/        cached PDF text and parsed trades
        index.json    the registry of files and runs
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import threading
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

STATEMENT_EXTS = {".pdf"}
TRADE_EXTS = {".xlsx", ".xlsm", ".csv", ".tsv", ".txt"}
MAX_UPLOAD_BYTES = 512 * 1024 * 1024

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_filename(name: str) -> str:
    """Reduce an uploaded name to a plain filename.

    Any directory component is discarded and the remainder is restricted to
    characters that cannot escape the workspace or confuse a shell.
    """
    base = os.path.basename(name.replace("\\", "/")).strip()
    base = _SAFE.sub("_", base).lstrip(".")
    if not base:
        base = "upload"
    return base[:150]


def default_root() -> str:
    return os.environ.get("MUNIBOND_HOME") or os.path.join(
        os.path.expanduser("~"), ".munibond"
    )


@dataclass
class StoredFile:
    id: str
    kind: str  # "statement" | "trades"
    name: str
    size: int
    uploaded_at: str
    path: str
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Run:
    id: str
    statement_id: str | None
    statement_name: str | None
    trades_id: str | None
    trades_name: str | None
    started_at: str
    cusips: list[str] = field(default_factory=list)
    use_news: bool = True
    status: str = "queued"  # queued | running | done | failed
    finished_at: str | None = None
    error: str | None = None
    summary: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class Workspace:
    def __init__(self, root: str | None = None) -> None:
        self.root = os.path.abspath(root or default_root())
        for sub in ("statements", "trades", "runs", "cache"):
            os.makedirs(os.path.join(self.root, sub), exist_ok=True)
        self.index_path = os.path.join(self.root, "index.json")
        # Runs execute on their own threads and all of them write the index, so
        # every read-modify-write below is serialised.
        self._lock = threading.RLock()
        self._index = self._load_index()

    # -- index ----------------------------------------------------------
    def _load_index(self) -> dict[str, Any]:
        if os.path.exists(self.index_path):
            try:
                with open(self.index_path, encoding="utf-8") as fh:
                    data = json.load(fh)
                data.setdefault("files", [])
                data.setdefault("runs", [])
                return data
            except (OSError, json.JSONDecodeError):
                pass
        return {"files": [], "runs": []}

    def save(self) -> None:
        """Write the index atomically.

        The temporary name carries a unique suffix so two threads saving at the
        same time cannot each try to rename the same file.
        """
        with self._lock:
            tmp = f"{self.index_path}.{uuid.uuid4().hex[:8]}.tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self._index, fh, indent=2)
            os.replace(tmp, self.index_path)

    # -- files ----------------------------------------------------------
    @property
    def cache_dir(self) -> str:
        return os.path.join(self.root, "cache")

    def files(self, kind: str | None = None) -> list[StoredFile]:
        out = [StoredFile(**f) for f in self._index["files"]]
        if kind:
            out = [f for f in out if f.kind == kind]
        return sorted(out, key=lambda f: f.uploaded_at, reverse=True)

    def file(self, file_id: str) -> StoredFile | None:
        for f in self._index["files"]:
            if f["id"] == file_id:
                return StoredFile(**f)
        return None

    def kind_for(self, filename: str) -> str | None:
        ext = os.path.splitext(filename)[1].lower()
        if ext in STATEMENT_EXTS:
            return "statement"
        if ext in TRADE_EXTS:
            return "trades"
        return None

    def add_file(self, filename: str, data: bytes) -> StoredFile:
        with self._lock:
            name = safe_filename(filename)
            kind = self.kind_for(name)
            if kind is None:
                raise ValueError(
                    f"unsupported file type {os.path.splitext(name)[1]!r}; "
                    "upload a .pdf official statement or an .xlsx/.csv trade extract"
                )
            if len(data) > MAX_UPLOAD_BYTES:
                raise ValueError(
                    f"file is {len(data) / 1e6:.0f} MB, over the "
                    f"{MAX_UPLOAD_BYTES / 1e6:.0f} MB limit"
                )
            if not data:
                raise ValueError("file is empty")

            folder = os.path.join(self.root, "statements" if kind == "statement" else "trades")
            target = os.path.join(folder, name)
            # Keep both when a different file arrives under a name already in use.
            if os.path.exists(target) and _read(target) != data:
                stem, ext = os.path.splitext(name)
                name = f"{stem}-{dt.datetime.now():%Y%m%d%H%M%S}{ext}"
                target = os.path.join(folder, name)
            with open(target, "wb") as fh:
                fh.write(data)

            existing = next(
                (f for f in self._index["files"] if f["path"] == target), None
            )
            if existing:
                existing.update(size=len(data), uploaded_at=_now())
                self.save()
                return StoredFile(**existing)

            stored = StoredFile(
                id=uuid.uuid4().hex[:12],
                kind=kind,
                name=name,
                size=len(data),
                uploaded_at=_now(),
                path=target,
            )
            self._index["files"].append(stored.to_dict())
            self.save()
            return stored

    def delete_file(self, file_id: str) -> bool:
        with self._lock:
            for i, f in enumerate(self._index["files"]):
                if f["id"] == file_id:
                    try:
                        os.remove(f["path"])
                    except OSError:
                        pass
                    self._index["files"].pop(i)
                    self.save()
                    return True
            return False

    # -- runs -----------------------------------------------------------
    def runs(self, limit: int | None = None) -> list[Run]:
        out = [Run(**r) for r in self._index["runs"]]
        out.sort(key=lambda r: r.started_at, reverse=True)
        return out[:limit] if limit else out

    def run(self, run_id: str) -> Run | None:
        for r in self._index["runs"]:
            if r["id"] == run_id:
                return Run(**r)
        return None

    def run_dir(self, run_id: str) -> str:
        path = os.path.join(self.root, "runs", run_id)
        os.makedirs(path, exist_ok=True)
        return path

    def add_run(
        self,
        statement: StoredFile | None,
        trades: StoredFile | None,
        cusips: list[str] | None = None,
        use_news: bool = True,
    ) -> Run:
        with self._lock:
            run = Run(
                id=uuid.uuid4().hex[:12],
                statement_id=statement.id if statement else None,
                statement_name=statement.name if statement else None,
                trades_id=trades.id if trades else None,
                trades_name=trades.name if trades else None,
                started_at=_now(),
                cusips=list(cusips or []),
                use_news=use_news,
            )
            self._index["runs"].append(run.to_dict())
            self.save()
            return run

    def update_run(self, run_id: str, **fields: Any) -> Run | None:
        with self._lock:
            for r in self._index["runs"]:
                if r["id"] == run_id:
                    r.update(fields)
                    self.save()
                    return Run(**r)
            return None

    def delete_run(self, run_id: str) -> bool:
        with self._lock:
            for i, r in enumerate(self._index["runs"]):
                if r["id"] == run_id:
                    shutil.rmtree(os.path.join(self.root, "runs", run_id), ignore_errors=True)
                    self._index["runs"].pop(i)
                    self.save()
                    return True
            return False

    def last_run_for(self, statement_id: str) -> Run | None:
        for run in self.runs():
            if run.statement_id == statement_id:
                return run
        return None


def _now() -> str:
    return dt.datetime.now().replace(microsecond=0).isoformat()


def _read(path: str) -> bytes:
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return b""
