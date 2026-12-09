"""Model coefficients, loaded from data/model.json and overridable."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any

MODEL_FILE = os.path.join(os.path.dirname(__file__), "data", "model.json")


@dataclass
class ModelConfig:
    pricing: dict[str, Any] = field(default_factory=dict)
    transaction_costs: dict[str, Any] = field(default_factory=dict)
    volume: dict[str, Any] = field(default_factory=dict)

    def p(self, key: str, default: float = 0.0) -> float:
        return float(self.pricing.get(key, default))

    def c(self, key: str, default: float = 0.0) -> float:
        return float(self.transaction_costs.get(key, default))

    def v(self, key: str, default: float = 0.0) -> float:
        return float(self.volume.get(key, default))

    def vmap(self, key: str) -> dict[str, float]:
        return {k: float(val) for k, val in (self.volume.get(key) or {}).items()}

    def to_dict(self) -> dict[str, Any]:
        return {
            "pricing": self.pricing,
            "transaction_costs": self.transaction_costs,
            "volume": self.volume,
        }


def load_model(path: str | None = None) -> ModelConfig:
    with open(path or MODEL_FILE, encoding="utf-8") as fh:
        raw = json.load(fh)
    return ModelConfig(
        pricing=dict(raw.get("pricing", {})),
        transaction_costs=dict(raw.get("transaction_costs", {})),
        volume=dict(raw.get("volume", {})),
    )
