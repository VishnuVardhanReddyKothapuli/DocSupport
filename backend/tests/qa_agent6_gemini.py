"""
QA Agent 6 — Gemini API & AI Pipeline Audit & Test Suite
======================================================
Tests:
1. Configuration, SDK version, & skill compliance audit (no production code modified).
2. Live Gemini API test (skipped/blocked if GEMINI_API_KEY is missing or placeholder).
3. Prompt construction, citation [1] generation, grounding & abstention guardrails.
4. Rate-limit, auth error, timeout, malformed/empty response handling, and Groq <-> Gemini mutual failover.
5. LangGraph RAG pipeline node_generate + node_output_guard integration.
"""

import importlib.metadata
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

# Ensure backend package is importable
BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("STRICT_EMBEDDINGS", "false")

from app.config import Settings, settings
from app.schemas.query import Citation
from app.services.guardrails import ABSTENTION_PHRASE, DualGuardrailEngine
from app.services.llm import LLMService, SYSTEM_PROMPT, format_context_prompt


def _make_citation(
    idx: int = 1,
    content: str = "DocSupport supports PostgreSQL 16 with pgvector for vector similarity search.",
    file_path: str = "docs/architecture.md",
    page_number: int = 2,
    line_start: int = 10,
    line_end: int = 20,
) -> Citation:
    return Citation(
        id=f"chunk-{idx}",
        chunk_index=idx - 1,
        content=content,
        similarity=0.92,
        file_path=file_path,
        page_number=page_number,
        line_start=line_start,
        line_end=line_end,
    )


def _has_real_gemini_key() -> bool:
    key = settings.GEMINI_API_KEY or os.environ.get("GEMINI_API_KEY", "") or os.environ.get("GOOGLE_API_KEY", "")
    return bool(key and not key.startswith("your_") and len(key.strip()) > 10)


# ---------------------------------------------------------------------------
# 1. SDK, Config & Model Audit Tests (Documenting Compliance Gaps)
# ---------------------------------------------------------------------------
class TestGeminiSkillComplianceAudit:
    """Audits SDK version, configured models, and API surface against gemini-api-dev skill."""

    def test_google_genai_sdk_installed_and_version_reported(self):
        version_str = importlib.metadata.version("google-genai")
        assert version_str, "google-genai package must be installed"
        major, minor, *_ = (int(p) for p in version_str.split(".")[:2])
        # Skill requires >= 3.5.0; record exact gap if older
        if (major, minor) < (3, 5):
            pytest.xfail(
                f"AUDIT GAP: Installed google-genai=={version_str} is below skill requirement >= 3.5.0 "
                "(requirements.txt specifies google-genai>=2.0.0)."
            )

    def test_config_default_gemini_models_not_deprecated(self):
        fresh = Settings(_env_file=None)
        deprecated_prefixes = ("gemini-2.5-", "gemini-2.0-", "gemini-1.5-")
        bad = [
            m
            for m in (fresh.GEMINI_MODEL, fresh.GEMINI_FALLBACK_MODEL)
            if m.startswith(deprecated_prefixes)
        ]
        if bad:
            pytest.xfail(
                f"AUDIT GAP: config.py defaults use deprecated/legacy Gemini models {bad}; "
                "gemini-api-dev skill requires current models such as 'gemini-4-hydrogen' / 'gemini-3.5-flash-lite'."
            )

    def test_llm_uses_interactions_api_instead_of_generate_content(self):
        import inspect

        src = inspect.getsource(LLMService._execute_gemini)
        if "client.models.generate_content" in src and "client.interactions.create" not in src:
            pytest.xfail(
                "AUDIT GAP: LLMService._execute_gemini uses legacy client.models.generate_content() "
                "with types.GenerateContentConfig instead of client.interactions.create()."
            )


