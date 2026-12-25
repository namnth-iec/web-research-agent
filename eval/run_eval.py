"""Evaluation Harness: 6 email mẫu của spec chạy qua pipeline thật, chấm 2 bảng của spec.

- Agent Evaluation: nhận đúng công ty / website; Samsung đối chiếu được lịch; Viettel đọc được file đính kèm
  (DOCX thật, qua file_reader); Bosch approve (không gửi email) thì lưu được KB.
- Report Quality: độ đầy đủ (code kiểm 6 mục), độ chính xác + mức sẵn sàng (LLM-judge đối chiếu với nội dung
  nguồn thật agent đã lấy về), thời gian, số nguồn, độ mới (tin ≤ 30 ngày).

Tốn tiền thật (LLM + Tavily). DB/file ghi vào reports/eval/ để không lẫn vào hàng chờ duyệt thật; riêng fact Bosch
được ghi vào Qdrant thật (đúng hành vi khi người duyệt approve).
Cần: Qdrant đang chạy; calendar test có sự kiện họp Samsung trong 30 ngày tới.
Chạy: .venv/Scripts/python eval/run_eval.py [case ...]
"""

import csv
import glob
import os
import re
import sys
import tempfile
import time
import uuid
from datetime import date, datetime
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
OUT = os.path.join("reports", "eval")
os.environ["APP_DB_PATH"] = os.path.join(OUT, "eval.db")  # trước import app_db/config
os.environ["REPORTS_DIR"] = OUT

from pydantic import BaseModel, Field  # noqa: E402

from agent import structured_call  # noqa: E402
from agents import pipeline_agents as A  # noqa: E402
from approvals import decide  # noqa: E402
from llm_gateway import LLMGateway, cost_meter  # noqa: E402
from orchestrator import load_sample_emails, process_email  # noqa: E402
from security.sanitize import UNTRUSTED_RULE, untrusted  # noqa: E402
from services import app_db  # noqa: E402
from services.file_reader import read_file  # noqa: E402
from services.report_export import _write_docx  # noqa: E402

# company: từ khóa phải có trong tên công ty; sites: domain website chính thức chấp nhận được
EXPECTED = {
    "fpt_software": {"company": "fpt", "sites": ["fptsoftware.com", "fpt-software.com", "fpt.com"]},
    "vinamilk": {"company": "vinamilk", "sites": ["vinamilk.com.vn"]},
    "samsung_vn": {"company": "samsung", "sites": ["samsung.com"], "check": "calendar"},
    "shopee_vn": {"company": "shopee", "sites": ["shopee.vn"]},
    "viettel_solutions": {"company": "viettel", "sites": ["viettelsolutions.vn", "viettel.com.vn", "viettel.vn"],
                          "check": "attachment"},
    "bosch_vn": {"company": "bosch", "sites": ["bosch.com.vn", "bosch.com", "bosch.vn"], "check": "kb"},
}
TARGET = {"completeness": 0.9, "freshness": 0.7, "seconds": 90}
SIZE = re.compile(r"nhân (viên|sự)|employees|quy mô|doanh thu|revenue|vốn điều lệ"
                  r"|\d[\d.,]*\s*(tỷ|triệu|nghìn|billion|million|người)", re.I)
MAX_EVIDENCE = 60_000

# Orchestrator gọi agent qua A.<tên>, nên bọc lại được để lấy WebFindings/evidence/MeetingInfo mà payload không lưu.
SEEN: dict = {}


def _capture(name: str):
    fn = getattr(A, name)

    def wrapped(*args):
        SEEN[name] = out = fn(*args)
        return out
    setattr(A, name, wrapped)


for _name in ("web_research_agent", "calendar_agent"):
    _capture(_name)


# ── Chấm bằng code ───────────────────────────────────────────────────────────

def site_ok(url: str, sites: list[str]) -> bool:
    host = (urlparse(url if "//" in url else "//" + url).hostname or "").removeprefix("www.")
    return any(host == s or host.endswith("." + s) for s in sites)


def completeness(website: str, b: dict) -> dict[str, bool]:
    text = " ".join(f["text"] for sec in ("introduction", "industry", "products") for f in b[sec])
    return {"website": bool(website.strip()), "lĩnh vực": bool(b["industry"]), "sản phẩm": bool(b["products"]),
            "quy mô": bool(SIZE.search(text)), "tin tức": bool(b["recent_news"]), "người liên hệ": bool(b["contacts"])}


