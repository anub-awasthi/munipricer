"""The HTML, CSS and JavaScript for the local interface.

Kept in one module and served inline: no bundler, no CDN, no external assets, so
the interface works offline and there is nothing to build. The visual language
matches the HTML report, including its light and dark treatments.
"""

from __future__ import annotations

from .workspace import MAX_UPLOAD_BYTES, STATEMENT_EXTS, TRADE_EXTS, Workspace

CSS = """
:root {
  --bg:#ffffff; --fg:#15202b; --muted:#5b6b7c; --line:#dfe6ec; --card:#f7f9fb;
  --pos:#0b6b4f; --pos-bg:#e4f3ec; --neg:#9c2b2b; --neg-bg:#fbe9e9;
  --neu:#5b6b7c; --neu-bg:#eef2f5; --accent:#1f4e79; --accent-fg:#ffffff;
  --drop:#f0f6fb;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg:#11171d; --fg:#e8eef4; --muted:#9bacbd; --line:#26313c; --card:#19212a;
    --pos:#5fd1a8; --pos-bg:#14302a; --neg:#f1958f; --neg-bg:#32191a;
    --neu:#9bacbd; --neu-bg:#1d262f; --accent:#7eb6e6; --accent-fg:#0d1319;
    --drop:#172230;
  }
}
*{box-sizing:border-box}
body{margin:0;padding:2rem 1.5rem 5rem;background:var(--bg);color:var(--fg);
 font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:1100px;margin:0 auto}
h1{font-size:1.5rem;margin:0 0 .2rem;letter-spacing:-.01em}
h2{font-size:1.05rem;margin:2.2rem 0 .7rem;padding-bottom:.4rem;border-bottom:1px solid var(--line)}
.sub{color:var(--muted);margin:0 0 1.6rem;font-size:.9rem}
.sub code{background:var(--card);padding:.1rem .35rem;border-radius:4px;font-size:.85em}

#drop{border:2px dashed var(--line);border-radius:12px;background:var(--drop);
 padding:2.2rem 1.5rem;text-align:center;transition:border-color .15s,background .15s;cursor:pointer}
#drop.over{border-color:var(--accent);background:var(--pos-bg)}
#drop .big{font-size:1.05rem;font-weight:600;margin-bottom:.3rem}
#drop .hint{color:var(--muted);font-size:.85rem}
#drop input{display:none}

.msg{margin:.8rem 0;padding:.6rem .9rem;border-radius:8px;font-size:.87rem;display:none}
.msg.show{display:block}
.msg.ok{background:var(--pos-bg);color:var(--pos)}
.msg.err{background:var(--neg-bg);color:var(--neg)}

.panel{display:grid;grid-template-columns:1fr 1fr;gap:1rem}
@media (max-width:760px){.panel{grid-template-columns:1fr}}
.box{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:.9rem 1rem}
.box h3{margin:0 0 .6rem;font-size:.72rem;text-transform:uppercase;letter-spacing:.07em;color:var(--muted)}

ul.files{list-style:none;margin:0;padding:0}
ul.files li{display:flex;align-items:center;gap:.6rem;padding:.45rem 0;border-bottom:1px solid var(--line);font-size:.87rem}
ul.files li:last-child{border-bottom:0}
ul.files .nm{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
ul.files .meta{color:var(--muted);font-size:.78rem;white-space:nowrap}
ul.files input[type=radio],ul.files input[type=checkbox]{flex:0 0 auto;margin:0}
.empty{color:var(--muted);font-size:.85rem;font-style:italic;padding:.4rem 0}
.cusipbox{margin-bottom:1rem}
.cusipbox input[type=text]{width:100%;font:inherit;font-variant-numeric:tabular-nums;
  padding:.5rem .65rem;border:1px solid var(--line);border-radius:8px;
  background:var(--bg);color:var(--fg);letter-spacing:.03em}
.cusipbox input[type=text]:focus{outline:2px solid var(--accent);outline-offset:1px}
.cusipbox .hint{color:var(--muted);font-size:.82rem;margin:.5rem 0 .4rem}
.check{display:flex;gap:.4rem;align-items:center;font-size:.83rem;color:var(--muted)}

button{font:inherit;border-radius:8px;border:1px solid var(--line);background:var(--bg);
 color:var(--fg);padding:.45rem .9rem;cursor:pointer}
button:hover{border-color:var(--accent)}
button.primary{background:var(--accent);color:var(--accent-fg);border-color:var(--accent);font-weight:600}
button.primary:disabled{opacity:.45;cursor:not-allowed}
button.link{border:0;background:none;color:var(--muted);padding:.2rem .35rem;font-size:.8rem}
button.link:hover{color:var(--neg)}
.actions{display:flex;gap:.6rem;align-items:center;margin-top:1rem;flex-wrap:wrap}
.actions .note{color:var(--muted);font-size:.82rem}

table{width:100%;border-collapse:collapse;font-size:.85rem}
th{text-align:left;font-size:.7rem;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);
 font-weight:600;padding:.45rem .5rem;border-bottom:1px solid var(--line)}
td{padding:.5rem .5rem;border-bottom:1px solid var(--line);vertical-align:middle}
tbody tr:hover{background:var(--card)}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
.tag{display:inline-block;padding:.1rem .45rem;border-radius:5px;font-size:.78rem;white-space:nowrap}
.pos{color:var(--pos);background:var(--pos-bg)}
.neg{color:var(--neg);background:var(--neg-bg)}
.neu{color:var(--neu);background:var(--neu-bg)}
.spin{display:inline-block;width:11px;height:11px;border:2px solid var(--line);
 border-top-color:var(--accent);border-radius:50%;animation:spin .8s linear infinite;vertical-align:-1px}
@keyframes spin{to{transform:rotate(360deg)}}
a{color:var(--accent)}
footer{margin-top:3rem;padding-top:1rem;border-top:1px solid var(--line);font-size:.8rem;color:var(--muted)}
"""


