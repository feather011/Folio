"""Check RET-01 dependencies against explicit local, isolated endpoints."""

from argparse import ArgumentParser
from math import isfinite
import json
import os
import re
from urllib.parse import urlsplit

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def probe_postgres(dsn):
    url = make_url(dsn)
    if url.drivername != "postgresql+psycopg" or url.host not in ("127.0.0.1", "::1", "localhost"):
        raise ValueError("Use an isolated local PostgreSQL DSN")
    engine = create_engine(url, hide_parameters=True)
    vector = "[" + ",".join(["1"] + ["0"] * 1023) + "]"
    try:
        with engine.connect() as connection, connection.begin():
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            versions = dict(connection.execute(text(
                "SELECT extname, extversion FROM pg_extension WHERE extname IN ('vector', 'pg_trgm')"
            )).all())
            if set(versions) != {"vector", "pg_trgm"}:
                raise RuntimeError("Install pgvector and pg_trgm in the isolated database first")
            dimensions, distance, similarity = connection.execute(text("""
                SELECT vector_dims(CAST(:value AS vector(1024))),
                       CAST(:value AS vector(1024)) <=> CAST(:value AS vector(1024)),
                       similarity('folio note', 'folio notes')
            """), {"value": vector}).one()
            if dimensions != 1024 or distance != 0 or not 0 < similarity <= 1:
                raise RuntimeError("PostgreSQL extension result differs from the probe contract")
            version = connection.exec_driver_sql("SHOW server_version").scalar_one()
            return {"version": version, "extensions": versions, "vector_dimensions": dimensions,
                    "cosine_distance": distance, "trigram_similarity": similarity}
    finally:
        engine.dispose()


def probe_ollama(url, model, expected_digest):
    endpoint = urlsplit(url)
    if endpoint.scheme != "http" or endpoint.hostname not in ("127.0.0.1", "::1", "localhost"):
        raise ValueError("Use an isolated local Ollama endpoint")
    if not re.fullmatch(r"[0-9a-f]{64}", expected_digest):
        raise ValueError("Provide a pinned 64-hex model digest")
    with httpx.Client(base_url=url, timeout=120, trust_env=False) as client:
        def get(path):
            return client.get(path).raise_for_status().json()

        def embed(inputs):
            return client.post("/api/embed", json={
                "model": model, "input": inputs, "truncate": False, "options": {"num_ctx": 1024},
            })

        tag = next((row for row in get("/api/tags")["models"] if row["name"] == model), None)
        if not tag or tag["digest"].removeprefix("sha256:") != expected_digest:
            raise RuntimeError("Requested Ollama tag does not resolve to the pinned digest")
        info = client.post("/api/show", json={"model": model}).raise_for_status().json()["model_info"]
        if info.get("general.architecture") != "qwen3" or info.get("qwen3.embedding_length") != 1024:
            raise RuntimeError("Unexpected Ollama model architecture or dimension")
        context = info["qwen3.context_length"]
        short = "folio evidence"
        medium = " a" * 699
        batch = embed([short, medium]).raise_for_status().json()
        vectors = batch["embeddings"]
        if len(vectors) != 2 or not all(len(vector) == 1024 and all(map(isfinite, vector)) for vector in vectors):
            raise RuntimeError("Ollama returned an incomplete or incompatible batch")
        measured = embed(medium).raise_for_status().json()["prompt_eval_count"]
        if not 650 <= measured <= 700:
            raise RuntimeError("The synthetic near-limit fixture does not fit the 700-token contract")
        over_limit = embed(" a" * (context + 32))
        detail = over_limit.json().get("error", "").lower()
        if over_limit.status_code != 400 or not any(word in detail for word in ("context", "token", "length")):
            raise RuntimeError("Ollama did not reject input exceeding its model context with truncate=false")
        return {
            "version": get("/api/version")["version"], "model": model, "model_digest": expected_digest,
            "model_context_tokens": context, "request_num_ctx": 1024, "near_app_limit_tokens": measured,
            "batch_size": len(vectors), "output_dimensions": len(vectors[0]),
            "oversize_status": over_limit.status_code, "truncation_enabled": False,
        }


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--postgres", action="store_true", help="Read FOLIO_TEST_POSTGRES_URL")
    parser.add_argument("--ollama-url")
    parser.add_argument("--ollama-model")
    parser.add_argument("--ollama-digest")
    args = parser.parse_args()
    if not args.postgres and not args.ollama_url:
        parser.error("Select at least one probe")
    if args.ollama_url and not (args.ollama_model and args.ollama_digest):
        parser.error("Ollama needs a model name and pinned digest")
    result = {}
    if args.postgres:
        result["postgresql"] = probe_postgres(os.environ["FOLIO_TEST_POSTGRES_URL"])
    if args.ollama_url:
        result["ollama"] = probe_ollama(args.ollama_url, args.ollama_model, args.ollama_digest)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