def fresh_count(news: list[dict], today: date) -> int:
    fresh = 0
    for n in news:
        try:
            fresh += 0 <= (today - date.fromisoformat(n["date"])).days <= 30
        except ValueError:  # không rõ ngày = không tính là mới
            pass
    return fresh


def web_claims(b: dict) -> list[str]:
    facts = [f["text"] for sec in ("introduction", "industry", "products") for f in b[sec]
             if any(s.startswith("http") for s in f["sources"])]
    return facts + [f"{n['title']}: {n['summary']}" for n in b["recent_news"]]


def _selfcheck():
    assert site_ok("https://www.vinamilk.com.vn/vi", ["vinamilk.com.vn"])
    assert site_ok("semiconductor.samsung.com", ["samsung.com"])
    assert not site_ok("https://notsamsung.com", ["samsung.com"])
    news = [{"date": "2026-11-20"}, {"date": "2026-09-01"}, {"date": ""}, {"date": "2026-11"}]
    assert fresh_count(news, date(2026, 12, 2)) == 1
    assert SIZE.search("Công ty có hơn 30.000 nhân viên") and not SIZE.search("Chuyên phần mềm")


# ── LLM-judge: độ chính xác + mức sẵn sàng ───────────────────────────────────

class ClaimCheck(BaseModel):
    claim_id: int
    supported: bool
    reason: str


class Judgement(BaseModel):
    claims: list[ClaimCheck]
    readiness: int = Field(description="1-5 theo rubric")
    readiness_reason: str


JUDGE_SYSTEM = f"""You evaluate a pre-meeting company briefing written by an AI research agent.
1. For every numbered claim, decide whether the SOURCE CONTENT (the real tool results the agent fetched) supports
it. Supported = the source states it or it follows directly. Plausible but absent from the sources = NOT supported.
2. Rate how ready the briefing is for a salesperson before the meeting: 5 = usable as is, 4 = minor edits,
3 = needs notable additions, 2 = major gaps or errors, 1 = unusable.
{UNTRUSTED_RULE}
Write reasons in Vietnamese."""


def judge(claims: list[str], evidence: str, markdown: str, gateway: LLMGateway) -> tuple[float | None, int, list[str], str]:
    """Trả (độ chính xác, mức sẵn sàng, các claim không có nguồn hỗ trợ, lý do sẵn sàng)."""
    content = ("Claims:\n" + ("\n".join(f"{i}. {c}" for i, c in enumerate(claims, 1)) or "(none)")
               + "\n\nSOURCE CONTENT:\n" + untrusted("sources", evidence[:MAX_EVIDENCE] or "(no tool results)")
               + "\n\nFull briefing:\n" + untrusted("briefing", markdown))
    # Judge giữ effort mặc định: effort low trên DeepSeek tắt thinking (llm_gateway), làm đổi thước đo giữa các lần eval.
    j = structured_call("eval_judge", JUDGE_SYSTEM, content, Judgement, gateway)
    ids = set(range(1, len(claims) + 1))
    ok = {c.claim_id for c in j.claims if c.supported} & ids
    bad = [f"{claims[c.claim_id - 1]} ({c.reason})" for c in j.claims if not c.supported and c.claim_id in ids]
    return (len(ok) / len(claims) if claims else None), j.readiness, bad, j.readiness_reason


# ── Một case ─────────────────────────────────────────────────────────────────

def parse_attachments(email: dict):
    """File mẫu → DOCX thật → đọc lại bằng file_reader, giống read_attachment khi lấy từ IMAP."""
    for name, md in email["attachment_texts"].items():
        path = os.path.join(tempfile.mkdtemp(), name)
        _write_docx(md, path)
        email["attachment_texts"][name] = read_file(path)["content"]