def render_app(ws: Workspace) -> str:
    """The single page. All state is fetched from /api/state after load."""
    exts = ",".join(sorted(STATEMENT_EXTS | TRADE_EXTS))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Muni Bond Tool</title>
<style>{CSS}</style></head><body><div class="wrap">

<h1>Muni Bond Tool</h1>
<p class="sub">Upload an official statement, optionally pair it with a trade
extract, and run the analysis. Files stay in this workspace so the same
statement can be re-run whenever fresh trade data arrives.<br>
Workspace: <code>{_esc(ws.root)}</code></p>

<div id="drop" tabindex="0" role="button" aria-label="Upload files">
  <div class="big">Drop files here, or click to choose</div>
  <div class="hint">Official statements as <strong>.pdf</strong> &middot;
    trade extracts as <strong>.xlsx</strong>, <strong>.csv</strong> or
    <strong>.tsv</strong> &middot; up to {MAX_UPLOAD_BYTES // (1024 * 1024)} MB each</div>
  <input type="file" id="picker" multiple accept="{exts}">
</div>
<div class="msg" id="msg"></div>

<h2>Run an analysis</h2>
<div class="box cusipbox">
  <h3>CUSIPs (optional)</h3>
  <input type="text" id="cusips" placeholder="167593L42, 167593L59"
         autocapitalize="characters" spellcheck="false">
  <p class="hint" id="situation">
    With a statement below you get the full view: price and volume trajectories,
    a reasonable price and a buy signal. On their own, CUSIPs give the last
    traded price and a signal. Leave empty to tabulate every CUSIP in a statement.
  </p>
  <label class="check"><input type="checkbox" id="usenews" checked>
    Search the web for news each run</label>
</div>
<div class="panel">
  <div class="box">
    <h3>Official statement</h3>
    <ul class="files" id="statements"></ul>
  </div>
  <div class="box">
    <h3>Trade extract (optional)</h3>
    <ul class="files" id="trades"></ul>
  </div>
</div>
<div class="actions">
  <button class="primary" id="run" disabled>Run analysis</button>
  <button id="rerun">Re-run every statement against the newest trades</button>
  <span class="note" id="runnote"></span>
</div>

<h2>Runs</h2>
<table><thead><tr>
  <th>Statement</th><th>Trades</th><th>Started</th><th>Status</th>
  <th class="num">Par</th><th class="num">CUSIPs</th><th>Price</th><th>Volume</th>
  <th>Reports</th><th></th>
</tr></thead><tbody id="runs"></tbody></table>

<footer>
Price and volume figures are model estimates, not quotes, forecasts or
investment advice. Indicator directions are hypotheses from the framework
spreadsheet, not findings. Verify extracted values against the cited page
before relying on them.
</footer>
</div>
<script>{JS}</script></body></html>"""


JS = r"""
const $ = (id) => document.getElementById(id);
let state = {statements: [], trades: [], runs: []};
let polling = false;

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g,
    c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function money(v) {
  if (v == null) return '—';
  if (v >= 1e9) return '$' + (v / 1e9).toFixed(2) + 'B';
  if (v >= 1e6) return '$' + (v / 1e6).toFixed(1) + 'M';
  if (v >= 1e3) return '$' + (v / 1e3).toFixed(0) + 'K';
  return '$' + v;
}
function bytes(n) {
  if (n >= 1e6) return (n / 1e6).toFixed(1) + ' MB';
  if (n >= 1e3) return (n / 1e3).toFixed(0) + ' KB';
  return n + ' B';
}
function when(iso) { return iso ? iso.replace('T', ' ').slice(0, 16) : '—'; }

function message(text, kind) {
  const el = $('msg');
  el.textContent = text;
  el.className = 'msg show ' + (kind || 'ok');
  if (kind !== 'err') setTimeout(() => { el.className = 'msg'; }, 6000);
}

function scoreTag(score, verdict) {
  if (score == null) return '<span class="tag neu">—</span>';
  const cls = score > 0.25 ? 'pos' : score < -0.25 ? 'neg' : 'neu';
  const sign = score > 0 ? '+' : '';
  return `<span class="tag ${cls}" title="${esc(verdict || '')}">${sign}${score.toFixed(2)}</span>`;
}

function render() {
  const sel = selected();

  $('statements').innerHTML = state.statements.length ? `
    <li>
      <input type="radio" name="stmt" value="" id="s_none"
             ${!sel.statement ? 'checked' : ''}>
      <label class="nm" for="s_none"><em>None \u2014 CUSIPs only</em></label>
    </li>` + state.statements.map(f => `
    <li>
      <input type="radio" name="stmt" value="${f.id}" id="s_${f.id}"
             ${sel.statement === f.id ? 'checked' : ''}>
      <label class="nm" for="s_${f.id}" title="${esc(f.name)}">${esc(f.name)}</label>
      <span class="meta">${bytes(f.size)}${f.last_run ? ' · last run ' + when(f.last_run.started_at) : ''}</span>
      <button class="link" data-del-file="${f.id}" title="Remove">remove</button>
    </li>`).join('') : '<div class="empty">No statements yet — drop a PDF above.</div>';

  $('trades').innerHTML = state.trades.length ? `
    <li>
      <input type="radio" name="trd" value="" id="t_none" ${!sel.trades ? 'checked' : ''}>
      <label class="nm" for="t_none"><em>None — statement only</em></label>
    </li>` + state.trades.map(f => `
    <li>
      <input type="radio" name="trd" value="${f.id}" id="t_${f.id}"
             ${sel.trades === f.id ? 'checked' : ''}>
      <label class="nm" for="t_${f.id}" title="${esc(f.name)}">${esc(f.name)}</label>
      <span class="meta">${bytes(f.size)}</span>
      <button class="link" data-del-file="${f.id}" title="Remove">remove</button>
    </li>`).join('')
    : '<div class="empty">No trade extracts yet — optional, but they calibrate the volume model.</div>';

  $('runs').innerHTML = state.runs.length ? state.runs.map(r => {
    const s = r.summary || {};
    const status = r.status === 'done'
      ? '<span class="tag pos">done</span>'
      : r.status === 'failed'
      ? `<span class="tag neg" title="${esc(r.error || '')}">failed</span>`
      : `<span class="tag neu"><span class="spin"></span> ${esc(r.status)}</span>`;
    const reports = r.status === 'done'
      ? `<a href="/runs/${r.id}/report.html" target="_blank">report</a> ·
         <a href="/runs/${r.id}/analysis.json" target="_blank">json</a> ·
         <a href="/runs/${r.id}/predictions.csv">csv</a> ·
         <a href="/runs/${r.id}/indicators.csv">indicators</a>`
      : '—';
    return `<tr>
      <td title="${esc(r.statement_name || '')}">${esc(r.statement_name || '\u2014')}
        ${r.cusips && r.cusips.length
          ? `<div class="quote">${esc(r.cusips.join(', '))}</div>` : ''}</td>
      <td class="meta">${r.trades_name ? esc(r.trades_name) : '—'}</td>
      <td>${when(r.started_at)}</td>
      <td>${status}</td>
      <td class="num">${money(s.total_par)}</td>
      <td class="num">${s.n_cusips == null ? '—' : s.n_cusips}</td>
      <td>${scoreTag(s.price_score, s.price_verdict)}</td>
      <td>${scoreTag(s.volume_score, s.volume_verdict)}</td>
      <td>${reports}</td>
      <td><button class="link" data-del-run="${r.id}">remove</button></td>
    </tr>`;
  }).join('') : '<tr><td colspan="10" class="empty">No runs yet.</td></tr>';

  describeSituation();
  if (state.runs.some(r => r.status === 'queued' || r.status === 'running')) startPolling();
}

function selected() {
  const s = document.querySelector('input[name=stmt]:checked');
  const t = document.querySelector('input[name=trd]:checked');
  return {
    statement: s && s.value ? s.value : null,
    trades: t && t.value ? t.value : null,
    cusips: $('cusips').value.trim(),
    useNews: $('usenews').checked,
  };
}

// Tell the user which of the three situations their current choice produces.
function describeSituation() {
  const sel = selected();
  const has = {stmt: !!sel.statement, cusip: !!sel.cusips};
  let text;
  if (has.stmt && has.cusip) {
    text = 'Statement and CUSIPs: full view \u2014 price and volume trajectories ' +
           'to redemption, a reasonable price, the last traded price and a signal.';
  } else if (has.cusip) {
    text = 'CUSIPs only: the last traded price and a signal. Add a statement ' +
           'for trajectories and a model valuation.';
  } else if (has.stmt) {
    text = 'Statement only: a table of every CUSIP in the issue with yield, ' +
           'coupon, probability of profit and expected volume.';
  } else {
    text = 'Choose a statement, enter a CUSIP, or both.';
  }
  $('situation').textContent = text;
  $('run').disabled = !(has.stmt || has.cusip);
}

async function refresh() {
  const res = await fetch('/api/state');
  state = await res.json();
  render();
}

function startPolling() {
  if (polling) return;
  polling = true;
  const tick = async () => {
    await refresh();
    const busy = state.runs.some(r => r.status === 'queued' || r.status === 'running');
    if (busy) setTimeout(tick, 1500); else polling = false;
  };
  setTimeout(tick, 1500);
}

async function upload(files) {
  for (const file of files) {
    message(`Uploading ${file.name}…`);
    try {
      const res = await fetch('/api/upload/' + encodeURIComponent(file.name),
        {method: 'PUT', body: file});
      const body = await res.json();
      if (!res.ok) { message(`${file.name}: ${body.error}`, 'err'); continue; }
      message(`Uploaded ${body.file.name}`);
    } catch (err) {
      message(`${file.name}: ${err}`, 'err');
    }
  }
  await refresh();
}

// Drag and drop
const drop = $('drop');
['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, e => {
  e.preventDefault(); drop.classList.add('over');
}));
['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => {
  e.preventDefault(); drop.classList.remove('over');
}));
drop.addEventListener('drop', e => upload(e.dataTransfer.files));
drop.addEventListener('click', () => $('picker').click());
drop.addEventListener('keydown', e => {
  if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $('picker').click(); }
});
$('picker').addEventListener('change', e => { upload(e.target.files); e.target.value = ''; });

