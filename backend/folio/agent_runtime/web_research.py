"""Free web providers and a public-only HTML reader for Research Runs.

Search snippets are transient leads. Only SafeHtmlReader output becomes a
verified run-local source, and the reader pins the TCP destination after DNS
validation instead of asking a proxy or a remote extractor to enforce policy.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from email.message import Message
from hashlib import sha256
from html.parser import HTMLParser
import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
from typing import Callable, Protocol
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit
import zlib

import httpx


MAX_QUERY_CHARS = 500
MAX_SEARCH_RESULTS = 5
MAX_DECODED_BYTES = 2 * 1024 * 1024
MAX_EXTRACTED_CHARS = 28_000
# Full HTML extraction stays run-local for exact quote checks, but repeated tool
# returns are copied into every subsequent model request. Keep the model-visible
# excerpt bounded so research cannot consume the entire document-generation budget.
MAX_MODEL_EXCERPT_CHARS = 8_000
WEB_EXCERPT_TRUNCATION_NOTICE = '\n\n[网页正文节选已截断；Citation 只能使用本次返回的原文片段。]'


def model_visible_web_body(text: str) -> str:
    """引用只能使用实际发送给模型的正文部分，不包含截断提示。"""
    if len(text) > MAX_MODEL_EXCERPT_CHARS:
        return text[:MAX_MODEL_EXCERPT_CHARS - len(WEB_EXCERPT_TRUNCATION_NOTICE)]
    return text
MAX_REDIRECTS = 5
_SAFE_SCHEMES = {"http", "https"}
_NOISY_TAGS = {"script", "style", "template", "nav", "footer", "header", "aside", "svg", "noscript", "form"}
_SENSITIVE_QUERY_PATTERNS = (
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]{12,}"),
    re.compile(r"(?i)\b(?:api[_-]?key|access[_-]?token|client[_-]?secret|password|passwd|token|secret)\s*[:=]\s*\S+"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE),
)


class WebProviderUnavailable(Exception):
    """A provider failed without exposing query or response contents."""

    def __init__(self, provider: str, code: str = "unavailable"):
        self.provider = provider
        self.code = code
        super().__init__(f"{provider}:{code}")


class SafeReadRejected(Exception):
    """A web request failed the public HTML policy."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class WebSearchHit:
    provider: str
    title: str
    url: str
    snippet: str


@dataclass(frozen=True)
class ReadableWebPage:
    title: str
    requested_url: str
    final_url: str
    text: str
    fingerprint: str
    fetched_at: float


class SearchProvider(Protocol):
    name: str

    async def search(self, query: str, limit: int) -> list[WebSearchHit]: ...


def normalize_public_query(value: str) -> str:
    """Bound egress to one normalized query; never add private Folio context.

    Obvious credentials and personal contact identifiers are rejected. This is
    a conservative tripwire, not a classifier for arbitrary private prose.
    """
    value = " ".join("".join(c if c.isprintable() else " " for c in value).split())
    if not value:
        raise ValueError("请输入可用于公开搜索的关键词。")
    if any(pattern.search(value) for pattern in _SENSITIVE_QUERY_PATTERNS):
        raise ValueError("搜索词疑似包含凭证或个人信息；请改写为公开主题关键词。")
    return value[:MAX_QUERY_CHARS]


def _safe_result_url(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 2048 or any(ord(c) < 32 for c in value):
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme.lower() not in _SAFE_SCHEMES or not parts.hostname or parts.username or parts.password:
            return None
        if parts.port not in (None, 80, 443):
            return None
        host = parts.hostname.encode("idna").decode("ascii").lower()
        return urlunsplit((parts.scheme.lower(), host if parts.port is None else f"{host}:{parts.port}",
                           parts.path or "/", parts.query, ""))
    except (UnicodeError, ValueError):
        return None


def _provider_hits(provider: str, values: object, limit: int) -> list[WebSearchHit]:
    if not isinstance(values, list):
        raise WebProviderUnavailable(provider, "malformed")
    result: list[WebSearchHit] = []
    seen: set[str] = set()
    for item in values:
        if not isinstance(item, dict):
            continue
        url = _safe_result_url(item.get("url"))
        title = item.get("title")
        snippet = item.get("content") or item.get("text") or item.get("snippet") or item.get("highlights")
        if isinstance(snippet, list):
            snippet = " ".join(str(value) for value in snippet)
        if not url or not isinstance(title, str) or not isinstance(snippet, str):
            continue
        parts = urlsplit(url)
        kept_query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
                      if key.casefold() not in {"ref", "source"} and not key.casefold().startswith("utm_")]
        key = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept_query), "")).casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(WebSearchHit(provider, title[:240], url, snippet[:1200]))
        if len(result) >= min(limit, MAX_SEARCH_RESULTS):
            break
    return result


