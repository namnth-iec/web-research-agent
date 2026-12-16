"""Chèn 6 email mẫu (data/sample_emails.json) vào label GMAIL_MAILBOX (tạo nếu chưa có), trạng thái chưa đọc.

Chạy: .venv/Scripts/python scripts/seed_inbox.py [case ...]   (không truyền case = cả 6)
"""

import imaplib
import json
import os
import sys
import tempfile
import time
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import GMAIL_ADDRESS, GMAIL_MAILBOX  # noqa: E402
from services.email_service import _imap  # noqa: E402
from services.report_export import _write_docx  # noqa: E402

SAMPLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "sample_emails.json")


def build_message(sample: dict) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((sample["from_name"], sample["from_email"]))
    msg["To"] = GMAIL_ADDRESS
    msg["Subject"] = sample["subject"]
    msg["Message-ID"] = make_msgid(domain=sample["from_email"].split("@")[1])
    msg.set_content(sample["body"])
    att = sample.get("attachment")
    if att:
        path = os.path.join(tempfile.mkdtemp(), att["filename"])
        _write_docx(att["markdown"], path)
        with open(path, "rb") as f:
            msg.add_attachment(
                f.read(),
                maintype="application",
                subtype="vnd.openxmlformats-officedocument.wordprocessingml.document",
                filename=att["filename"],
            )
    return msg


def main(cases: list[str]):
    with open(SAMPLES, encoding="utf-8") as f:
        samples = [s for s in json.load(f) if not cases or s["case"] in cases]
    conn = _imap(create=True)
    try:
        for s in samples:
            conn.append(f'"{GMAIL_MAILBOX}"', "", imaplib.Time2Internaldate(time.time()), build_message(s).as_bytes())
            print(f"seeded: {s['case']}")
    finally:
        conn.logout()


if __name__ == "__main__":
    main(sys.argv[1:])
