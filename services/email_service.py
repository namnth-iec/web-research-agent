"""Email Service - Gmail IMAP (đọc) + SMTP (gửi) bằng App Password."""

import email
import imaplib
import os
import re
import smtplib
import tempfile
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.policy import default as default_policy
from email.utils import parseaddr

import mistletoe

from config import GMAIL_ADDRESS, GMAIL_APP_PASSWORD, GMAIL_MAILBOX, REPORTS_DIR
from services.file_reader import read_file

IMAP_HOST, SMTP_HOST = "imap.gmail.com", "smtp.gmail.com"
MAX_BODY_CHARS = 6000


def _imap(create: bool = False) -> imaplib.IMAP4_SSL:
    if not (GMAIL_ADDRESS and GMAIL_APP_PASSWORD):
        raise RuntimeError("Thiếu GMAIL_ADDRESS / GMAIL_APP_PASSWORD trong .env")
    conn = imaplib.IMAP4_SSL(IMAP_HOST)
    conn.login(GMAIL_ADDRESS, GMAIL_APP_PASSWORD)
    mailbox = f'"{GMAIL_MAILBOX}"'
    if create:
        conn.create(mailbox)  # đã có thì server trả NO, bỏ qua
    if conn.select(mailbox)[0] != "OK":
        conn.logout()
        raise RuntimeError(f"Không mở được mailbox '{GMAIL_MAILBOX}'. Chạy scripts/seed_inbox.py để tạo label")
    return conn


def _fetch_message(conn, uid: str) -> email.message.EmailMessage:
    # BODY.PEEK[] để không tự đánh dấu đã đọc; chỉ mark_processed() mới đặt \Seen
    status, data = conn.uid("FETCH", uid, "(BODY.PEEK[])")
    if status != "OK" or not data or data[0] is None:
        raise KeyError(f"Không tìm thấy email uid={uid}")
    return email.message_from_bytes(data[0][1], policy=default_policy)


def _body_text(msg) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        text = part.get_content()
    except LookupError:  # charset lạ: một email lỗi không được chặn cả hộp thư
        text = part.get_payload(decode=True).decode("utf-8", "replace")
    if part.get_content_type() == "text/html":
        text = re.sub(r"<[^>]+>", " ", text)
    return text.strip()[:MAX_BODY_CHARS]


def fetch_new_emails(since_days: int = 1) -> dict:
    """Email chưa đọc trong `since_days` ngày gần nhất."""
    since = (datetime.now() - timedelta(days=since_days)).strftime("%d-%b-%Y")
    conn = _imap()
    try:
        _, data = conn.uid("SEARCH", None, "UNSEEN", "SINCE", since)
        emails = []
        for uid in data[0].split():
            msg = _fetch_message(conn, uid.decode())
            name, addr = parseaddr(msg.get("From", ""))
            emails.append({
                "uid": uid.decode(),
                "message_id": msg.get("Message-ID") or f"<uid-{uid.decode()}>",  # khóa chống trùng, không được rỗng
                "from_name": name,
                "from_email": addr,
                "from_domain": addr.split("@")[-1].lower() if "@" in addr else "",
                "subject": msg.get("Subject", ""),
                "date": msg.get("Date", ""),
                "body": _body_text(msg),
                "attachments": [p.get_filename() for p in msg.iter_attachments() if p.get_filename()],
            })
        return {"count": len(emails), "emails": emails}
    finally:
        conn.logout()


def read_attachment(uid: str, filename: str) -> dict:
    conn = _imap()
    try:
        msg = _fetch_message(conn, uid)
    finally:
        conn.logout()
    for part in msg.iter_attachments():
        if part.get_filename() == filename:
            suffix = os.path.splitext(filename)[1]
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(part.get_payload(decode=True))
            try:
                return read_file(tmp.name) | {"file_name": filename}
            finally:
                os.unlink(tmp.name)
    raise KeyError(f"Email uid={uid} không có file '{filename}'")


def mark_processed(uid: str):
    """Gọi sau khi pipeline xử lý xong email (không phải tool cho LLM)."""
    conn = _imap()
    try:
        conn.uid("STORE", uid, "+FLAGS", r"(\Seen)")
    finally:
        conn.logout()


def _check_attachment_path(path: str) -> str:
    # Chỉ cho đính kèm file trong REPORTS_DIR: chặn việc gửi .env, credentials.json... ra ngoài
    real = os.path.realpath(path)
    root = os.path.realpath(REPORTS_DIR)
    try:
        inside = os.path.commonpath([real, root]) == root
    except ValueError:  # khác ổ đĩa trên Windows
        inside = False
    if not inside:
        raise PermissionError(f"Chỉ được đính kèm file trong thư mục {REPORTS_DIR}/: {path}")
    if not os.path.isfile(real):
        raise FileNotFoundError(path)
    return real


def send_email(to: str, subject: str, body_markdown: str, attachments: list = None) -> dict:
    if not re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+", to):
        raise ValueError(f"Địa chỉ người nhận không hợp lệ (chỉ 1 địa chỉ): {to}")
    paths = [_check_attachment_path(p) for p in attachments or []]
    if not (GMAIL_ADDRESS and GMAIL_APP_PASSWORD):
        raise RuntimeError("Thiếu GMAIL_ADDRESS / GMAIL_APP_PASSWORD trong .env")

    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = GMAIL_ADDRESS, to, subject
    msg.set_content(body_markdown)
    msg.add_alternative(mistletoe.markdown(body_markdown), subtype="html")
    for p in paths:
        with open(p, "rb") as f:
            msg.add_attachment(f.read(), maintype="application", subtype="octet-stream", filename=os.path.basename(p))
    with smtplib.SMTP_SSL(SMTP_HOST, 465) as smtp:
        smtp.login(GMAIL_ADDRESS, GMAIL_APP_PASSWORD)
        smtp.send_message(msg)
    return {"status": "sent", "to": to, "subject": subject, "attachments": [os.path.basename(p) for p in paths]}
