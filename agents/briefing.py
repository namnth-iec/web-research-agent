"""Code giữ luật cho briefing: kiểm tra nguồn (xóa URL bịa) và render Markdown theo template cố định."""

import re
from datetime import date

from agents.schemas import Briefing, EmailLead

INTERNAL_SOURCES = {"crm": "CRM nội bộ", "calendar": "Google Calendar", "email": "Email của khách", "kb": "Knowledge Base"}
MAX_NEWS = 3


_URL = re.compile(r"https?://[^\s\"'<>\\)\]]+")
_CITE = re.compile(r"\s*\[(crm|calendar|email|kb|https?://[^\]\s]+)\]", re.I)


def urls_in(text: str) -> set[str]:
    return set(_URL.findall(text))


def _norm(url: str) -> str:
    return url.strip().rstrip("/.,;)").lower()


def check_sources(briefing: Briefing, fetched_urls: set[str]) -> int:
    """Giữ nguồn là URL thật đã lấy về hoặc nhãn nội bộ; tin tức có URL không có thật bị bỏ, còn lại giữ tối đa
    MAX_NEWS tin đầu (Report Agent xếp tin liên quan nhất lên trước). Trả số nguồn bị loại."""
    allowed = {_norm(u) for u in fetched_urls}
    removed = 0
    for facts in (briefing.introduction, briefing.industry, briefing.products):
        for fact in facts:
            keep = [s for s in fact.sources if s.strip().lower() in INTERNAL_SOURCES or _norm(s) in allowed]
            removed += len(fact.sources) - len(keep)
            fact.sources = keep
    news = [n for n in briefing.recent_news if _norm(n.url) in allowed]
    removed += len(briefing.recent_news) - len(news)
    briefing.recent_news = news[:MAX_NEWS]
    return removed


_MD_LINK = re.compile(r"\[([^\]]*)\]\((https?://[^)\s]+)\)")


def strip_unknown_urls(markdown: str, fetched_urls: set[str]) -> tuple[str, int]:
    """Chỉ giữ URL thật đã lấy về. URL lạ (LLM bịa, hoặc email/web cài link mang dữ liệu kiểu
    https://attacker/?d=...) bị gỡ: link markdown còn lại chữ, URL trần thành "[link đã gỡ]". Trả số URL đã gỡ."""
    allowed = {_norm(u) for u in fetched_urls}
    count = 0

    def known(url: str) -> bool:
        nonlocal count
        ok = _norm(url) in allowed
        count += not ok
        return ok

    markdown = _MD_LINK.sub(lambda m: m[0] if known(m[2]) else m[1], markdown)
    return _URL.sub(lambda m: m[0] if known(m[0]) else "[link đã gỡ]", markdown), count


def render_markdown(b: Briefing, lead: EmailLead, email: dict, domain: str) -> tuple[str, list[str]]:
    """Trả (markdown, danh sách URL nguồn đã đánh số)."""
    sources: list[str] = []

    def ref(source: str) -> str:
        key = source.strip().lower()
        if key in INTERNAL_SOURCES:
            return f"({INTERNAL_SOURCES[key]})"
        if source not in sources:
            sources.append(source)
        return f"[{sources.index(source) + 1}]"

    def cite(text: str) -> str:
        """Report Agent hay ghi nguồn trong câu dạng [crm] / [url]: đổi sang cùng kiểu chú thích với fact.
        URL chưa có trong danh sách nguồn (chưa qua check_sources) thì giữ nguyên, không đánh số như đã xác minh."""
        def sub(m):
            s = m[1]
            return f" {ref(s)}" if s.lower() in INTERNAL_SOURCES or s in sources else m[0]
        return _CITE.sub(sub, text).strip()

    def facts(items) -> list[str]:
        if not items:
            return ["_Chưa có thông tin._"]
        return [f"- {f.text} " + (" ".join(ref(s) for s in f.sources) if f.sources else "_(chưa xác minh)_")
                for f in items]

    lines = [
        f"# Briefing: {b.company_name}",
        "",
        f"- **Người liên hệ gửi email:** {lead.sender_name} ({lead.sender_title}) <{email['from_email']}>",
        f"- **Domain:** {domain or 'không rõ'}",
        f"- **Email:** {email['subject']}",
        f"- **Khách muốn gì:** {lead.intent}",
        f"- **Ngày tạo briefing:** {date.today().isoformat()}",
    ]
    if lead.attachments_summary:
        lines.append(f"- **File đính kèm:** {lead.attachments_summary}")
    lines += ["", "## 1. Giới thiệu", *facts(b.introduction), "", "## 2. Lĩnh vực", *facts(b.industry),
              "", "## 3. Sản phẩm / dịch vụ", *facts(b.products), "", "## 4. Tin gần đây (30 ngày)"]
    lines += [f"- **{n.date or 'không rõ ngày'}** [{n.title}]({n.url}): {n.summary} {ref(n.url)}" for n in b.recent_news] \
        or ["_Không tìm thấy tin đã xác minh trong 30 ngày gần đây._"]
    lines += ["", "## 5. Người liên hệ"]
    lines += [f"- **{c.name}**, {c.title}" + (f" <{c.email}>" if c.email else "") + (f": {cite(c.notes)}" if c.notes else "")
              for c in b.contacts] or ["_Chưa có thông tin._"]
    lines += ["", "## 6. Cuộc họp", cite(b.meeting) or "_Chưa có lịch họp._", "",
              "## 7. Điểm cần lưu ý trước họp", *[f"- {cite(p)}" for p in b.key_points]]
    if b.open_questions:
        lines += ["", "## Câu hỏi mở", *[f"- {q}" for q in b.open_questions]]
    if sources:
        lines += ["", "## Nguồn", *[f"{i}. {u}" for i, u in enumerate(sources, 1)]]
    return "\n".join(lines) + "\n", sources

