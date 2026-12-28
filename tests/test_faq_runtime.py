from shopbot import faq_runtime


def test_faq_runtime_never_reads_dotenv_or_constructs_gemini_during_tests(monkeypatch):
    monkeypatch.setenv("CSGUARD_TESTING", "1")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_API_KEY", "must-not-be-used")
    monkeypatch.setattr(
        faq_runtime,
        "load_dotenv",
        lambda: (_ for _ in ()).throw(AssertionError(".env must not be loaded in tests")),
    )
    monkeypatch.setattr(
        faq_runtime,
        "GeminiLLMAdapter",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Gemini must not be constructed")),
    )

    assert faq_runtime.build_faq_runtime() == (None, None)


def test_faq_runtime_uses_separate_daily_quota_without_pacing_or_retries(monkeypatch):
    captured = {}

    class FakeEmbeddingAdapter:
        embed_model = "gemini-embedding-001"

        def embed(self, texts):
            return [[1.0] for _ in texts]

    def make_adapter(api_key, model, **kwargs):
        captured.update(api_key=api_key, model=model, **kwargs)
        return FakeEmbeddingAdapter()

    monkeypatch.setenv("CSGUARD_TESTING", "0")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_DAILY_CALL_LIMIT", "23")
    monkeypatch.setenv("LLM_EMBED_DAILY_CALL_LIMIT", "7")
    monkeypatch.setenv("LLM_EMBED_MODEL", "gemini-embedding-001")
    monkeypatch.setenv("LLM_EMBED_TIMEOUT_SECONDS", "3")
    monkeypatch.setattr(faq_runtime, "load_dotenv", lambda: None)
    monkeypatch.setattr(faq_runtime, "GeminiLLMAdapter", make_adapter)

    matcher, embed = faq_runtime.build_faq_runtime()

    assert matcher is not None
    assert callable(embed)
    assert captured["limiter"].limit == 7
    assert captured["limiter"].path.name == ".faq_embedding_usage.json"
    assert captured["retries"] == 0
    assert captured["min_interval_s"] == 0
    assert captured["timeout_s"] == 3
