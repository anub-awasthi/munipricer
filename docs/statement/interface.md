# The local interface

```bash
munibond serve
```

Opens `http://127.0.0.1:8787/` — a local page for uploading filings and running
analyses, meant for the recurring case where the same statements are re-examined
as new trade data arrives.

It binds to the loopback interface only, so nothing is exposed off the machine.
It runs on the standard library's HTTP server with no JavaScript dependencies
and no external assets, so there is nothing to install and it works offline.

| Flag | Default |
|---|---|
| `--port` | 8787 |
| `--host` | 127.0.0.1 |
| `--workspace` | `$MUNIBOND_HOME`, else `~/.munibond` |
| `--no-browser` | opens a browser unless set |

## What it does

**Upload.** Drop official statements (`.pdf`) and trade extracts (`.xlsx`,
`.csv`, `.tsv`) onto the page, or click to choose them. Files are stored in the
workspace, so they are uploaded once and reused.

**Run.** Pick a statement, optionally pair it with a trade extract, and run.
Analyses run in the background and the page polls until they finish; a
400-page statement takes well under a minute.

**Re-run everything.** One button re-runs every stored statement against the
most recently uploaded trade extract. This is the recurring workflow: upload the
new month of trade data, press the button, and every statement is re-scored
against it.

**Review.** Each run keeps its HTML report, Markdown, text, JSON and both CSVs,
listed with the headline par, CUSIP count and the two composite scores.

## The workspace

Everything lives in one directory, so it can be moved, backed up or shared:

```
~/.munibond/
    statements/   uploaded official statements
    trades/       uploaded trade extracts
    runs/<id>/    report.html, report.md, report.txt, analysis.json,
                  indicators.csv, predictions.csv
    cache/        cached PDF text and parsed trades
    index.json    the registry of files and runs
```

The cache is what makes re-running cheap: a statement's text is extracted once
and a trade extract is parsed once, however many times they are analysed.

## Handling of uploads

Uploaded files are data, never executed. Specifically:

- Filenames are reduced to a bare name with directory components stripped and
  unsafe characters replaced, so an upload cannot be written outside the
  workspace.
- Only `.pdf` statements and `.xlsx` / `.xlsm` / `.csv` / `.tsv` / `.txt` trade
  extracts are accepted; anything else is refused with a message.
- Uploads are capped at 512 MB.
- Report downloads are confined to their own run's directory.
- A second upload under an existing name is kept alongside the first rather
  than overwriting it, unless the contents are identical.

It is a single-user local tool with no authentication, so do not bind it to a
public interface with `--host`.
