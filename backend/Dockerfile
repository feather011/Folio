FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH="/app/.venv/bin:$PATH"
COPY pyproject.toml uv.lock ./
ARG PACKAGE_INDEX=https://pypi.org/simple
RUN echo 'uv==0.9.18 --hash=sha256:3332188fd8d96a68e5001409a52156dced910bf1bc41ec3066534cffcd46eb68 --hash=sha256:edf965e9a5c55f74020ac82285eb0dfe7fac4f325ad0a7afc816290269ecfec1 --hash=sha256:b7295e6d505f1fd61c54b1219e3b18e11907396333a9fa61cefe489c08fc7995' > /tmp/uv.txt \
    && pip install --no-cache-dir --index-url "$PACKAGE_INDEX" --require-hashes -r /tmp/uv.txt \
    && uv export --locked --offline --no-dev --no-emit-project -o /tmp/requirements.txt \
    && uv venv .venv \
    && uv pip install --index-url "$PACKAGE_INDEX" --require-hashes --no-cache -r /tmp/requirements.txt
COPY alembic.ini ./
COPY folio ./folio
COPY migrations ./migrations
USER 10001:10001
CMD ["uvicorn", "folio.main:app", "--host", "127.0.0.1", "--port", "8000", "--no-proxy-headers", "--no-access-log"]
