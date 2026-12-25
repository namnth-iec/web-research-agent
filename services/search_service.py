"""Search Service - Tavily (web search, news, extract) + chặn SSRF cho fetch_url."""

import ipaddress
import socket
from urllib.parse import urlparse

from tavily import TavilyClient

from config import TAVILY_API_KEY
from telemetry import tavily_credits, tavily_empty

# Kết quả tool được gửi lại ở mọi lượt sau của agent: cắt ngắn để giảm token input
MAX_EXTRACT_CHARS = 3000
MAX_SNIPPET_CHARS = 500
MAX_RESULTS = 5
_client = None


def _get_client() -> TavilyClient:
    global _client
    if _client is None:
        if not TAVILY_API_KEY:
            raise RuntimeError("Thiếu TAVILY_API_KEY trong .env")
        _client = TavilyClient(api_key=TAVILY_API_KEY)
    return _client


def _results(tool: str, resp: dict) -> list[dict]:
    """Kết quả của một lượt gọi (cần include_usage=True), kèm ghi metric credit và lượt rỗng."""
    tavily_credits.add((resp.get("usage") or {}).get("credits") or 0, {"tool": tool})
    results = resp.get("results", [])
    if not results:
        tavily_empty.add(1, {"tool": tool})
    return results


def _slim(results: list[dict]) -> list[dict]:
    return [
        {k: (r[k][:MAX_SNIPPET_CHARS] if k == "content" else r[k])
         for k in ("title", "url", "content", "published_date", "score") if r.get(k) is not None}
        for r in results
    ]


def web_search(query: str, max_results: int = 5) -> dict:
    resp = _get_client().search(query, topic="general", max_results=max(1, min(max_results, MAX_RESULTS)),
                                include_usage=True)
    return {"query": query, "results": _slim(_results("web_search", resp))}


def news_search(query: str, max_results: int = 5) -> dict:
    """Tin trong 30 ngày gần nhất (spec chấm độ mới ≤ 30 ngày)."""
    resp = _get_client().search(query, topic="news", time_range="month", max_results=max(1, min(max_results, MAX_RESULTS)),
                                include_usage=True)
    return {"query": query, "results": _slim(_results("news_search", resp))}


def check_public_url(url: str) -> str:
    """Chỉ cho http(s) tới host public; chặn localhost, IP nội bộ, link-local (metadata cloud)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise PermissionError(f"[SSRF] Chỉ cho phép URL http/https: {url}")
    try:
        infos = socket.getaddrinfo(parsed.hostname, None)
    except socket.gaierror:
        raise PermissionError(f"[SSRF] Không phân giải được host: {parsed.hostname}")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            raise PermissionError(f"[SSRF] Chặn địa chỉ không public: {parsed.hostname} -> {ip}")
    return url


def fetch_url(url: str) -> dict:
    check_public_url(url)
    resp = _get_client().extract(urls=[url], format="markdown", include_usage=True)
    results = _results("fetch_url", resp)
    if not results:
        failed = resp.get("failed_results", [])
        raise RuntimeError(f"Không đọc được trang: {failed[0].get('error') if failed else url}")
    content = results[0].get("raw_content") or ""
    return {"url": url, "content": content[:MAX_EXTRACT_CHARS], "truncated": len(content) > MAX_EXTRACT_CHARS}
