"""Run budgets: one definition of "over the cap", shared by the graph and the engine."""

from __future__ import annotations


class BudgetExceeded(Exception):
    """Cumulative usage passed the run's token or cost cap."""


def breach(total_tokens: int, max_total_tokens: int, cost_usd: float, max_cost_usd: float) -> str:
    """Which cap was passed, as a message; empty when none was. A cap of 0 means no cap."""
    if max_total_tokens > 0 and total_tokens > max_total_tokens:
        return f"token budget exceeded: {total_tokens} > {max_total_tokens}"
    if max_cost_usd > 0 and cost_usd > max_cost_usd:
        return f"cost budget exceeded: ${cost_usd:.6f} > ${max_cost_usd:.6f}"
    return ""
