"""Command-line entry point for the independent Retrieval V1 worker."""

from argparse import ArgumentParser
from os import getenv

from .knowledge import build_engine
from .retrieval_config import profile_from_environment
from .retrieval_tokenizer import load_tokenizer
from .retrieval_worker import RetrievalWorker


def main() -> None:
    parser = ArgumentParser(description="Run the Folio Retrieval V1 PostgreSQL worker")
    parser.add_argument("--worker-id", default=getenv("FOLIO_RETRIEVAL_WORKER_ID", "folio-retrieval-1"))
    parser.add_argument("--poll-seconds", type=float, default=1.0)
    args = parser.parse_args()
    database_url = getenv("FOLIO_DATABASE_URL")
    if not database_url:
        parser.error("FOLIO_DATABASE_URL must point to the PostgreSQL business database")
    engine = build_engine(database_url)
    try:
        profile_from_environment("postgresql")
        load_tokenizer()
        RetrievalWorker(engine, worker_id=args.worker_id).run_forever(args.poll_seconds)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
