"""Model gateway: logical roles, provider adapters, price profiles, pinning and fallback.

Agents never name a model. They ask for a *role* ("lead", "specialist") and the gateway
resolves it from configuration:

    MODEL_LEAD=anthropic:claude-opus-5-5,groq:openai/gpt-oss-120b
    MODEL_SPECIALIST=anthropic:claude-haiku-5-5

* Switching models is a configuration change, not a code change. A new model release is a new
  string in an environment variable, evaluated with the task suite before it is promoted.
* Pinning: the configured id is exact (no "latest" aliases), and every call records the model
  id the provider says actually served it, so a trace shows what ran, not what was asked for.
* Safe fallback: a chain is tried left to right. A failure (after the adapter's own retries)
  or a refusal moves to the next entry; every attempt is recorded, including the failed ones.
  Cancellation is never caught, so cancel still stops a run mid-call.
* Cost: each call is priced from the PriceTable. Unknown models are reported as unpriced.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage

from ..config import Settings
from ..llm import PROVIDER_BASE_URLS, StubChatModel, build_chat_model, usage_from_message
from .anthropic_adapter import AnthropicChatModel
from .pricing import Price, PriceTable

log = logging.getLogger(__name__)

KNOWN_PROVIDERS = frozenset(
    {"stub", "openinfer", "ollama", "anthropic", "anthropic-foundry", *PROVIDER_BASE_URLS}
)
# lead: plans (the large model). specialist: does the delegated work. router: the small
# filter model that picks a prepared workflow. reporter: writes the final report. The last
# two default to the specialist's chain: they are small-model jobs.
ROLES = ("lead", "specialist", "router", "reporter")
INHERITS = {"router": "specialist", "reporter": "specialist"}


@dataclass(frozen=True, slots=True)
class ModelRef:
    provider: str
    model: str

    @classmethod
    def parse(cls, text: str) -> ModelRef:
        """'provider:model'. Split on the first colon only: Ollama ids contain one (llama3.2:3b)."""
        provider, sep, model = text.strip().partition(":")
        provider = provider.strip().lower()
        if not sep or not model.strip():
            raise ValueError(f"model reference {text!r} must look like provider:model")
        if provider not in KNOWN_PROVIDERS:
            raise ValueError(f"unknown provider {provider!r} in {text!r}; known: {sorted(KNOWN_PROVIDERS)}")
        return cls(provider, model.strip())

    def __str__(self) -> str:
        return f"{self.provider}:{self.model}"


@dataclass(slots=True)
class ModelTarget:
    ref: ModelRef
    chat: BaseChatModel
    price: Price | None


@dataclass(slots=True)
class ModelHandle:
    """One role: an ordered chain of targets. `invoke` returns the reply and a spend record per attempt."""

    role: str
    chain: list[ModelTarget] = field(default_factory=list)

    @property
    def primary(self) -> ModelRef:
        return self.chain[0].ref

    def describe(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "chain": [str(t.ref) for t in self.chain],
            "priced": [t.price is not None for t in self.chain],
        }

    async def invoke(self, messages: list[BaseMessage], *, node: str = "") -> tuple[AIMessage, list[dict]]:
        spend: list[dict[str, Any]] = []
        last_error: Exception | None = None
        for index, target in enumerate(self.chain):
            started = time.perf_counter()
            try:
                reply = await target.chat.ainvoke(messages)
            except Exception as exc:  # noqa: BLE001 - recorded, then the next target is tried
                last_error = exc
                spend.append(
                    _record(
                        self.role, node, target, index, None, started, error=f"{type(exc).__name__}: {exc}"
                    )
                )
                log.warning("role %s: %s failed (%s); trying the next model", self.role, target.ref, exc)
                continue
            spend.append(_record(self.role, node, target, index, reply, started))
            return reply, spend
        assert last_error is not None
        raise ModelChainExhausted(self.role, spend, last_error)


class ModelChainExhausted(Exception):
    def __init__(self, role: str, spend: list[dict], last_error: Exception) -> None:
        super().__init__(f"every model for role {role!r} failed; last error: {last_error}")
        self.spend = spend


def _record(
    role: str,
    node: str,
    target: ModelTarget,
    index: int,
    reply: AIMessage | None,
    started: float,
    error: str = "",
) -> dict[str, Any]:
    usage = (
        usage_from_message(reply)
        if reply is not None
        else {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    )
    served = (getattr(reply, "response_metadata", None) or {}).get("model_name") if reply else None
    cost = target.price.cost(usage["prompt_tokens"], usage["completion_tokens"]) if target.price else None
    return {
        "role": role,
        "node": node,
        "model": str(target.ref),
        "served_by": served or target.ref.model,
        "attempt": index,
        "ok": reply is not None,
        "error": error,
        **usage,
        "cost_usd": cost,
        "priced": target.price is not None,
        "latency_ms": round((time.perf_counter() - started) * 1000, 1),
    }


class ModelGateway:
    def __init__(self, settings: Settings, default_model: BaseChatModel, default_provider: str) -> None:
        self.settings = settings
        self.prices = PriceTable(settings.model_pricing_json)
        self._default_model = default_model
        if default_provider == "stub" or default_provider not in KNOWN_PROVIDERS:
            self._default_ref = ModelRef("stub", "agentmesh-stub")
        else:
            self._default_ref = ModelRef(default_provider, settings.llm_model)
        self._handles: dict[str, ModelHandle] = {}

    def role(self, name: str) -> ModelHandle:
        if name not in ROLES:
            raise KeyError(f"unknown model role {name!r}; known: {ROLES}")
        if name not in self._handles:
            self._handles[name] = self._build(name)
        return self._handles[name]

    def describe(self) -> list[dict[str, Any]]:
        return [self.role(r).describe() for r in ROLES]

    def _build(self, role: str) -> ModelHandle:
        spec = getattr(self.settings, f"model_{role}", "") or ""
        if not spec.strip() and role in INHERITS:
            spec = getattr(self.settings, f"model_{INHERITS[role]}", "") or ""
        if self.settings.demo_mode or not spec.strip():
            # DEMO_MODE forces the stub for every role: no outbound calls, ever.
            ref = ModelRef("stub", "agentmesh-stub") if self.settings.demo_mode else self._default_ref
            chat = StubChatModel() if self.settings.demo_mode else self._default_model
            return ModelHandle(role, [ModelTarget(ref, chat, self.prices.lookup(ref.provider, ref.model))])
        refs = [ModelRef.parse(part) for part in spec.split(",") if part.strip()]
        return ModelHandle(
            role, [ModelTarget(r, self.build_chat(r), self.prices.lookup(r.provider, r.model)) for r in refs]
        )

    def build_chat(self, ref: ModelRef) -> BaseChatModel:
        s = self.settings
        if ref.provider == "stub":
            return StubChatModel(model_name=ref.model)
        if ref.provider == "anthropic-foundry":
            if not s.anthropic_foundry_resource:
                raise ValueError("provider anthropic-foundry requires ANTHROPIC_FOUNDRY_RESOURCE")
            return AnthropicChatModel(
                model=ref.model,
                api_key=s.anthropic_foundry_api_key,
                foundry_resource=s.anthropic_foundry_resource,
                max_tokens=s.anthropic_max_tokens,
                effort=s.anthropic_effort or None,
                server_fallbacks=False,  # not available on Foundry
                max_retries=min(s.llm_max_retries, 4),
            )
        if ref.provider == "anthropic":
            return AnthropicChatModel(
                model=ref.model,
                api_key=s.anthropic_api_key,  # None: the SDK reads ANTHROPIC_API_KEY itself
                max_tokens=s.anthropic_max_tokens,
                effort=s.anthropic_effort or None,
                server_fallbacks=s.anthropic_server_fallbacks,
                max_retries=min(s.llm_max_retries, 4),
            )
        return build_chat_model(s.model_copy(update={"llm_model": ref.model}), ref.provider)