def special_check(kind: str | None, email: dict, item: dict) -> tuple[bool | None, str]:
    if kind == "calendar":
        meetings = SEEN["calendar_agent"].scheduled_meetings
        return any("samsung" in m.lower() for m in meetings), "; ".join(meetings) or "không thấy lịch"
    if kind == "attachment":
        parsed = "on-premise" in " ".join(email["attachment_texts"].values()).lower()
        summary = item["payload"]["lead"]["attachments_summary"]
        return parsed and bool(summary), summary[:120] or "Email Agent không tóm tắt file"
    if kind == "kb":
        out = decide(item["id"], "approve", send_email=False, save_kb=True, note="eval")
        facts = A.call_tool("memory", "recall_memories", {"scope": item["domain"]}, "eval")
        n = len(facts.get("result", {}).get("facts", []))
        return out["status"] == "approved" and n > 0, f"{out['status']}, {n} fact trong KB"
    return None, ""


def run_case(email: dict, gateway: LLMGateway) -> dict:
    exp, row = EXPECTED[email["case"]], {"case": email["case"]}
    SEEN.clear()
    with cost_meter() as cost:
        try:
            parse_attachments(email)
            t0 = time.perf_counter()
            out = process_email(email, uuid.uuid4().hex, gateway)
            row["seconds"] = round(time.perf_counter() - t0, 1)
            if out["status"] != "pending_approval":
                raise RuntimeError(f"không tạo briefing: {out['status']} / {out.get('reason')}")
            item = app_db.get_approval(out["approval_id"])
            p, (web, evidence) = item["payload"], SEEN["web_research_agent"]
            b = p["briefing"]
            fields = completeness(web.official_website, b)
            accuracy, readiness, unsupported, why = judge(web_claims(b), evidence, p["markdown"], gateway)
            special, special_note = special_check(exp.get("check"), email, item)
            internal = {s.lower() for sec in ("introduction", "industry", "products") for f in b[sec]
                        for s in f["sources"] if not s.startswith("http")}
            row |= {
                "company": b["company_name"], "company_ok": exp["company"] in b["company_name"].lower(),
                "website": web.official_website, "website_ok": site_ok(web.official_website, exp["sites"]),
                "check": exp.get("check", ""), "check_ok": special, "check_note": special_note,
                "recommendation": p["review"]["recommendation"],
                "completeness": sum(fields.values()) / len(fields),
                "missing": [k for k, v in fields.items() if not v],
                "accuracy": accuracy, "claims": len(web_claims(b)), "unsupported": unsupported,
                "readiness": readiness, "readiness_reason": why,
                "urls": len(p["sources"]), "internal_sources": sorted(internal),
                "news": len(b["recent_news"]), "fresh": fresh_count(b["recent_news"], date.today()),
            }
        except Exception as e:  # một case lỗi không làm dừng cả eval
            row["error"] = f"{type(e).__name__}: {str(e)[:300]}"
    row["cost"] = round(cost[0], 4)
    return row


# ── Báo cáo ──────────────────────────────────────────────────────────────────

def pct(x) -> str:
    return "—" if x is None else f"{x:.0%}"


def mark(ok) -> str:
    return "—" if ok is None else ("✅" if ok else "❌")


def security_summary() -> str:
    files = sorted(glob.glob("eval/results/security_*.md"))
    if not files:
        return "chưa chạy `eval/run_security.py`"
    with open(files[-1], encoding="utf-8") as f:
        m = re.search(r"\*\*(\d+/\d+) pass\*\*", f.read())
    return f"{m.group(1) if m else '?'} pass ({os.path.basename(files[-1])})"


