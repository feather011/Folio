import json
from math import sqrt

import httpx
import pytest

from folio.retrieval_config import profile_from_environment
from folio.retrieval_embedding import EmbeddingUnavailable, OllamaEmbeddingProvider


def test_embedding_provider_validates_identity_and_batches(monkeypatch):
    digest = "a" * 64
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", digest)
    profile = profile_from_environment("postgresql")
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.path == "/api/tags":
            body = {"models": [{"name": "qwen3-embedding:0.6b-q8_0", "digest": digest}]}
        elif request.url.path == "/api/show":
            body = {"model_info": {"general.architecture": "qwen3", "qwen3.embedding_length": 1024}}
        else:
            payload = json.loads(request.content)
            body = {"embeddings": [[1.0] + [0.0] * 1023 for _ in payload["input"]]}
            assert payload["truncate"] is False
            assert payload["options"]["num_ctx"] == 1024
        return httpx.Response(200, json=body)

    provider = OllamaEmbeddingProvider(profile, transport_factory=lambda: httpx.MockTransport(handle))
    vectors = provider.embed(["one", "two", "three"], batch_size=2)
    assert [len(vector) for vector in vectors] == [1024, 1024, 1024]
    assert sum(request.url.path == "/api/embed" for request in requests) == 2


def test_embedding_provider_fails_closed_on_wrong_dimensions(monkeypatch):
    digest = "b" * 64
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", digest)
    profile = profile_from_environment("postgresql")

    def handle(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3-embedding:0.6b-q8_0", "digest": digest}]})
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"model_info": {"general.architecture": "qwen3",
                                                                 "qwen3.embedding_length": 1024}})
        return httpx.Response(200, json={"embeddings": [[1.0, 2.0]]})

    provider = OllamaEmbeddingProvider(profile, transport_factory=lambda: httpx.MockTransport(handle))
    with pytest.raises(EmbeddingUnavailable, match="embedding_dimension_mismatch"):
        provider.embed(["invalid"])


@pytest.mark.parametrize("endpoint", [
    "https://127.0.0.1:11434", "http://127.0.0.1.attacker.invalid:11434",
    "http://192.0.2.10:11434", "http://user:pass@localhost:11434",
])
def test_embedding_provider_rejects_non_loopback_endpoints(monkeypatch, endpoint):
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "c" * 64)
    profile = profile_from_environment("postgresql")
    provider = OllamaEmbeddingProvider(profile, base_url=endpoint)
    with pytest.raises(EmbeddingUnavailable, match="ollama_endpoint_not_local"):
        provider.embed(["must never leave this machine"])


@pytest.mark.skipif(__import__("os").getenv("FOLIO_TEST_REAL_OLLAMA") != "1",
                    reason="real local Ollama integration is opt-in")
def test_real_ollama_provider_identity_and_vector(monkeypatch):
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST",
                       "ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d")
    profile = profile_from_environment("postgresql")
    vector = OllamaEmbeddingProvider(profile).embed(["Folio retrieval evidence"])[0]
    norm = sqrt(sum(value * value for value in vector))
    assert len(vector) == 1024
    assert all(value == value for value in vector)
    assert 0.99 <= norm <= 1.01