class TavilyKeylessProvider:
    name = "tavily-keyless"
    endpoint = "https://api.tavily.com/search"

    def __init__(self, client_factory: Callable[[], httpx.AsyncClient] | None = None):
        self.client_factory = client_factory or (lambda: httpx.AsyncClient(
            timeout=httpx.Timeout(10.0, connect=4.0), follow_redirects=False,
        ))
        self.status_codes: list[int] = []

    async def search(self, query: str, limit: int = MAX_SEARCH_RESULTS) -> list[WebSearchHit]:
        query = normalize_public_query(query)
        try:
            async with self.client_factory() as client:
                response = await client.post(self.endpoint, headers={
                    "X-Tavily-Access-Mode": "keyless", "X-Client-Source": "folio",
                }, json={"query": query, "search_depth": "basic", "max_results": min(limit, MAX_SEARCH_RESULTS),
                        "include_answer": False, "include_raw_content": False})
            self.status_codes.append(response.status_code)
            if response.status_code == 429:
                raise WebProviderUnavailable(self.name, "rate_limited")
            if response.status_code >= 500:
                raise WebProviderUnavailable(self.name, "upstream")
            if response.status_code >= 400:
                raise WebProviderUnavailable(self.name, "rejected")
            return _provider_hits(self.name, response.json().get("results"), limit)
        except WebProviderUnavailable:
            raise
        except (httpx.HTTPError, ValueError, AttributeError, TypeError):
            raise WebProviderUnavailable(self.name, "malformed_or_unreachable") from None


def _mcp_json(response: httpx.Response) -> dict:
    content_type = response.headers.get("content-type", "").lower()
    if "text/event-stream" in content_type:
        values = [line[5:].strip() for line in response.text.splitlines() if line.startswith("data:")]
        if not values:
            raise ValueError("MCP event stream had no data.")
        return json.loads(values[-1])
    value = response.json()
    if not isinstance(value, dict):
        raise ValueError("MCP response is not an object.")
    return value


def _exa_text_results(value: str) -> list[dict[str, str]]:
    """Parse the Exa MCP text response as leads, without treating prose as evidence."""
    results: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    section: str | None = None
    for line in value.splitlines():
        if line.startswith("Title:"):
            if current and current.get("url"):
                results.append(current)
            current = {"title": line.partition(":")[2].strip()}
            section = None
        elif current is not None and line.startswith("URL:"):
            current["url"] = line.partition(":")[2].strip()
        elif current is not None and line.startswith("Highlights:"):
            current["content"] = line.partition(":")[2].strip()
            section = "content"
        elif current is not None and section and line.strip():
            current[section] = (current.get(section, "") + " " + line.strip()).strip()
    if current and current.get("url"):
        results.append(current)
    return results


