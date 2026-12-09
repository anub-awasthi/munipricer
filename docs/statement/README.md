# Documentation

New to the project? Start with [`../CONTEXT.md`](../CONTEXT.md).

- [situations.md](situations.md) — what the tool produces from a statement,
  from CUSIPs, or from both; where prices come from and how the news search
  works.
- [price-feeds.md](price-feeds.md) — where last traded prices come from,
  why there is no public API, and how to point the tool at one you have.
- [framework.md](framework.md) — the 31 indicators, their rationales and
  their scoring rules, generated from `data/framework.json`.
- [methodology.md](methodology.md) — how extraction, scoring, the price
  model, the calibration and the volume model work, and what each assumes.
- [trade-data.md](trade-data.md) — reading an executed-trade extract,
  comparing predictions against it, and what a sample can and cannot calibrate.
- [interface.md](interface.md) — the local upload interface for recurring
  analysis, and how it stores and handles files.
