"""Price profiles: what one model call cost, in USD.

Three kinds of model, three answers:

* Local (stub, Ollama, OpenInfer on your own GPU): zero marginal cost, priced at 0.
* Known hosted models: a profile below, USD per million tokens.
* Anything else: *unpriced*. The call is still counted in tokens, but its cost is reported as
  unknown rather than as zero, because a budget that silently treats an unknown model as free
  is not a budget. Add a profile with MODEL_PRICING_JSON.

The Anthropic figures are the published first-party API rates (checked 2026-11-03). Prices
change; they are data, so they live in one table and can be overridden without a release.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

LOCAL_PROVIDERS = frozenset({"stub", "ollama", "openinfer"})


@dataclass(frozen=True, slots=True)
class Price:
    """USD per million tokens. Optional long-context tier for prompts above `long_threshold`."""

    input_per_mtok: float
    output_per_mtok: float
    long_threshold: int = 0
    long_input_per_mtok: float = 0.0
    long_output_per_mtok: float = 0.0

    def cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        long = self.long_threshold and prompt_tokens > self.long_threshold
        inp = self.long_input_per_mtok if long else self.input_per_mtok
        out = self.long_output_per_mtok if long else self.output_per_mtok
        return round((prompt_tokens * inp + completion_tokens * out) / 1_000_000, 8)


FREE = Price(0.0, 0.0)

# provider:model -> price. Keys are exact model ids; no date suffixes.
DEFAULT_PRICES: dict[str, Price] = {
    "anthropic:claude-opus-5-5": Price(4.00, 20.00),
    "anthropic:claude-sonnet-5-5": Price(2.00, 10.00),
    # Haiku 5.5 is $0.10 / $0.50 up to 100K prompt tokens, $0.50 / $2.50 beyond.
    "anthropic:claude-haiku-5-5": Price(0.10, 0.50, 100_000, 0.50, 2.50),
    "anthropic:claude-fable-5-2": Price(8.00, 40.00),
}


class PriceTable:
    def __init__(self, overrides_json: str = "") -> None:
        self._prices = dict(DEFAULT_PRICES)
        if overrides_json.strip():
            raw = json.loads(overrides_json)
            if not isinstance(raw, dict):
                raise ValueError("MODEL_PRICING_JSON must be an object of provider:model -> price")
            for key, value in raw.items():
                if isinstance(value, list | tuple):
                    value = {"input": value[0], "output": value[1]}
                self._prices[key] = Price(float(value["input"]), float(value["output"]))

    def lookup(self, provider: str, model: str) -> Price | None:
        if provider == "anthropic-foundry":
            # Claude on Microsoft Foundry is billed at the first-party API rates. The model id
            # there is a deployment name; it is priced when it is named after the model.
            return self._prices.get(f"{provider}:{model}") or self._prices.get(f"anthropic:{model}")
        if provider in LOCAL_PROVIDERS:
            return self._prices.get(f"{provider}:{model}", FREE)
        return self._prices.get(f"{provider}:{model}")