class ExaKeylessMcpProvider:
    name = "exa-keyless-mcp"
    endpoint = "https://mcp.exa.ai/mcp"

    def __init__(self, client_factory: Callable[[], httpx.AsyncClient] | None = None):
        self.client_factory = client_factory or (lambda: httpx.AsyncClient(
            timeout=httpx.Timeout(12.0, connect=5.0), follow_redirects=False,
            headers={"Accept": "application/json, text/event-stream", "Content-Type": "application/json"},
        ))
        self.status_codes: list[int] = []

    async def _post(self, client, payload, session_id=None):
        headers = {"MCP-Protocol-Version": "2025-03-26"}
        if session_id:
            headers["Mcp-Session-Id"] = session_id
        response = await client.post(self.endpoint, headers=headers, json=payload)
        self.status_codes.append(response.status_code)
        if response.status_code == 429:
            raise WebProviderUnavailable(self.name, "rate_limited")
        if response.status_code >= 400:
            raise WebProviderUnavailable(self.name, "rejected" if response.status_code < 500 else "upstream")
        return response

    async def search(self, query: str, limit: int = MAX_SEARCH_RESULTS) -> list[WebSearchHit]:
        query = normalize_public_query(query)
        try:
            async with self.client_factory() as client:
                initialized = await self._post(client, {
                    "jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                                "clientInfo": {"name": "folio", "version": "1"}},
                })
                session_id = initialized.headers.get("Mcp-Session-Id")
                init_result = _mcp_json(initialized).get("result", {})
                if not isinstance(init_result, dict) or not init_result.get("serverInfo"):
                    raise ValueError("MCP initialize response is incomplete.")
                await self._post(client, {"jsonrpc": "2.0", "method": "notifications/initialized"}, session_id)
                tools_response = await self._post(client, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, session_id)
                tools = _mcp_json(tools_response).get("result", {}).get("tools", [])
                search_tool = next((item for item in tools if isinstance(item, dict)
                                    and item.get("name") == "web_search_exa"), None)
                if search_tool is None:
                    raise ValueError("Free Exa search tool is unavailable.")
                properties = search_tool.get("inputSchema", {}).get("properties", {})
                arguments = {"query": query}
                if "numResults" in properties:
                    arguments["numResults"] = min(limit, MAX_SEARCH_RESULTS)
                call = await self._post(client, {
                    "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                    "params": {"name": "web_search_exa", "arguments": arguments},
                }, session_id)
                payload = _mcp_json(call)
                if "error" in payload or payload.get("result", {}).get("isError"):
                    raise WebProviderUnavailable(self.name, "tool_error")
                result = payload.get("result", {})
                data = result.get("structuredContent") if isinstance(result, dict) else None
                if isinstance(data, dict):
                    values = data.get("results") or data.get("items")
                else:
                    values = None
                    for part in result.get("content", []) if isinstance(result, dict) else []:
                        if isinstance(part, dict) and isinstance(part.get("text"), str):
                            try:
                                decoded = json.loads(part["text"])
                            except ValueError:
                                decoded = _exa_text_results(part["text"])
                            if isinstance(decoded, dict):
                                values = decoded.get("results") or decoded.get("items")
                            elif isinstance(decoded, list):
                                values = decoded
                            if values is not None:
                                break
                return _provider_hits(self.name, values, limit)
        except WebProviderUnavailable:
            raise
        except (httpx.HTTPError, ValueError, AttributeError, TypeError, KeyError):
            raise WebProviderUnavailable(self.name, "malformed_or_unreachable") from None


class FreeWebSearch:
    """Tavily keyless first, Exa keyless MCP second; never selects paid modes."""

    def __init__(self, providers: tuple[SearchProvider, ...] | None = None):
        self.providers = providers or (TavilyKeylessProvider(), ExaKeylessMcpProvider())

    async def search(self, query: str, limit: int = MAX_SEARCH_RESULTS) -> tuple[str, list[WebSearchHit]]:
        normalized = normalize_public_query(query)
        failures: list[str] = []
        for provider in self.providers:
            try:
                return provider.name, await provider.search(normalized, limit)
            except WebProviderUnavailable as error:
                failures.append(f"{error.provider}:{error.code}")
        raise WebProviderUnavailable("free-search", ",".join(failures) or "unavailable")


class _PinnedConnection(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, address: str, *, secure: bool, timeout: float, context):
        super().__init__(host, port, timeout=timeout)
        self.address, self.secure, self.context = address, secure, context

    def connect(self):
        sock = socket.create_connection((self.address, self.port), self.timeout)
        try:
            self.sock = self.context.wrap_socket(sock, server_hostname=self.host) if self.secure else sock
        except Exception:
            sock.close()
            raise


class _ReadableText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.body_parts: list[str] = []
        self.article_parts: list[str] = []
        self._skip: list[str] = []
        self._title_depth = 0
        self._body_depth = 0
        self._article_depth = 0

    @staticmethod
    def _tag(tag):
        return tag.lower()

    def handle_starttag(self, tag, attrs):
        tag = self._tag(tag)
        if tag in _NOISY_TAGS:
            self._skip.append(tag)
            return
        if self._skip:
            return
        if tag == "title":
            self._title_depth += 1
        elif tag == "body":
            self._body_depth += 1
        elif tag == "article":
            self._article_depth += 1
        if tag in {"p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4", "blockquote", "section"}:
            self._append("\n")

    def handle_endtag(self, tag):
        tag = self._tag(tag)
        if self._skip:
            if tag == self._skip[-1]:
                self._skip.pop()
            return
        if tag == "title" and self._title_depth:
            self._title_depth -= 1
        elif tag == "body" and self._body_depth:
            self._body_depth -= 1
        elif tag == "article" and self._article_depth:
            self._article_depth -= 1
        if tag in {"p", "li", "tr", "h1", "h2", "h3", "h4", "blockquote", "section"}:
            self._append("\n")

    def handle_data(self, data):
        value = " ".join(data.split())
        if not value:
            return
        if self._title_depth:
            self.title_parts.append(value)
        if not self._skip and self._body_depth:
            self.body_parts.append(value)
            if self._article_depth:
                self.article_parts.append(value)

    def _append(self, value):
        if not self._skip and self._body_depth:
            self.body_parts.append(value)
            if self._article_depth:
                self.article_parts.append(value)