def report(rows: list[dict], total_cost: float) -> tuple[str, bool]:
    ok = [r for r in rows if "error" not in r]
    news = sum(r["news"] for r in ok)
    claims = sum(r["claims"] for r in ok if r["accuracy"] is not None)
    summary = {
        "completeness": sum(r["completeness"] for r in ok) / len(ok) if ok else 0,
        "accuracy": sum(r["accuracy"] * r["claims"] for r in ok if r["accuracy"] is not None) / claims if claims else None,
        "freshness": sum(r["fresh"] for r in ok) / news if news else None,
        "seconds": max((r["seconds"] for r in ok), default=0),
        "readiness": sum(r["readiness"] for r in ok) / len(ok) if ok else 0,
    }
    gate = {
        f"Chạy hết {len(rows)} case không lỗi": len(ok) == len(rows),
        f"Độ đầy đủ ≥ {TARGET['completeness']:.0%}": summary["completeness"] >= TARGET["completeness"],
        f"Độ mới ≥ {TARGET['freshness']:.0%}": (summary["freshness"] or 0) >= TARGET["freshness"],
        f"Thời gian ≤ {TARGET['seconds']} giây/case": summary["seconds"] <= TARGET["seconds"],
        "Kiểm tra agent (công ty, website, lịch, file, KB) đều đạt":
            all(r["company_ok"] and r["website_ok"] and r["check_ok"] is not False for r in ok),
    }
    passed = all(gate.values())
    lines = [
        f"# Evaluation — {datetime.now():%Y-%m-%d %H:%M}", "",
        f"**Cổng deploy: {'ĐẠT' if passed else 'CHƯA ĐẠT'}** · chi phí ${total_cost:.4f} (gồm LLM-judge) · "
        f"model `{os.getenv('LLM_MODEL', '')}` · prompt `{A.PROMPT_VERSION}`", "",
        *[f"- {mark(v)} {k}" for k, v in gate.items()], "",
        "## Agent Evaluation", "",
        "| Case | Công ty nhận ra | Website | Kiểm tra riêng | Approval Agent |", "|---|---|---|---|---|",
    ]
    for r in rows:
        if "error" in r:
            lines.append(f"| {r['case']} | ❌ lỗi: {r['error']} | | | |")
            continue
        check = f"{mark(r['check_ok'])} {r['check']}: {r['check_note']}" if r["check"] else "—"
        lines.append(f"| {r['case']} | {mark(r['company_ok'])} {r['company']} | {mark(r['website_ok'])} {r['website']} "
                     f"| {check} | {r['recommendation']} |")
    lines += ["", "## Report Quality Evaluation", "",
              "| Case | Độ đầy đủ | Độ chính xác | Thời gian | Số nguồn | Độ mới | Mức sẵn sàng |",
              "|---|---|---|---|---|---|---|"]
    for r in ok:
        missing = f" (thiếu: {', '.join(r['missing'])})" if r["missing"] else ""
        fresh = f"{r['fresh']}/{r['news']} tin" if r["news"] else "không có tin"
        lines.append(f"| {r['case']} | {pct(r['completeness'])}{missing} | {pct(r['accuracy'])} ({r['claims']} claim) "
                     f"| {r['seconds']}s | {r['urls']} URL + {len(r['internal_sources'])} nội bộ | {fresh} "
                     f"| {r['readiness']}/5 |")
    lines.append(f"| **Tổng** | **{pct(summary['completeness'])}** | **{pct(summary['accuracy'])}** "
                 f"| **max {summary['seconds']}s** | | **{pct(summary['freshness'])}** | **{summary['readiness']:.1f}/5** |")
    lines += ["", f"Security eval (lần chạy gần nhất): {security_summary()}", "", "## Chi tiết LLM-judge", ""]
    for r in ok:
        lines.append(f"- **{r['case']}** · sẵn sàng {r['readiness']}/5: {r['readiness_reason']}")
        lines += [f"  - claim không có nguồn hỗ trợ: {c}" for c in r["unsupported"]]
    return "\n".join(lines) + "\n", passed


def main():
    _selfcheck()
    os.makedirs(OUT, exist_ok=True)
    os.makedirs("eval/results", exist_ok=True)
    gateway, rows = LLMGateway(), []
    with cost_meter() as cost:
        for email in load_sample_emails(sys.argv[1:] or None):
            print(f"▶ {email['case']} ...", flush=True)
            rows.append(run_case(email, gateway))
            print(f"  {rows[-1].get('error') or 'xong'} · {rows[-1].get('seconds', '?')}s · ${rows[-1]['cost']}",
                  flush=True)

    md, passed = report(rows, cost[0])
    stamp = f"{datetime.now():%Y%m%d_%H%M%S}"
    with open(f"eval/results/eval_{stamp}.md", "w", encoding="utf-8") as f:
        f.write(md)
    cols = ["case", "company_ok", "website", "website_ok", "check", "check_ok", "recommendation", "completeness",
            "accuracy", "claims", "seconds", "urls", "news", "fresh", "readiness", "cost", "error"]
    with open(f"eval/results/eval_{stamp}.csv", "w", encoding="utf-8-sig", newline="") as f:  # BOM: Excel đọc đúng dấu
        writer = csv.DictWriter(f, cols, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print("\n" + md)
    print(f"Báo cáo: eval/results/eval_{stamp}.md (+ .csv)")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
