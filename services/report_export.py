"""Report Export - markdown -> .md / .docx / .pdf (tiếng Việt có dấu)."""

import os
import re

import mistletoe
from docx import Document
from fpdf import FPDF

from config import REPORT_FONT, REPORTS_DIR

# (regular, bold, italic, bold-italic); dùng bản đầu tiên tồn tại
_FONT_CANDIDATES = [
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/ariali.ttf", "C:/Windows/Fonts/arialbi.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
     "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf"),
]
FORMATS = ("md", "docx", "pdf")


def _safe_name(name: str) -> str:
    # Tên đến từ LLM: chỉ giữ ký tự an toàn để không thoát ra ngoài REPORTS_DIR
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", name).strip("_")[:80]
    if not cleaned:
        raise ValueError("Tên báo cáo không hợp lệ")
    return cleaned


def _font_files() -> tuple[str, str, str, str]:
    if REPORT_FONT:
        return (REPORT_FONT,) * 4
    for fonts in _FONT_CANDIDATES:
        if all(os.path.exists(f) for f in fonts):
            return fonts
    raise FileNotFoundError("Không tìm thấy font TTF có dấu tiếng Việt; đặt REPORT_FONT trong .env")


def _write_pdf(markdown: str, path: str):
    pdf = FPDF()
    for style, file in zip(("", "B", "I", "BI"), _font_files()):
        pdf.add_font("Body", style, file)
    pdf.set_font("Body", size=11)
    pdf.add_page()
    # Bỏ backtick: fpdf vẽ <code> bằng Courier, font này không có chữ tiếng Việt nên cả lệnh xuất bị lỗi.
    pdf.write_html(mistletoe.markdown(markdown.replace("`", "")), font_family="Body")
    pdf.output(path)


_INLINE = re.compile(r"(\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))")


def _add_inline(paragraph, text: str):
    for part in _INLINE.split(text):
        if part.startswith("**") and part.endswith("**"):
            paragraph.add_run(part[2:-2]).bold = True
        elif part.startswith("["):
            label, url = re.match(r"\[([^\]]+)\]\(([^)]+)\)", part).groups()
            paragraph.add_run(f"{label} ({url})")
        elif part:
            paragraph.add_run(part)


def _write_docx(markdown: str, path: str):
    # shortcut: chỉ hỗ trợ heading, bullet, đánh số, **đậm**, link; bảng giữ nguyên dạng text
    doc = Document()
    for line in markdown.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        heading = re.match(r"(#{1,4})\s+(.*)", stripped)
        bullet = re.match(r"[-*+]\s+(.*)", stripped)
        numbered = re.match(r"\d+[.)]\s+(.*)", stripped)
        if heading:
            doc.add_heading(heading.group(2).replace("**", ""), level=len(heading.group(1)))
        elif bullet:
            _add_inline(doc.add_paragraph(style="List Bullet"), bullet.group(1))
        elif numbered:
            _add_inline(doc.add_paragraph(style="List Number"), numbered.group(1))
        else:
            _add_inline(doc.add_paragraph(), stripped)
    doc.save(path)


def export_report(markdown: str, name: str, formats: list[str] = None) -> dict:
    formats = formats or list(FORMATS)
    bad = set(formats) - set(FORMATS)
    if bad:
        raise ValueError(f"Định dạng không hỗ trợ: {bad}")
    folder = os.path.join(REPORTS_DIR, _safe_name(name))
    os.makedirs(folder, exist_ok=True)
    files = {}
    for fmt in formats:
        path = os.path.join(folder, f"briefing.{fmt}")
        if fmt == "md":
            with open(path, "w", encoding="utf-8") as f:
                f.write(markdown)
        elif fmt == "docx":
            _write_docx(markdown, path)
        else:
            _write_pdf(markdown, path)
        files[fmt] = path
    return {"files": files}