class SafeHtmlReader:
    """Fetch public HTTP(S) HTML with per-hop DNS validation and pinned TCP IP."""

    def __init__(self, *, resolver: Callable[[str], list[str]] | None = None,
                 timeout_seconds: float = 12.0, max_decoded_bytes: int = MAX_DECODED_BYTES,
                 max_redirects: int = MAX_REDIRECTS, ssl_context: ssl.SSLContext | None = None):
        self.resolver = resolver or self._resolve
        self.timeout_seconds = timeout_seconds
        self.max_decoded_bytes = max_decoded_bytes
        self.max_redirects = max_redirects
        self.ssl_context = ssl_context or ssl.create_default_context()

    @staticmethod
    def _resolve(host: str) -> list[str]:
        try:
            return [str(ipaddress.ip_address(host))]
        except ValueError:
            # Local fake-IP DNS can return a synthetic RFC 2544 address. Resolve
            # through authenticated DoH, then independently validate every A/AAAA
            # answer and pin the actual socket to one of those validated addresses.
            # Only the requested hostname leaves Folio; no page or query text does.
            addresses: list[str] = []
            try:
                with httpx.Client(timeout=httpx.Timeout(4.0, connect=2.0),
                                  follow_redirects=False, trust_env=False) as client:
                    for record_type in ("A", "AAAA"):
                        response = client.get("https://cloudflare-dns.com/dns-query",
                            params={"name": host, "type": record_type},
                            headers={"accept": "application/dns-json"})
                        if response.status_code != 200:
                            raise SafeReadRejected("dns_unavailable")
                        payload = response.json()
                        for answer in payload.get("Answer", []):
                            if answer.get("type") in ({1} if record_type == "A" else {28}):
                                addresses.append(str(ipaddress.ip_address(answer["data"])))
                addresses = list(dict.fromkeys(addresses))
                if not addresses or len(addresses) > 16:
                    raise SafeReadRejected("dns_unavailable")
                return addresses
            except SafeReadRejected:
                raise
            except (OSError, httpx.HTTPError, ValueError, KeyError, TypeError):
                raise SafeReadRejected("dns_unavailable") from None

    def _validate(self, value: str) -> tuple[str, str, int, str, list[str]]:
        if not isinstance(value, str) or len(value) > 4096 or any(ord(c) < 32 for c in value) or "\\" in value:
            raise SafeReadRejected("invalid_url")
        try:
            parts = urlsplit(value)
            scheme = parts.scheme.lower()
            if scheme not in _SAFE_SCHEMES or not parts.hostname or parts.username or parts.password:
                raise SafeReadRejected("invalid_url")
            host = parts.hostname
            if "%" in host:
                raise SafeReadRejected("invalid_host")
            host = host.encode("idna").decode("ascii").lower()
            port = parts.port or (443 if scheme == "https" else 80)
            if port != (443 if scheme == "https" else 80):
                raise SafeReadRejected("invalid_port")
            path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~")
            target = path + (f"?{parts.query}" if parts.query else "")
            addresses = self.resolver(host)
            if not addresses:
                raise SafeReadRejected("dns_unavailable")
            parsed = [ipaddress.ip_address(address) for address in addresses]
            # Reject the complete answer set if any address is not globally routable.
            if any(not item.is_global or item.is_multicast or item.is_unspecified or item.is_loopback
                   or item.is_link_local or item.is_private or item.is_reserved for item in parsed):
                raise SafeReadRejected("non_public_address")
            if any(item.version == 6 and item.ipv4_mapped is not None for item in parsed):
                raise SafeReadRejected("mapped_address")
            normalized = urlunsplit((scheme, host, parts.path or "/", parts.query, ""))
            return scheme, host, port, target, [str(item) for item in parsed]
        except SafeReadRejected:
            raise
        except (UnicodeError, ValueError):
            raise SafeReadRejected("invalid_url") from None

    def _request(self, scheme: str, host: str, port: int, target: str, addresses: list[str], deadline: float):
        last_error = None
        for address in addresses:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SafeReadRejected("timeout")
            connection = _PinnedConnection(host, port, address, secure=scheme == "https",
                                           timeout=min(4.0, remaining), context=self.ssl_context)
            try:
                connection.request("GET", target, headers={
                    "User-Agent": "Folio-Research/1.0 (+public-html-reader)",
                    "Accept": "text/html,application/xhtml+xml;q=0.9",
                    "Accept-Encoding": "gzip, deflate",
                    "Connection": "close",
                })
                response = connection.getresponse()
                if response.status in {301, 302, 303, 307, 308}:
                    location = response.getheader("Location")
                    response.read(1024)
                    return response.status, response.getheader("Content-Type", ""), b"", location
                if response.status < 200 or response.status >= 300:
                    response.read(1024)
                    raise SafeReadRejected("http_status")
                content_type = response.getheader("Content-Type", "")
                encoding = (response.getheader("Content-Encoding", "identity") or "identity").lower().strip()
                if encoding not in {"identity", "gzip", "deflate"}:
                    raise SafeReadRejected("unsupported_content_encoding")
                decompressor = (zlib.decompressobj(16 + zlib.MAX_WBITS) if encoding == "gzip"
                                else zlib.decompressobj() if encoding == "deflate" else None)
                output = bytearray()
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise SafeReadRejected("timeout")
                    if connection.sock is not None:
                        connection.sock.settimeout(min(4.0, remaining))
                    chunk = response.read(16 * 1024)
                    if not chunk:
                        break
                    piece = decompressor.decompress(chunk, self.max_decoded_bytes + 1 - len(output)) if decompressor else chunk
                    output.extend(piece)
                    if len(output) > self.max_decoded_bytes:
                        raise SafeReadRejected("response_too_large")
                if decompressor:
                    output.extend(decompressor.flush(self.max_decoded_bytes + 1 - len(output)))
                if len(output) > self.max_decoded_bytes:
                    raise SafeReadRejected("response_too_large")
                return response.status, content_type, bytes(output), None
            except SafeReadRejected:
                raise
            except (OSError, http.client.HTTPException, ssl.SSLError, zlib.error) as error:
                last_error = error
            finally:
                connection.close()
        raise SafeReadRejected("network_unavailable") from last_error

    def _read_sync(self, raw_url: str) -> ReadableWebPage:
        current = raw_url
        started = time.monotonic()
        deadline = started + self.timeout_seconds
        for redirect_count in range(self.max_redirects + 1):
            if time.monotonic() >= deadline:
                raise SafeReadRejected("timeout")
            scheme, host, port, target, addresses = self._validate(current)
            if time.monotonic() >= deadline:
                raise SafeReadRejected("timeout")
            status, content_type, body, location = self._request(
                scheme, host, port, target, addresses, deadline,
            )
            if time.monotonic() >= deadline:
                raise SafeReadRejected("timeout")
            if status in {301, 302, 303, 307, 308}:
                if redirect_count >= self.max_redirects or not location:
                    raise SafeReadRejected("redirect_limit")
                current = urljoin(current, location)
                continue
            metadata = Message()
            metadata["content-type"] = content_type
            mime = metadata.get_content_type().lower()
            if mime not in {"text/html", "application/xhtml+xml"}:
                raise SafeReadRejected("not_html")
            charset = metadata.get_content_charset() or "utf-8"
            try:
                decoded = body.decode(charset, errors="replace")
            except LookupError:
                decoded = body.decode("utf-8", errors="replace")
            parser = _ReadableText()
            parser.feed(decoded)
            title = " ".join(" ".join(parser.title_parts).split())[:240]
            extracted = parser.article_parts if parser.article_parts else parser.body_parts
            text = re.sub(r"\n{3,}", "\n\n", " ".join(extracted)).strip()
            if not text:
                raise SafeReadRejected("empty_html")
            text = text[:MAX_EXTRACTED_CHARS]
            final_url = _safe_result_url(current)
            if not final_url:
                raise SafeReadRejected("invalid_url")
            fingerprint = sha256((title + "\n" + text).encode("utf-8")).hexdigest()
            return ReadableWebPage(title or host, raw_url, final_url, text, fingerprint, time.time())
        raise SafeReadRejected("redirect_limit")

    async def read(self, url: str) -> ReadableWebPage:
        try:
            return await asyncio.wait_for(asyncio.to_thread(self._read_sync, url), timeout=self.timeout_seconds + 1)
        except asyncio.TimeoutError:
            raise SafeReadRejected("timeout") from None
