"""Estimated round-trip transaction cost for a secondary-market trade.

Anchored on published MSRB transaction-cost research: the average effective
spread on municipal trades has run near half a point, odd lots cost roughly
2.4 times what block trades cost, and because dealer mark-ups are relatively
fixed in dollar terms the cost rises as a share of price when prices fall.
"""

from __future__ import annotations

from .config import ModelConfig


def effective_spread_bp(
    cfg: ModelConfig,
    trade_size: float,
    price: float = 100.0,
) -> float:
    """Round-trip cost in basis points of price for a trade of *trade_size* par."""
    base = cfg.c("base_effective_spread_bp", 50.0)
    block = cfg.c("block_threshold_par", 100_000.0)
    odd_mult = cfg.c("odd_lot_multiple", 2.4)

    if trade_size <= 0:
        size_factor = odd_mult
    elif trade_size >= block * 10:
        size_factor = 1.0
    elif trade_size >= block:
        # Between a block and ten blocks the cost advantage phases in.
        span = (trade_size - block) / (block * 9)
        size_factor = odd_mult ** 0.0 * (1.0 - span) + 1.0 * span
        size_factor = max(1.0, 1.0 * (1.0 - span) + 1.0 * span)
    else:
        # Below the block threshold, cost scales toward the odd-lot multiple.
        span = trade_size / block
        size_factor = odd_mult - (odd_mult - 1.0) * span

    price_factor = 1.0
    if cfg.transaction_costs.get("price_sensitivity", True) and price > 0:
        price_factor = 100.0 / price

    return base * size_factor * price_factor


def bid_ask(price: float, cost_bp: float) -> tuple[float, float]:
    """Split a round-trip cost either side of a mid price."""
    half = price * (cost_bp / 2.0) / 10_000.0
    return round(price - half, 3), round(price + half, 3)
