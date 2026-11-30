"""Environment configuration for the runtime.

pydantic-settings maps each field to an environment variable of the same name in upper
case (``demo_mode`` <- ``DEMO_MODE``). A ``.env`` file in the working directory is read
too, which is how `uv run python -m agentmesh_runtime` picks up local settings. Nothing
here is secret by default; keys arrive only through the environment.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

LLMProvider = Literal["auto", "stub", "openinfer", "ollama", "groq", "gemini", "openrouter"]
EmbeddingsProvider = Literal["stub", "fastembed", "gemini", "openai-compatible", "sentence-transformers"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # DEMO_MODE=1 means: stub LLM, stub embeddings, no outbound calls. CI and compose default.
    demo_mode: bool = True

    # LLM selection. "auto" tries Ollama, then Groq (if GROQ_API_KEY), then falls back to stub.
    llm_provider: LLMProvider = "auto"
    llm_model: str = "llama3.2"
    openinfer_base_url: str | None = None
    openinfer_api_key: str | None = None
    ollama_base_url: str = "http://localhost:11434/v1"
    groq_api_key: str | None = None
    gemini_api_key: str | None = None
    openrouter_api_key: str | None = None
    # Retries for a model call that fails with 429 / 5xx / a timeout. The OpenAI client backs off
    # exponentially (capped at 8 s) and honours Retry-After, so free tiers wait instead of failing
    # the run. Each retry is inside the node, so cancel still interrupts it.
    llm_max_retries: int = Field(default=6, ge=0, le=10)

    # ---- Model gateway: logical roles mapped to concrete models (see models/gateway.py and
    # ---- docs/adr/0010). A role is "provider:model", or a comma-separated chain where each
    # ---- later entry is a fallback for the one before it. Empty = the default model above.
    #   MODEL_LEAD=anthropic:claude-opus-5-5,groq:openai/gpt-oss-120b
    #   MODEL_SPECIALIST=anthropic:claude-haiku-5-5
    model_lead: str = ""
    model_specialist: str = ""
    # The router (filter) model that picks a prepared workflow, and the model that writes the
    # final report. Both are small-model jobs: empty = the specialist's chain.
    model_router: str = ""
    model_reporter: str = ""
    # Native Anthropic Messages API adapter (provider "anthropic").
    anthropic_api_key: str | None = None
    # Effort for Claude models: low | medium | high | xhigh | max. Empty = the model's default.
    anthropic_effort: str = ""
    anthropic_max_tokens: int = Field(default=16000, ge=256)
    # Server-side refusal fallbacks on models that support them (beta header added for you).
    anthropic_server_fallbacks: bool = True
    # Claude on Microsoft Foundry (provider "anthropic-foundry"): the same Messages API through
    # an Azure resource. The model id is your deployment name.
    anthropic_foundry_api_key: str | None = None
    anthropic_foundry_resource: str | None = None
    # Extra or overriding price profiles, USD per million tokens:
    #   {"groq:openai/gpt-oss-120b": {"input": 0.15, "output": 0.60}}
    # A model with no profile is reported as unpriced, never as free.
    model_pricing_json: str = ""

    # Embeddings. "fastembed" is a local ONNX model: real neural embeddings, no key, no rate
    # limit. "gemini" uses the free Gemini embeddings API. Empty model = the provider's default.
    embeddings_provider: EmbeddingsProvider = "stub"
    embeddings_model: str = ""
    # Texts embedded per minute for API providers (the Gemini free tier allows 100). Calls
    # are paced to stay under it instead of failing with 429. 0 = no pacing.
    embeddings_texts_per_minute: int = Field(default=90, ge=0)

    # Postgres (pgvector image). Used for LangGraph checkpoints and semantic memory.
    database_url: str | None = None

    # Event bus URL: memory:// | amqp://... | kafka://host:port
    bus_url: str = "memory://"

    agent_runtime_grpc_port: int = Field(default=50051, ge=1, le=65535)

    # Context-window budget applied before every model call (see context.py).
    context_budget_tokens: int = 6000

    # Default hard cap on total tokens per run when StartRun does not set one. 0 = unlimited.
    run_max_total_tokens: int = 0
    # Default cap on a run's model spend in USD when StartRun does not set one. 0 = unlimited.
    # Checked after every model call, so a run can pass it by at most one call.
    run_max_cost_usd: float = Field(default=0.0, ge=0)

    # Lead agent: tasks in one plan, and characters of the context packet a specialist gets.
    lead_max_tasks: int = Field(default=6, ge=1, le=20)
    # Who plans (agents/workflows.py). off: always the lead model. deterministic: a prepared
    # workflow when the goal matches one exactly, else the lead model. model: additionally ask
    # the small router model to pick a workflow before falling back to the lead model.
    lead_router: Literal["off", "deterministic", "model"] = "deterministic"
    # Extra directory of reviewed workflow scripts (*.json), next to the built-in ones.
    workflows_dir: str = ""
    specialist_max_context_chars: int = Field(default=6000, ge=500)

    # Max events kept in the in-process run store per run (the gateway persists the full log).
    run_store_max_events: int = 500

    # ---- Fixed limits. Every input that costs tokens, embeddings or storage is bounded, so a
    # ---- free tier cannot be drained by one large request. See docs/adr/0008 and 0009.
    # Characters accepted as a run's input (StartRun rejects longer text).
    run_max_input_chars: int = Field(default=8000, ge=1)
    # Knowledge ingestion: one document, its chunks, and the whole namespace.
    knowledge_max_document_chars: int = Field(default=50_000, ge=100)
    knowledge_chunk_chars: int = Field(default=900, ge=100)
    knowledge_chunk_overlap_chars: int = Field(default=120, ge=0)
    knowledge_max_chunks_per_document: int = Field(default=120, ge=1)
    knowledge_max_chunks_total: int = Field(default=5000, ge=1)
    # Knowledge search: query length, result count, and the similarity below which a hit is
    # treated as noise and dropped. A negative value means "use the embedding model's default".
    knowledge_max_query_chars: int = Field(default=500, ge=1)
    knowledge_max_results: int = Field(default=10, ge=1)
    knowledge_min_score: float = -1.0
    # Tool-using agents: model/tool round trips per run, calls per round, size of one tool
    # result fed back to the model, and seconds one tool may run.
    agent_max_tool_steps: int = Field(default=6, ge=1)
    agent_max_tool_calls_per_step: int = Field(default=4, ge=1)
    tool_output_max_chars: int = Field(default=4000, ge=200)
    tool_timeout_seconds: float = Field(default=20.0, gt=0)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
