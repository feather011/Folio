import pytest

from folio.retrieval_config import (
    PROFILE_KEY,
    RetrievalConfigError,
    profile_from_environment,
    verify_model_identity,
)


def test_profile_is_fixed_to_the_approved_model(monkeypatch):
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "a" * 64)
    profile = profile_from_environment("postgresql")

    assert profile.key == PROFILE_KEY
    assert profile.model == "qwen3-embedding:0.6b-q8_0"
    assert profile.dimensions == 1024
    assert profile.model_digest == "a" * 64


@pytest.mark.parametrize("dialect", ["sqlite", "mysql"])
def test_retrieval_configuration_does_not_enable_on_unsupported_database(monkeypatch, dialect):
    monkeypatch.delenv("FOLIO_RETRIEVAL_MODEL_DIGEST", raising=False)
    with pytest.raises(RetrievalConfigError, match="retrieval_unsupported"):
        profile_from_environment(dialect)


def test_missing_or_malformed_model_digest_fails_closed(monkeypatch):
    monkeypatch.delenv("FOLIO_RETRIEVAL_MODEL_DIGEST", raising=False)
    with pytest.raises(RetrievalConfigError, match="model_digest_missing"):
        profile_from_environment("postgresql")

    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "not-a-pinned-digest")
    with pytest.raises(RetrievalConfigError, match="model_digest_invalid"):
        profile_from_environment("postgresql")


def test_fingerprint_is_stable_and_changes_when_input_contract_changes(monkeypatch):
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "b" * 64)
    first = profile_from_environment("postgresql")
    again = profile_from_environment("postgresql")
    assert first.config_fingerprint == again.config_fingerprint

    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", "c" * 64)
    changed_model = profile_from_environment("postgresql")
    assert first.config_fingerprint != changed_model.config_fingerprint


def test_runtime_model_identity_must_match_pinned_digest_and_dimensions(monkeypatch):
    digest = "d" * 64
    monkeypatch.setenv("FOLIO_RETRIEVAL_MODEL_DIGEST", digest)
    profile = profile_from_environment("postgresql")

    verify_model_identity(profile, f"sha256:{digest}", 1024)
    with pytest.raises(RetrievalConfigError, match="model_digest_mismatch"):
        verify_model_identity(profile, "e" * 64, 1024)
    with pytest.raises(RetrievalConfigError, match="model_dimensions_mismatch"):
        verify_model_identity(profile, digest, 768)
