import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema


@pytest.fixture(params=["sqlite", "postgresql"])
def database(request, tmp_path):
    if request.param == "sqlite":
        yield f"sqlite:///{(tmp_path / 'folio.sqlite3').as_posix()}"
        return

    dsn = os.getenv("FOLIO_TEST_POSTGRES_URL")
    if not dsn:
        pytest.skip("Set FOLIO_TEST_POSTGRES_URL to enable local PostgreSQL tests")
    assert make_url(dsn).drivername == "postgresql+psycopg"
    engine = create_engine(dsn)
    schema = f"folio_test_{uuid4().hex}"
    with engine.begin() as connection:
        connection.execute(CreateSchema(schema))
    # Keep the isolated test schema first while making public-installed PostgreSQL
    # extensions (pg_trgm and vector) resolvable, as they are in production.
    url = make_url(dsn).update_query_dict({"options": f"-csearch_path={schema},public"})
    try:
        yield url.render_as_string(hide_password=False)
    finally:
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        engine.dispose()
