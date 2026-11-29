from langchain_core.messages import HumanMessage, SystemMessage

from agentmesh_runtime.config import Settings
from agentmesh_runtime.llm import (
    PROVIDER_BASE_URLS,
    StubChatModel,
    build_chat_model,
    resolve_provider,
    usage_from_message,
)


def test_demo_mode_always_resolves_to_stub() -> None:
    s = Settings(demo_mode=True, llm_provider="groq", groq_api_key="x", _env_file=None)
    assert resolve_provider(s) == "stub"
    assert isinstance(build_chat_model(s), StubChatModel)


def test_explicit_provider_builds_chat_openai_with_expected_base_url() -> None:
    s = Settings(demo_mode=False, llm_provider="groq", groq_api_key="gsk_test", _env_file=None)
    model = build_chat_model(s)
    assert model.__class__.__name__ == "ChatOpenAI"
    assert model.openai_api_base == PROVIDER_BASE_URLS["groq"]  # type: ignore[attr-defined]


def test_missing_key_is_a_clear_error() -> None:
    s = Settings(demo_mode=False, llm_provider="openrouter", openrouter_api_key=None, _env_file=None)
    try:
        build_chat_model(s)
    except ValueError as exc:
        assert "OPENROUTER_API_KEY" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_auto_without_anything_reachable_falls_back_to_stub() -> None:
    s = Settings(
        demo_mode=False,
        llm_provider="auto",
        ollama_base_url="http://127.0.0.1:1/v1",  # nothing listens here
        groq_api_key=None,
        _env_file=None,
    )
    assert resolve_provider(s) == "stub"


async def test_stub_reports_usage_and_reacts_to_system_prompt() -> None:
    model = StubChatModel()
    reply = await model.ainvoke(
        [SystemMessage(content="Produce a numbered outline"), HumanMessage(content="Topic")]
    )
    assert "1." in str(reply.content)
    usage = usage_from_message(reply)
    assert usage["prompt_tokens"] > 0 and usage["completion_tokens"] > 0
    assert usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"]


def test_gemini_tool_call_thought_signature_survives_the_round_trip() -> None:
    """Gemini answers HTTP 400 to a tool result unless the call's thought_signature comes back."""
    from langchain_core.messages import AIMessage, ToolMessage

    from agentmesh_runtime.llm import TOOL_CALL_EXTRAS_KEY

    s = Settings(
        demo_mode=False,
        llm_provider="gemini",
        gemini_api_key="test",
        llm_model="gemini-3.5-flash",
        _env_file=None,
    )
    model = build_chat_model(s)
    signature = {"google": {"thought_signature": "c2lnbmF0dXJl"}}
    response = {
        "id": "r1",
        "object": "chat.completion",
        "created": 0,
        "model": "gemini-3.5-flash",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "calculator", "arguments": '{"expression": "6*7"}'},
                            "extra_content": signature,
                        }
                    ],
                },
            }
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }
    reply = model._create_chat_result(response).generations[0].message
    assert isinstance(reply, AIMessage) and reply.tool_calls[0]["id"] == "call_1"
    assert reply.additional_kwargs[TOOL_CALL_EXTRAS_KEY] == {"call_1": signature}

    history = [
        HumanMessage(content="compute 6*7"),
        reply,
        ToolMessage(content='{"ok": true, "result": 42}', tool_call_id="call_1", name="calculator"),
    ]
    payload = model._get_request_payload(history)
    sent = next(m for m in payload["messages"] if m["role"] == "assistant")
    assert sent["tool_calls"][0]["extra_content"] == signature

    # Other providers are plain ChatOpenAI and never send the field.
    groq = build_chat_model(Settings(demo_mode=False, llm_provider="groq", groq_api_key="x", _env_file=None))
    assert groq.__class__.__name__ == "ChatOpenAI"
    assert groq.max_retries == 6  # free tiers rate-limit: wait and retry instead of failing the run
