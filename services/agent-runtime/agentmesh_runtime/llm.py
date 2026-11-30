"""Provider abstraction for chat models.

Every provider we care about speaks the OpenAI chat-completions protocol, so one class
(`ChatOpenAI` with a custom `base_url`) covers OpenInfer, Ollama, Groq, Gemini and
OpenRouter. The only custom code is the stub model that makes tests and
`docker compose up` work without any key.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.request
from collections.abc import Sequence
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from .config import Settings
from .context import estimate_tokens

log = logging.getLogger(__name__)

PROVIDER_BASE_URLS = {
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "openrouter": "https://openrouter.ai/api/v1",
}


class StubChatModel(BaseChatModel):
    """Deterministic offline model.

    It looks at the system prompt to decide what kind of answer the caller expects and
    produces plausible, stable text so the dashboard demo looks real. It also fills in
    `usage_metadata` so the token-usage plumbing is exercised end to end.
    """

    model_name: str = "agentmesh-stub"
    # Names of the tools attached with bind_tools(), and whether calling them is allowed.
    bound_tools: list[str] = []
    tool_choice_none: bool = False

    @property
    def _llm_type(self) -> str:
        return "agentmesh-stub"

    def bind_tools(self, tools: Sequence[Any], *, tool_choice: Any = None, **kwargs: Any) -> StubChatModel:
        """Same contract as a real chat model: returns a copy that may emit tool calls."""
        names = [t["function"]["name"] if isinstance(t, dict) else getattr(t, "name", str(t)) for t in tools]
        return self.model_copy(update={"bound_tools": names, "tool_choice_none": tool_choice == "none"})

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        system = " ".join(str(m.content) for m in messages if isinstance(m, SystemMessage)).lower()
        humans = [str(m.content) for m in messages if isinstance(m, HumanMessage)]
        user = humans[-1] if humans else ""
        results = [m for m in messages if isinstance(m, ToolMessage)]
        tool_calls: list[dict[str, Any]] = []
        if self.bound_tools or results:
            tool_calls = [] if self.tool_choice_none else self._next_tool_calls(user, results)
            text = "" if tool_calls else self._tool_answer(user, results)
        else:
            text = self._answer_for(system, user)

        prompt_tokens = sum(estimate_tokens(str(m.content)) for m in messages)
        completion_tokens = estimate_tokens(text or json.dumps(tool_calls))
        message = AIMessage(
            content=text,
            tool_calls=tool_calls,
            usage_metadata={
                "input_tokens": prompt_tokens,
                "output_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
            response_metadata={"model_name": self.model_name},
        )
        return ChatResult(generations=[ChatGeneration(message=message)])

    def _next_tool_calls(self, user: str, results: list[ToolMessage]) -> list[dict[str, Any]]:
        """A fixed policy that mirrors what a real model does with these three tools:
        round 1 look things up and calculate, round 2 record a note if asked, then answer."""
        called = {m.name for m in results}
        calls: list[dict[str, Any]] = []
        if not results:
            if "knowledge_search" in self.bound_tools:
                calls.append({"name": "knowledge_search", "args": {"query": _question(user), "k": 3}})
            expression = _find_expression(user)
            if expression and "calculator" in self.bound_tools:
                calls.append({"name": "calculator", "args": {"expression": expression}})
        elif (
            "record_note" in self.bound_tools
            and "record_note" not in called
            and re.search(r"\b(note|record|save|remember|log)\b", user.lower())
        ):
            body = self._tool_answer(user, results)
            calls.append(
                {"name": "record_note", "args": {"title": _first_sentence(user, 80), "body": body[:1500]}}
            )
        round_no = len({m.tool_call_id for m in results}) + 1
        return [
            {**c, "id": f"stub_{c['name']}_{round_no}_{i}", "type": "tool_call"} for i, c in enumerate(calls)
        ]

    @staticmethod
    def _tool_answer(user: str, results: list[ToolMessage]) -> str:
        """Compose the final answer from what the tools returned."""
        lines = [f"Result for: {_first_sentence(user)}", ""]
        for message in results:
            try:
                data = json.loads(str(message.content))
            except json.JSONDecodeError:
                data = {}
            if not isinstance(data, dict):
                continue
            if not data.get("ok"):
                lines.append(f"- {message.name} did not run: {data.get('error', 'unknown error')}")
            elif message.name == "calculator":
                lines.append(f"- Calculation: `{data.get('expression')}` = **{data.get('formatted')}**")
            elif message.name == "knowledge_search":
                titles = [f"[{r.get('title')}]" for r in data.get("results", [])]
                found = ", ".join(titles) if titles else "nothing above the relevance floor"
                lines.append(f"- Knowledge base: {found}")
            elif message.name == "record_note":
                state = "already recorded, not written again" if data.get("deduplicated") else "recorded"
                lines.append(f"- Note {data.get('note_id')} {state}")
        return "\n".join(lines)

    @staticmethod
    def _answer_for(system: str, user: str) -> str:
        if "workflow router" in system:
            # The stub cannot read a goal, so it never picks a workflow: the lead plans.
            return json.dumps({"workflow": None, "params": {}})
        if "lead planner" in system:
            return json.dumps(_stub_plan(user))
        if "engineering specialist" in system:
            return json.dumps(_stub_specialist(user))
        if "lead engineer writing the final report" in system:
            return _stub_report(user)
        topic = _first_sentence(user)
        if "return json" in system and "review" in system:
            return (
                '{"verdict": "approve", "score": 8, '
                '"notes": ["Clear structure", "Claims are supported by the provided context", '
                '"Tighten the introduction before publishing"]}'
            )
        if "outline" in system:
            return (
                f"1. Why {topic} matters\n2. How it works today\n"
                "3. Trade-offs and failure modes\n4. Recommendation"
            )
        if "draft" in system:
            return (
                f"{topic}\n\n"
                "This draft was produced by the AgentMesh stub model, which runs with no API keys so the "
                "platform can be demonstrated offline. It follows the outline: motivation, mechanism, "
                "trade-offs and a recommendation. Swap DEMO_MODE=0 and pick a provider to see real prose."
            )
        if "research" in system or "context" in system:
            return (
                f"Summary for: {topic}\n\n"
                "Based on the retrieved context, AgentMesh runs LangGraph agents behind a gRPC service, "
                "streams RunEvents over RabbitMQ and WebSockets, and pauses for human approval using "
                "LangGraph interrupts. Sources are listed below the answer."
            )
        return f"[stub] {topic}"


# ----------------------------------------------------------------- stub lead / specialist
# A fixed policy that does what a real lead model is asked to do, from text alone, so the
# multi-agent workflow runs end to end offline. Formulas are given in the goal as lines like
#   moment_knm = 12 * 6**2 / 8   [kN*m]
# and later lines may use earlier names, which become {name} references to the board.

_FORMULA_RE = re.compile(
    r"^\s*-?\s*([a-z][a-z0-9_]{0,47})\s*=\s*([^\[\n]+?)\s*(?:\[([^\]]{0,24})\])?\s*$", re.M
)


def _stub_plan(goal: str) -> dict[str, Any]:
    tasks: list[dict[str, Any]] = [
        {
            "id": "t1",
            "kind": "research",
            "instruction": _question(goal, 300),
            "unit": "",
            "output_key": "background",
            "reads": [],
        }
    ]
    names: list[str] = []
    for name, expression, unit in _FORMULA_RE.findall(goal):
        for earlier in names:
            expression = re.sub(rf"\b{earlier}\b", "{" + earlier + "}", expression)
        tasks.append(
            {
                "id": f"t{len(tasks) + 1}",
                "kind": "calc",
                "instruction": f"compute {name}",
                "expression": expression.strip(),
                "unit": unit.strip(),
                "output_key": name,
                "reads": [],
            }
        )
        names.append(name)
    if names:
        tasks.append(
            {
                "id": f"t{len(tasks) + 1}",
                "kind": "analysis",
                "instruction": "state what the computed values mean for the goal",
                "unit": "",
                "output_key": "assessment",
                "reads": names[-2:],
            }
        )
    return {"goal": _first_sentence(goal, 300), "tasks": tasks}


def _stub_specialist(packet_text: str) -> dict[str, Any]:
    try:
        packet = json.loads(packet_text)
    except json.JSONDecodeError:
        return {"summary": "The packet was not readable.", "value": None, "unit": "", "sources": []}
    passages = packet.get("passages")
    if passages is not None:
        titles = list(dict.fromkeys(p.get("title", "untitled") for p in passages))[:3]
        if not titles:
            return {
                "summary": "The knowledge base does not cover this.",
                "value": None,
                "unit": "",
                "sources": [],
            }
        cited = ", ".join(f"[{t}]" for t in titles)
        return {
            "summary": f"Relevant project material: {cited}.",
            "value": None,
            "unit": "",
            "sources": titles,
        }
    board = packet.get("board") or {}
    parts = [f"{key} = {format_board_value(entry)} [rev {entry.get('rev')}]" for key, entry in board.items()]
    summary = "Read " + "; ".join(parts) + "." if parts else "No board values were provided."
    return {"summary": summary, "value": None, "unit": "", "sources": []}


def format_board_value(entry: dict[str, Any]) -> str:
    value = (entry.get("value") or {}) if isinstance(entry.get("value"), dict) else {}
    number = value.get("value")
    text = f"{number:.6g}" if isinstance(number, int | float) else str(value.get("summary", ""))[:80]
    unit = value.get("unit") or ""
    return f"{text} {unit}".strip()


def _stub_report(user: str) -> str:
    goal, _, raw = user.partition("\n\nResults:\n")
    try:
        evidence = json.loads(raw)
    except json.JSONDecodeError:
        return f"[stub] {_first_sentence(goal)}"
    verification = evidence.get("verification") or {}
    lines = []
    if not verification.get("ok", True):
        lines.append(
            f"Verification failed for {verification.get('fail')} check(s); treat the numbers below with care."
        )
    lines.append(f"Result for: {_first_sentence(evidence.get('goal') or goal)}")
    for key, entry in (evidence.get("board") or {}).items():
        number = entry.get("value")
        if isinstance(number, int | float):
            lines.append(
                f"- {key} = {number:.6g} {entry.get('unit', '')} [{key} rev {entry.get('rev')}]".rstrip()
            )
        else:
            text = str(entry.get("summary") or entry.get("error") or "")[:200]
            lines.append(f"- {key}: {text} [{key} rev {entry.get('rev')}]")
    lines.append(
        f"Verification: {verification.get('pass', 0)} passed, {verification.get('fail', 0)} failed, "
        f"{verification.get('unverified', 0)} unverified."
    )
    return "\n".join(lines)


def _first_sentence(text: str, limit: int = 120) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return "the request"
    cut = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
    return cut if len(cut) <= limit else cut[: limit - 3] + "..."


def _question(text: str, limit: int = 200) -> str:
    """The first sentence that asks something, else the first sentence."""
    for sentence in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text).strip()):
        if sentence.endswith("?"):
            return sentence[:limit]
    return _first_sentence(text, limit)


_EXPRESSION_RE = re.compile(r"[-+]?[\d(][\d\s.()+\-*/^%eE]*[\d)]")


def _find_expression(text: str) -> str:
    """The longest arithmetic-looking span in the text, or "" if there is none."""
    best = ""
    for match in _EXPRESSION_RE.finditer(text):
        candidate = match.group(0).strip()
        has_operator = re.search(r"\d\s*[-+*/^%]\s*[\d(]", candidate) is not None
        if has_operator and candidate.count("(") == candidate.count(")") and len(candidate) > len(best):
            best = candidate
    return best


# Key in AIMessage.additional_kwargs: {tool_call_id: extra_content} as the provider sent it.
TOOL_CALL_EXTRAS_KEY = "tool_call_extra_content"


def _make_signature_preserving_chat_model() -> type:
    """ChatOpenAI that round-trips the provider-specific `extra_content` of each tool call.

    Gemini's thinking models (gemini-3.x through the OpenAI-compatible endpoint) attach
    `extra_content.google.thought_signature` to every tool call and answer the next request
    with a bare HTTP 400 unless that exact value is sent back with the call. langchain-openai
    1.7 drops the field in both directions: the response parser does not keep it and the
    request builder rebuilds tool calls from id, name and arguments only.

    This subclass stores the field on the AIMessage when the response arrives and puts it
    back on the matching tool call when the request is built. Because the AIMessage is part of
    the graph state, the signature is in the LangGraph checkpoint too, so a run that resumes
    after a restart still sends it.
    """
    from langchain_openai import ChatOpenAI

    class SignaturePreservingChatOpenAI(ChatOpenAI):
        def _create_chat_result(self, response: Any, generation_info: dict | None = None) -> ChatResult:
            result = super()._create_chat_result(response, generation_info)
            raw = response if isinstance(response, dict) else response.model_dump()
            for choice, generation in zip(raw.get("choices") or [], result.generations, strict=False):
                extras = {
                    call["id"]: call["extra_content"]
                    for call in (choice.get("message") or {}).get("tool_calls") or []
                    if call.get("id") and call.get("extra_content")
                }
                if extras:
                    generation.message.additional_kwargs[TOOL_CALL_EXTRAS_KEY] = extras
            return result

        def _get_request_payload(self, input_: Any, *, stop: list[str] | None = None, **kwargs: Any) -> dict:
            payload = super()._get_request_payload(input_, stop=stop, **kwargs)
            extras: dict[str, Any] = {}
            for message in self._convert_input(input_).to_messages():
                if isinstance(message, AIMessage):
                    extras.update(message.additional_kwargs.get(TOOL_CALL_EXTRAS_KEY) or {})
            if extras:
                for message in payload.get("messages") or []:
                    for call in message.get("tool_calls") or []:
                        if call.get("id") in extras:
                            call["extra_content"] = extras[call["id"]]
            return payload

    return SignaturePreservingChatOpenAI


def _ollama_reachable(base_url: str, timeout: float = 0.8) -> bool:
    try:
        root = base_url.rsplit("/v1", 1)[0]
        with urllib.request.urlopen(f"{root}/api/tags", timeout=timeout) as resp:  # noqa: S310
            return resp.status == 200
    except Exception:
        return False


def resolve_provider(settings: Settings) -> str:
    """Decide which provider to use. Explicit wins; 'auto' probes Ollama, then Groq, then stub."""
    if settings.demo_mode:
        return "stub"
    if settings.llm_provider != "auto":
        return settings.llm_provider
    if settings.openinfer_base_url:
        return "openinfer"
    if _ollama_reachable(settings.ollama_base_url):
        return "ollama"
    if settings.groq_api_key:
        return "groq"
    log.warning("no LLM provider reachable and no API key set; falling back to the stub model")
    return "stub"


def build_chat_model(settings: Settings, provider: str | None = None) -> BaseChatModel:
    provider = provider or resolve_provider(settings)
    if provider == "stub":
        return StubChatModel()

    # Imported here so the stub path never needs the openai client installed/configured.
    from langchain_openai import ChatOpenAI

    if provider == "openinfer":
        if not settings.openinfer_base_url:
            raise ValueError("LLM_PROVIDER=openinfer requires OPENINFER_BASE_URL")
        return ChatOpenAI(
            model=settings.llm_model,
            base_url=settings.openinfer_base_url,
            api_key=settings.openinfer_api_key or "not-needed",
            temperature=0.2,
            max_retries=settings.llm_max_retries,
        )
    if provider == "ollama":
        return ChatOpenAI(
            model=settings.llm_model,
            base_url=settings.ollama_base_url,
            api_key="ollama",
            temperature=0.2,
            max_retries=settings.llm_max_retries,
        )
    if provider in PROVIDER_BASE_URLS:
        key = {
            "groq": settings.groq_api_key,
            "gemini": settings.gemini_api_key,
            "openrouter": settings.openrouter_api_key,
        }[provider]
        if not key:
            raise ValueError(f"LLM_PROVIDER={provider} requires {provider.upper()}_API_KEY")
        # Gemini needs its tool-call thought signatures sent back; the others ignore the field.
        model_class = _make_signature_preserving_chat_model() if provider == "gemini" else ChatOpenAI
        return model_class(
            model=settings.llm_model,
            base_url=PROVIDER_BASE_URLS[provider],
            api_key=key,
            temperature=0.2,
            max_retries=settings.llm_max_retries,
        )
    raise ValueError(f"unknown LLM provider {provider!r}")


def usage_from_message(message: BaseMessage) -> dict[str, int]:
    """Normalise LangChain usage_metadata into the proto TokenUsage shape."""
    meta = getattr(message, "usage_metadata", None) or {}
    prompt = int(meta.get("input_tokens", 0))
    completion = int(meta.get("output_tokens", 0))
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": int(meta.get("total_tokens", prompt + completion)),
    }
