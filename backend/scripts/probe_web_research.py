"""Opt-in, credential-free RSA-02 provider and public HTML probes.

Run from backend with FOLIO_RSA02_LIVE_PROBES=1. Output contains public
queries, public result titles/URLs, timings and page fingerprints only.
"""

from __future__ import annotations

import asyncio
import argparse
from datetime import datetime, timezone
import json
import os
import time
from pathlib import Path

from folio.agent_runtime.web_research import (
    ExaKeylessMcpProvider,
    FreeWebSearch,
    SafeHtmlReader,
    TavilyKeylessProvider,
)


QUERIES = (
    "OWASP SSRF prevention cheat sheet",
    "PostgreSQL 18 发布说明",
)
PAGE_URL = "https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html"


async def probe_provider(name: str, provider, query: str) -> dict:
    started = time.perf_counter()
    try:
        selected, hits = await FreeWebSearch((provider,)).search(query)
        return {
            "provider": name,
            "query": query,
            "status": "success",
            "http_status_codes": provider.status_codes,
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
            "selected_provider": selected,
            "top_results": [{"title": hit.title, "url": hit.url} for hit in hits[:3]],
        }
    except Exception as error:  # Safe adapter exceptions intentionally omit request/response bodies.
        return {
            "provider": name,
            "query": query,
            "status": "unavailable",
            "http_status_codes": provider.status_codes,
            "code": getattr(error, "code", type(error).__name__),
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
            "top_results": [],
        }


async def main() -> None:
    if os.getenv("FOLIO_RSA02_LIVE_PROBES") != "1":
        raise SystemExit("Set FOLIO_RSA02_LIVE_PROBES=1 to authorize live free-provider requests.")
    results = []
    for query in QUERIES:
        results.append(await probe_provider("tavily-keyless", TavilyKeylessProvider(), query))
        results.append(await probe_provider("exa-keyless-mcp", ExaKeylessMcpProvider(), query))
    started = time.perf_counter()
    try:
        page = await SafeHtmlReader().read(PAGE_URL)
        read_result = {
            "url": page.final_url,
            "status": "success",
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
            "title": page.title,
            "extracted_chars": len(page.text),
            "fingerprint": page.fingerprint,
        }
    except Exception as error:
        read_result = {
            "url": PAGE_URL,
            "status": "unavailable",
            "code": getattr(error, "code", type(error).__name__),
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
        }
    output = json.dumps({
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "providers": results,
        "safe_html_read": read_result,
        "note": "Live probes are a small smoke sample, not a search-quality benchmark.",
    }, ensure_ascii=False, indent=2)
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output + "\n", encoding="utf-8")
    else:
        print(output)


if __name__ == "__main__":
    asyncio.run(main())