# ---------------------------------------------------------------------------
# 2. Live Gemini API Test (Conditional on GEMINI_API_KEY)
# ---------------------------------------------------------------------------
class TestLiveGeminiAPI:
    def test_live_gemini_grounded_citation_and_abstention(self):
        if not _has_real_gemini_key():
            pytest.skip("BLOCKED: GEMINI_API_KEY is missing or placeholder in .env / environment.")

        citations = [
            _make_citation(
                1,
                content="The DocSupport backend runs on FastAPI with PostgreSQL 16 and pgvector.",
            )
        ]
        ans, provider, model = LLMService.generate_grounded_answer_with_metadata(
            query="What database does DocSupport backend use?",
            citations=citations,
            preferred_provider="gemini",
        )
        assert provider == "gemini"
        assert "[1]" in ans
        is_grounded, abstained, final_ans, verified = DualGuardrailEngine.inspect_output(ans, citations)
        assert is_grounded is True
        assert abstained is False
        assert len(verified) == 1

        # Abstention check on unrelated question
        ans_abstain, provider2, _ = LLMService.generate_grounded_answer_with_metadata(
            query="What is the exact stock price of Acme Corp today?",
            citations=citations,
            preferred_provider="gemini",
        )
        assert provider2 == "gemini"
        _, abstained2, final_abstain, verified2 = DualGuardrailEngine.inspect_output(ans_abstain, citations)
        assert abstained2 is True
        assert final_abstain == ABSTENTION_PHRASE
        assert verified2 == []


# ---------------------------------------------------------------------------
# 3. Prompt Construction, Citation [1], Grounding & Abstention Pipeline
# ---------------------------------------------------------------------------
class TestPromptAndGroundingPipeline:
    def test_format_context_prompt_empty(self):
        assert format_context_prompt([]) == "No relevant context available."

    def test_format_context_prompt_with_metadata(self):
        chunks = [
            _make_citation(1, content="Chunk one content.", file_path="a.md", page_number=3, line_start=1, line_end=15),
            _make_citation(2, content="Chunk two content.", file_path=None, page_number=None, line_start=None, line_end=None),
        ]
        chunks[1].url = "https://example.com/doc"
        formatted = format_context_prompt(chunks)
        assert "--- Chunk [1] (Source: a.md | Page: 3 | Lines: 1-15) ---" in formatted
        assert "Chunk one content." in formatted
        assert "--- Chunk [2] (Source: https://example.com/doc) ---" in formatted
        assert "Chunk two content." in formatted

    def test_empty_citations_short_circuits_with_abstention(self):
        ans, provider, model = LLMService.generate_grounded_answer_with_metadata(
            query="Anything?",
            citations=[],
            preferred_provider="gemini",
        )
        assert ans == ABSTENTION_PHRASE
        assert provider == "guardrail"
        assert model == "none"

    def test_gemini_citation_1_passes_output_guardrail(self, monkeypatch):
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini-key-123456")
        monkeypatch.setattr(settings, "GROQ_API_KEY", "")
        monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-4-hydrogen")

        mock_client = MagicMock()
        mock_client.interactions.create.return_value = SimpleNamespace(
            output_text="DocSupport uses PostgreSQL 16 with pgvector [1]."
        )

        with patch("google.genai.Client", return_value=mock_client):
            ans, provider, model = LLMService.generate_grounded_answer_with_metadata(
                query="What database does DocSupport use?",
                citations=[_make_citation(1)],
                preferred_provider="gemini",
            )

        assert provider == "gemini"
        assert model == "gemini-4-hydrogen"
        assert "[1]" in ans

        is_grounded, abstained, final_ans, verified = DualGuardrailEngine.inspect_output(
            ans, [_make_citation(1)]
        )
        assert is_grounded is True
        assert abstained is False
        assert final_ans == "DocSupport uses PostgreSQL 16 with pgvector [1]."
        assert len(verified) == 1
        assert verified[0].id == "chunk-1"

    def test_gemini_abstention_phrase_handled_by_output_guardrail(self, monkeypatch):
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini-key-123456")
        monkeypatch.setattr(settings, "GROQ_API_KEY", "")

        mock_client = MagicMock()
        mock_client.interactions.create.return_value = SimpleNamespace(output_text=ABSTENTION_PHRASE)

        with patch("google.genai.Client", return_value=mock_client):
            ans, provider, _ = LLMService.generate_grounded_answer_with_metadata(
                query="Unrelated question?",
                citations=[_make_citation(1)],
                preferred_provider="gemini",
            )

        assert provider == "gemini"
        is_grounded, abstained, final_ans, verified = DualGuardrailEngine.inspect_output(
            ans, [_make_citation(1)]
        )
        assert is_grounded is True
        assert abstained is True
        assert final_ans == ABSTENTION_PHRASE
        assert verified == []

    def test_hallucinated_citation_index_rejected_by_output_guardrail(self):
        is_grounded, abstained, final_ans, verified = DualGuardrailEngine.inspect_output(
            "The answer is 42 [99].",
            [_make_citation(1)],
        )
        assert is_grounded is False
        assert abstained is True
        assert final_ans == ABSTENTION_PHRASE
        assert verified == []