// Selection and deletion
document.addEventListener('change', e => {
  if (e.target.name === 'stmt' || e.target.name === 'trd') render();
  if (e.target.id === 'usenews') describeSituation();
});
$('cusips').addEventListener('input', describeSituation);
document.addEventListener('click', async e => {
  const file = e.target.dataset.delFile;
  const run = e.target.dataset.delRun;
  if (file) {
    await fetch('/api/delete-file', {method: 'POST', body: JSON.stringify({id: file})});
    await refresh();
  } else if (run) {
    await fetch('/api/delete-run', {method: 'POST', body: JSON.stringify({id: run})});
    await refresh();
  }
});

$('run').addEventListener('click', async () => {
  const sel = selected();
  $('run').disabled = true;
  $('runnote').textContent = 'Started — a long statement takes under a minute.';
  const res = await fetch('/api/run', {method: 'POST', body: JSON.stringify(
    {statement_id: sel.statement, trades_id: sel.trades,
     cusips: sel.cusips, use_news: sel.useNews})});
  const body = await res.json();
  if (!res.ok) message(body.error, 'err');
  await refresh();
  startPolling();
});

$('rerun').addEventListener('click', async () => {
  const n = state.statements.length;
  if (!n) { message('Upload a statement first.', 'err'); return; }
  if (!confirm(`Re-run all ${n} statement(s) against the newest trade extract?`)) return;
  const res = await fetch('/api/rerun-all', {method: 'POST', body: '{}'});
  const body = await res.json();
  message(`Started ${body.started.length} run(s)` +
          (body.trades ? ` against ${body.trades}` : ' with no trade data'));
  await refresh();
  startPolling();
});

refresh();
"""


def _esc(text: str) -> str:
    import html

    return html.escape(text)
