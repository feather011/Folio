"""Narrow Ollama provider for the immutable Retrieval V1 profile."""

from math import isfinite
from ipaddress import ip_address
import os
from collections.abc import Callable
from urllib.parse import urlsplit

import httpx

from .retrieval_config import DIMENSIONS, MODEL_NAME, RetrievalConfigError, RetrievalProfile, verify_model_identity


class EmbeddingUnavailable(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class OllamaEmbeddingProvider:
    def __init__(self, profile: RetrievalProfile, base_url: str | None = None, timeout: float = 120,
                 transport_factory: Callable[[], httpx.BaseTransport] | None = None):
        self.profile = profile
        self.base_url = (base_url or os.getenv("FOLIO_OLLAMA_URL", "http://127.0.0.1:11434")).rstrip("/")
        self.timeout = timeout
        self.transport_factory = transport_factory

    def _client(self):
        parsed = urlsplit(self.base_url)
        host = parsed.hostname or ""
        try:
            loopback = host.lower() == "localhost" or ip_address(host).is_loopback
        except ValueError:
            loopback = False
        if parsed.scheme != "http" or not loopback or parsed.username or parsed.password:
            raise EmbeddingUnavailable("ollama_endpoint_not_local")
        return httpx.Client(timeout=self.timeout, trust_env=False,
                            transport=self.transport_factory() if self.transport_factory else None)

    def verify(self) -> dict:
        try:
            with self._client() as client:
                tags = client.get(f"{self.base_url}/api/tags").raise_for_status().json()
                model = next((row for row in tags.get("models", []) if row.get("name") == MODEL_NAME), None)
                if model is None:
                    raise EmbeddingUnavailable("embedding_model_missing")
                digest = model.get("digest", "")
                info = client.post(f"{self.base_url}/api/show", json={"model": MODEL_NAME}).raise_for_status().json()
                model_info = info.get("model_info", {})
                dimensions = model_info.get("qwen3.embedding_length")
                if model_info.get("general.architecture") != "qwen3":
                    raise EmbeddingUnavailable("embedding_model_mismatch")
                verify_model_identity(self.profile, digest, dimensions)
                return {"model": MODEL_NAME, "digest": digest, "dimensions": dimensions,
                        "context_tokens": model_info.get("qwen3.context_length")}
        except (httpx.HTTPError, KeyError, TypeError) as error:
            raise EmbeddingUnavailable("embedding_unavailable") from error
        except RetrievalConfigError as error:
            raise EmbeddingUnavailable(error.code) from error

    def embed(self, inputs: list[str], batch_size: int = 16) -> list[tuple[float, ...]]:
        if not inputs or batch_size < 1 or batch_size > 64:
            raise EmbeddingUnavailable("invalid_embedding_batch")
        self.verify()
        vectors = []
        try:
            with self._client() as client:
                for offset in range(0, len(inputs), batch_size):
                    batch = inputs[offset:offset + batch_size]
                    response = client.post(f"{self.base_url}/api/embed", json={
                        "model": MODEL_NAME,
                        "input": batch,
                        "truncate": False,
                        "options": {"num_ctx": 1024},
                    })
                    response.raise_for_status()
                    rows = response.json().get("embeddings")
                    if not isinstance(rows, list) or len(rows) != len(batch):
                        raise EmbeddingUnavailable("embedding_incomplete")
                    for vector in rows:
                        if not isinstance(vector, list) or len(vector) != DIMENSIONS or not all(
                            isinstance(value, (int, float)) and isfinite(value) for value in vector
                        ):
                            raise EmbeddingUnavailable("embedding_dimension_mismatch")
                        vectors.append(tuple(float(value) for value in vector))
        except httpx.TimeoutException as error:
            raise EmbeddingUnavailable("timeout") from error
        except httpx.HTTPStatusError as error:
            raise EmbeddingUnavailable("embedding_input_rejected") from error
        except httpx.HTTPError as error:
            raise EmbeddingUnavailable("embedding_unavailable") from error
        return vectors