# ---------------------------------------------------------------------------
# 4. Rate-Limit, Error, Timeout, Malformed Response & Mutual Failover
# ---------------------------------------------------------------------------
class TestGeminiResilienceAndMutualFailover:
    def test_gemini_rate_limit_429_falls_back_to_next_candidate_model(self, monkeypatch):
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini-key-123456")
        monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-4-hydrogen")
        monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")

        mock_client = MagicMock()
        mock_client.interactions.create.side_effect = [
            Exception("429 RESOURCE_EXHAUSTED: Quota exceeded"),
            SimpleNamespace(output_text="Fallback model succeeded [1]."),
        ]

        with patch("google.genai.Client", return_value=mock_client):
            ans, model = LLMService._execute_gemini("Prompt")

        assert ans == "Fallback model succeeded [1]."
        assert model == "gemini-3.5-flash-lite"
        assert mock_client.interactions.create.call_count == 2

    def test_gemini_auth_error_401_breaks_early(self, monkeypatch):
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-bad-key-123456")
        monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-4-hydrogen")
        monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")

        mock_client = MagicMock()
        mock_client.interactions.create.side_effect = Exception("401 API_KEY_INVALID")

        with patch("google.genai.Client", return_value=mock_client):
            ans, model = LLMService._execute_gemini("Prompt")

        assert ans is None
        assert model is None
        assert mock_client.interactions.create.call_count == 1

    def test_gemini_timeout_handled_gracefully(self, monkeypatch):
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini-key-123456")
        monkeypatch.setattr(settings, "GROQ_API_KEY", "")

        mock_client = MagicMock()
        mock_client.interactions.create.side_effect = TimeoutError("Request timed out after 30s")

        with patch("google.genai.Client", return_value=mock_client):
            ans, provider, model = LLMService.generate_grounded_answer_with_metadata(
                query="Test timeout?",
                citations=[_make_citation(1)],
                preferred_provider="gemini",
            )

        assert ans == ABSTENTION_PHRASE
        assert provider == "unavailable"
        assert model == "none"

    @pytest.mark.parametrize(
        "bad_response",
        [
            None,
            SimpleNamespace(output_text=None),
            SimpleNamespace(output_text=""),
            SimpleNamespace(output_text="   \n\t  "),
        ],
    )
    def test_gemini_empty_or_none_response_triggers_fallback(self, monkeypatch, bad_response):
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini-key-123456")
        monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-4-hydrogen")
        monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")

        mock_client = MagicMock()
        mock_client.interactions.create.side_effect = [
            bad_response,
            SimpleNamespace(output_text="Recovered on second model [1]."),
        ]

        with patch("google.genai.Client", return_value=mock_client):
            ans, model = LLMService._execute_gemini("Prompt")

        assert ans == "Recovered on second model [1]."
        assert model == "gemini-3.5-flash-lite"

    def test_gemini_response_text_property_raises_value_error(self, monkeypatch):
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini-key-123456")
        monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-4-hydrogen")
        monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")

        class SafetyBlockedResponse:
            @property
            def output_text(self):
                raise ValueError("Cannot get the response text: candidate blocked by safety.")

        mock_client = MagicMock()
        mock_client.interactions.create.side_effect = [
            SafetyBlockedResponse(),
            SimpleNamespace(output_text="Recovered after safety block [1]."),
        ]

        with patch("google.genai.Client", return_value=mock_client):
            ans, model = LLMService._execute_gemini("Prompt")

        assert ans == "Recovered after safety block [1]."
        assert model == "gemini-3.5-flash-lite"

    def test_mutual_failover_groq_to_gemini(self, monkeypatch):
        monkeypatch.setattr(settings, "PRIMARY_LLM_PROVIDER", "groq")
        monkeypatch.setattr(settings, "GROQ_API_KEY", "fake-groq-key-123456")
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini-key-123456")

        with patch.object(LLMService, "_execute_groq", return_value=(None, None)) as m_groq, \
             patch.object(LLMService, "_execute_gemini", return_value=("Gemini failover answer [1].", "gemini-4-hydrogen")) as m_gemini:
            ans, provider, model = LLMService.generate_grounded_answer_with_metadata(
                query="Test failover?",
                citations=[_make_citation(1)],
            )

        m_groq.assert_called_once()
        m_gemini.assert_called_once()
        assert ans == "Gemini failover answer [1]."
        assert provider == "gemini"
        assert model == "gemini-4-hydrogen"

    def test_mutual_failover_gemini_to_groq(self, monkeypatch):
        monkeypatch.setattr(settings, "PRIMARY_LLM_PROVIDER", "gemini")
        monkeypatch.setattr(settings, "GROQ_API_KEY", "fake-groq-key-123456")
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini-key-123456")

        with patch.object(LLMService, "_execute_gemini", return_value=(None, None)) as m_gemini, \
             patch.object(LLMService, "_execute_groq", return_value=("Groq failover answer [1].", "llama-3.3-70b-versatile")) as m_groq:
            ans, provider, model = LLMService.generate_grounded_answer_with_metadata(
                query="Test reverse failover?",
                citations=[_make_citation(1)],
            )

        m_gemini.assert_called_once()
        m_groq.assert_called_once()
        assert ans == "Groq failover answer [1]."
        assert provider == "groq"
        assert model == "llama-3.3-70b-versatile"

    def test_smart_key_presence_skips_missing_primary_key(self, monkeypatch):
        monkeypatch.setattr(settings, "PRIMARY_LLM_PROVIDER", "groq")
        monkeypatch.setattr(settings, "GROQ_API_KEY", "your_groq_api_key_here")
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini-key-123456")

        with patch.object(LLMService, "_execute_groq") as m_groq, \
             patch.object(LLMService, "_execute_gemini", return_value=("Direct Gemini [1].", "gemini-4-hydrogen")) as m_gemini:
            ans, provider, model = LLMService.generate_grounded_answer_with_metadata(
                query="Test smart routing?",
                citations=[_make_citation(1)],
            )

        m_groq.assert_not_called()
        m_gemini.assert_called_once()
        assert provider == "gemini"

    def test_both_providers_fail_returns_abstention(self, monkeypatch):
        monkeypatch.setattr(settings, "GROQ_API_KEY", "fake-groq-key-123456")
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini-key-123456")

        with patch.object(LLMService, "_execute_groq", return_value=(None, None)), \
             patch.object(LLMService, "_execute_gemini", return_value=(None, None)):
            ans, provider, model = LLMService.generate_grounded_answer_with_metadata(
                query="Both fail?",
                citations=[_make_citation(1)],
            )

        assert ans == ABSTENTION_PHRASE
        assert provider == "unavailable"
        assert model == "none"


