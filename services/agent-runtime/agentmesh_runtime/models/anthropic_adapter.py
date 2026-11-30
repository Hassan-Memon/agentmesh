"""Native Anthropic Messages API adapter.

Every other provider in this runtime speaks the OpenAI chat-completions protocol through one
class. This adapter is the second, independent path: it calls `POST /v1/messages` through
the official `anthropic` SDK, so the runtime is not tied to one wire protocol. It is a
LangChain `BaseChatModel`, so a graph node cannot tell which adapter it is talking to.

What it maps, and how:

* System messages become the top-level `system` field; human/assistant turns become
  `messages`, with consecutive turns of the same role merged.
* Thinking blocks in the reply are not returned as text; only `text` blocks are.
* `stop_reason == "refusal"` raises `ModelRefusal`, so the gateway's fallback chain can try the
  next model instead of passing an empty answer on as if it were one.
* On models that support it, the server-side refusal fallback (beta) is turned on, so a
  declined request is retried on the fallback model inside the same call.
* Usage: input (including cache reads and writes) and output tokens, plus the model id the
  API reports, which is what the trace records as the model that actually served the call.

Scope: text in, text out. It does not implement `bind_tools`; the tool-calling `engineer`
agent stays on OpenAI-compatible providers until that is added (docs/adr/0010).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr, SecretStr

# Models that accept `fallbacks: "default"` with the server-side fallback beta.
SERVER_FALLBACK_MODELS = frozenset(
    {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1"}
)
SERVER_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ModelRefusal(Exception):
    """The model declined the request (stop_reason == "refusal")."""


class AnthropicChatModel(BaseChatModel):
    model: str
    api_key: SecretStr | None = None
    max_tokens: int = 16000
    # low | medium | high | xhigh | max; None leaves the model's default.
    effort: str | None = None
    server_fallbacks: bool = True
    # Set to call Claude through Microsoft Foundry (an Azure resource) instead of the
    # first-party API. Same Messages API; `model` is then the deployment name.
    foundry_resource: str | None = None
    max_retries: int = 2
    timeout: float = 300.0

    _client: Any = PrivateAttr(default=None)
    _async_client: Any = PrivateAttr(default=None)

    @property
    def _llm_type(self) -> str:
        return "anthropic-messages"

    @property
    def _identifying_params(self) -> dict[str, Any]:
        return {"model": self.model, "effort": self.effort}

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> Any:
        raise NotImplementedError(
            "AnthropicChatModel is text-only in this runtime; tool-calling agents use an "
            "OpenAI-compatible provider (see docs/adr/0010)"
        )

    # ---------------------------------------------------------------- request / response

    def request_kwargs(self, messages: list[BaseMessage]) -> tuple[bool, dict[str, Any]]:
        """(use_beta_endpoint, kwargs for messages.create). Pure: unit-tested without a network."""
        system_parts: list[str] = []
        turns: list[dict[str, Any]] = []
        for message in messages:
            text = message.content if isinstance(message.content, str) else str(message.content)
            if isinstance(message, SystemMessage):
                system_parts.append(text)
                continue
            if isinstance(message, ToolMessage):
                raise ValueError("AnthropicChatModel does not accept tool messages")
            role = "assistant" if isinstance(message, AIMessage) else "user"
            if turns and turns[-1]["role"] == role:
                turns[-1]["content"] += "\n\n" + text
            else:
                turns.append({"role": role, "content": text})
        if not turns or turns[0]["role"] != "user":
            turns.insert(0, {"role": "user", "content": "(no user message)"})

        kwargs: dict[str, Any] = {"model": self.model, "max_tokens": self.max_tokens, "messages": turns}
        if system_parts:
            kwargs["system"] = "\n\n".join(system_parts)
        if self.effort:
            kwargs["output_config"] = {"effort": self.effort}
        beta = self.server_fallbacks and not self.foundry_resource and self.model in SERVER_FALLBACK_MODELS
        if beta:
            kwargs["betas"] = [SERVER_FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        return beta, kwargs

    def to_result(self, response: Any) -> ChatResult:
        if getattr(response, "stop_reason", None) == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None) if details else None
            raise ModelRefusal(f"{self.model} declined the request (category: {category})")
        text = "".join(
            getattr(block, "text", "") for block in response.content if getattr(block, "type", "") == "text"
        )
        usage = response.usage
        prompt = int(usage.input_tokens or 0)
        prompt += int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
        prompt += int(getattr(usage, "cache_read_input_tokens", 0) or 0)
        completion = int(usage.output_tokens or 0)
        message = AIMessage(
            content=text,
            usage_metadata={
                "input_tokens": prompt,
                "output_tokens": completion,
                "total_tokens": prompt + completion,
            },
            response_metadata={
                "model_name": getattr(response, "model", self.model),
                "stop_reason": getattr(response, "stop_reason", None),
                "request_id": getattr(response, "_request_id", None),
            },
        )
        return ChatResult(generations=[ChatGeneration(message=message)])

    # ---------------------------------------------------------------- clients

    def _key(self) -> str | None:
        return self.api_key.get_secret_value() if self.api_key else None

    def _sync(self) -> Any:
        if self._client is None:
            import anthropic

            options = {"api_key": self._key(), "max_retries": self.max_retries, "timeout": self.timeout}
            if self.foundry_resource:
                self._client = anthropic.AnthropicFoundry(resource=self.foundry_resource, **options)
            else:
                self._client = anthropic.Anthropic(**options)
        return self._client

    def _async(self) -> Any:
        if self._async_client is None:
            import anthropic

            options = {"api_key": self._key(), "max_retries": self.max_retries, "timeout": self.timeout}
            if self.foundry_resource:
                self._async_client = anthropic.AsyncAnthropicFoundry(
                    resource=self.foundry_resource, **options
                )
            else:
                self._async_client = anthropic.AsyncAnthropic(**options)
        return self._async_client

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        beta, request = self.request_kwargs(messages)
        client = self._sync()
        response = (client.beta.messages if beta else client.messages).create(**request)
        return self.to_result(response)

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        beta, request = self.request_kwargs(messages)
        client = self._async()
        response = await (client.beta.messages if beta else client.messages).create(**request)
        return self.to_result(response)
