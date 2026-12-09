"""Load and validate the indicator framework."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any

DEFAULT_FRAMEWORK = os.path.join(os.path.dirname(__file__), "data", "framework.json")


@dataclass
class Indicator:
    n: int
    id: str
    category: str
    name: str
    feature: str
    hypothesis: str
    framework_link: str
    applies: str
    sector: str | None
    os_hint: str | None
    price_rationale: str
    volume_rationale: str
    price: dict[str, Any]
    volume: dict[str, Any]

    @property
    def is_per_cusip(self) -> bool:
        """True when the effect is applied per CUSIP rather than issue-wide.

        Tax status, insurance, coupon, call features and CUSIP size differ from
        maturity to maturity, so their basis-point effect belongs in the
        per-CUSIP structure adjustment, not in the issue-level credit spread.
        Scoring still reports a direction for them.
        """
        return self.applies == "per_cusip"


@dataclass
class Framework:
    name: str
    version: str
    description: str
    source: str
    indicators: list[Indicator]

    def ids(self) -> list[str]:
        return [i.id for i in self.indicators]

    def by_id(self, indicator_id: str) -> Indicator | None:
        for i in self.indicators:
            if i.id == indicator_id:
                return i
        return None

    def categories(self) -> list[str]:
        seen: list[str] = []
        for i in self.indicators:
            if i.category not in seen:
                seen.append(i.category)
        return seen


def load_framework(path: str | None = None) -> Framework:
    """Load a framework from JSON (or YAML when PyYAML is available)."""
    path = path or DEFAULT_FRAMEWORK
    with open(path, encoding="utf-8") as fh:
        if path.endswith((".yaml", ".yml")):
            try:
                import yaml  # type: ignore
            except ImportError as exc:  # pragma: no cover - optional dependency
                raise SystemExit(
                    "Reading a YAML framework needs PyYAML: pip install pyyaml"
                ) from exc
            raw = yaml.safe_load(fh)
        else:
            raw = json.load(fh)

    indicators = [
        Indicator(
            n=item["n"],
            id=item["id"],
            category=item["category"],
            name=item["name"],
            feature=item.get("feature", ""),
            hypothesis=item.get("hypothesis", ""),
            framework_link=item.get("framework_link", ""),
            applies=item.get("applies", "issue"),
            sector=item.get("sector"),
            os_hint=item.get("os_hint"),
            price_rationale=item.get("price_rationale", ""),
            volume_rationale=item.get("volume_rationale", ""),
            price=item.get("price") or {"type": "none"},
            volume=item.get("volume") or {"type": "none"},
        )
        for item in raw["indicators"]
    ]
    validate(indicators)
    return Framework(
        name=raw.get("name", "framework"),
        version=raw.get("version", "0"),
        description=raw.get("description", ""),
        source=raw.get("source", ""),
        indicators=indicators,
    )


VALID_TYPES = {"bands", "bool", "map", "fixed", "none"}


def validate(indicators: list[Indicator]) -> None:
    seen: set[str] = set()
    for ind in indicators:
        if ind.id in seen:
            raise ValueError(f"duplicate indicator id: {ind.id}")
        seen.add(ind.id)
        for which, block in (("price", ind.price), ("volume", ind.volume)):
            kind = block.get("type")
            if kind not in VALID_TYPES:
                raise ValueError(f"{ind.id}.{which}: unknown scoring type {kind!r}")
            if kind == "bands":
                if "metric" not in block or "bands" not in block:
                    raise ValueError(f"{ind.id}.{which}: bands scoring needs metric and bands")
                for band in block["bands"]:
                    if len(band) != 3:
                        raise ValueError(
                            f"{ind.id}.{which}: each band must be [low, high, score]"
                        )
            if kind in ("bool", "map") and "metric" not in block:
                raise ValueError(f"{ind.id}.{which}: {kind} scoring needs a metric")
