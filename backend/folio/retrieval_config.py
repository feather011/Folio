"""Fixed Retrieval V1 embedding profile and its immutable input fingerprint."""

from dataclasses import dataclass
from hashlib import sha256
import json
import os
import re


PROFILE_KEY = "qwen3-embedding-0.6b:1024:folio-v1"
MODEL_NAME = "qwen3-embedding:0.6b-q8_0"
DIMENSIONS = 1024
DOCUMENT_TEMPLATE_VERSION = "folio-document-v1:page-section-body-nfc"
QUERY_TEMPLATE_VERSION = "folio-query-v1:plain-text"
UNICODE_POLICY = "nfc-model-input;raw-codepoint-source"
CHUNKER_VERSION = "folio-structure-aware-v1"
TOKENIZER_VERSION = "qwen3-embedding-0.6b:fdbdb0320177f59749e02fd66fbdc86082872ef0:def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a"
_DIGEST = re.compile(r"(?:sha256:)?([0-9a-f]{64})\Z")


class RetrievalConfigError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class RetrievalProfile:
    key: str
    model: str
    model_digest: str
    dimensions: int
    document_template_version: str
    query_template_version: str
    unicode_policy: str
    chunker_version: str
    tokenizer_version: str
    config_fingerprint: str


def profile_from_environment(dialect: str, *, environ=None) -> RetrievalProfile:
    """Create the V1 profile only on PostgreSQL and require an immutable digest pin.

    SQLite remains a supported Knowledge Base database but intentionally has no
    Retrieval profile or projection tables.
    """
    if dialect != "postgresql":
        raise RetrievalConfigError("retrieval_unsupported")

    values = os.environ if environ is None else environ
    raw_digest = values.get("FOLIO_RETRIEVAL_MODEL_DIGEST", "").strip()
    match = _DIGEST.fullmatch(raw_digest)
    if not raw_digest:
        raise RetrievalConfigError("model_digest_missing")
    if match is None:
        raise RetrievalConfigError("model_digest_invalid")
    digest = match.group(1)

    contract = {
        "profile_key": PROFILE_KEY,
        "model": MODEL_NAME,
        "model_digest": digest,
        "dimensions": DIMENSIONS,
        "document_template": DOCUMENT_TEMPLATE_VERSION,
        "query_template": QUERY_TEMPLATE_VERSION,
        "unicode_policy": UNICODE_POLICY,
        "chunker": CHUNKER_VERSION,
        "tokenizer": TOKENIZER_VERSION,
    }
    canonical = json.dumps(contract, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    fingerprint = sha256(canonical.encode("utf-8")).hexdigest()
    return RetrievalProfile(
        key=PROFILE_KEY,
        model=MODEL_NAME,
        model_digest=digest,
        dimensions=DIMENSIONS,
        document_template_version=DOCUMENT_TEMPLATE_VERSION,
        query_template_version=QUERY_TEMPLATE_VERSION,
        unicode_policy=UNICODE_POLICY,
        chunker_version=CHUNKER_VERSION,
        tokenizer_version=TOKENIZER_VERSION,
        config_fingerprint=fingerprint,
    )


def verify_model_identity(profile: RetrievalProfile, actual_digest: str, dimensions: int) -> None:
    """Fail closed before indexing if the running Ollama model differs from the pin."""
    match = _DIGEST.fullmatch(actual_digest.strip())
    if match is None or match.group(1) != profile.model_digest:
        raise RetrievalConfigError("model_digest_mismatch")
    if type(dimensions) is not int or dimensions != profile.dimensions:
        raise RetrievalConfigError("model_dimensions_mismatch")
