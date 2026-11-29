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