# ---------------------------------------------------------------------------
# 5. LangGraph RAG Pipeline Integration (node_generate + node_output_guard)
# ---------------------------------------------------------------------------
class TestRAGGraphGeminiIntegration:
    @pytest.mark.asyncio
    async def test_node_generate_and_output_guard_with_gemini(self, monkeypatch):
        from app.services.rag_graph import node_generate, node_output_guard

        monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-gemini-key-123456")
        monkeypatch.setattr(settings, "GROQ_API_KEY", "")
        monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-4-hydrogen")

        mock_client = MagicMock()
        mock_client.interactions.create.return_value = SimpleNamespace(
            output_text="DocSupport uses FastAPI and pgvector [1]."
        )

        citations = [_make_citation(1)]
        state = {
            "query": "What stack does DocSupport use?",
            "citations": citations,
            "preferred_provider": "gemini",
            "langfuse_trace": None,
        }

        with patch("google.genai.Client", return_value=mock_client):
            gen_out = await node_generate(state)

        assert gen_out["llm_provider"] == "gemini"
        assert gen_out["llm_model"] == "gemini-4-hydrogen"
        assert "[1]" in gen_out["raw_answer"]

        state.update(gen_out)
        guard_out = await node_output_guard(state)
        assert guard_out["abstained"] is False
        assert guard_out["final_answer"] == "DocSupport uses FastAPI and pgvector [1]."
        assert len(guard_out["verified_citations"]) == 1
