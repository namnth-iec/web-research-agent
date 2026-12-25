"""Đọc hộp thư với IMAP giả: cửa vào của mọi khách mới, một email lỗi không được làm hỏng cả lượt chạy."""

import io
import zipfile
from email.message import EmailMessage

import pytest

from services import email_service, file_reader


def _mail(body="Chào anh", message_id=None, attachments=()):
    msg = EmailMessage()
    msg["From"], msg["Subject"] = "Lan <lan@khach.vn>", "Hợp tác"
    if message_id:
        msg["Message-ID"] = message_id
    msg.set_content(body)
    for name, data in attachments:
        msg.add_attachment(data, maintype="application", subtype="octet-stream", filename=name)
    return msg.as_bytes()


BAD_CHARSET = (b'From: spam@x.com\r\nSubject: x\r\nMessage-ID: <bad@x>\r\nContent-Type: text/plain; charset="x-unknown"\r\n'
               b"Content-Transfer-Encoding: 8bit\r\n\r\nhello \xe1\r\n")


@pytest.fixture
def inbox(monkeypatch):
    mails = {}

    class FakeImap:
        def uid(self, command, uid, *args):
            if command == "SEARCH":
                return "OK", [" ".join(mails).encode()]
            return "OK", [(b"", mails[uid])]

        def logout(self):
            pass

    monkeypatch.setattr(email_service, "_imap", FakeImap)
    return mails


def test_bad_charset_does_not_block_the_inbox(inbox):
    inbox.update({"1": BAD_CHARSET, "2": _mail(message_id="<ok@x>")})
    out = email_service.fetch_new_emails()["emails"]
    assert out[0]["body"].startswith("hello") and out[1]["body"] == "Chào anh"


def test_missing_message_id_gets_a_unique_key(inbox):
    inbox.update({"7": _mail(), "8": _mail()})
    assert [e["message_id"] for e in email_service.fetch_new_emails()["emails"]] == ["<uid-7>", "<uid-8>"]


def _zip(name, data):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, data)
    return buf.getvalue()


def test_attachment_zip_bombs_are_rejected(inbox, monkeypatch):
    inbox["1"] = _mail(attachments=[("ghi_chu.txt", "Báo giá".encode()), ("bom.xlsx", _zip("a.xml", b"0" * 5000)),
                                    ("long.zip", _zip("trong.zip", _zip("a.txt", b"0" * 5000)))])
    monkeypatch.setattr(file_reader, "MAX_UNZIPPED_BYTES", 1000)
    assert email_service.read_attachment("1", "ghi_chu.txt")["content"] == "Báo giá"
    with pytest.raises(ValueError, match="giải nén"):
        email_service.read_attachment("1", "bom.xlsx")
    with pytest.raises(Exception):  # zip lồng nhau: lớp ngoài nhỏ, nhưng không bộ đọc nào được mở tiếp lớp trong
        email_service.read_attachment("1", "long.zip")


def test_missing_mailbox_is_an_error_not_the_inbox(monkeypatch):
    opened = []

    class FakeImap:
        def __init__(self, host): pass
        def login(self, *a): pass
        def logout(self): pass
        def select(self, mailbox): return opened.append(mailbox) or ("NO", [b""])

    monkeypatch.setattr(email_service, "GMAIL_ADDRESS", "a@b.vn")
    monkeypatch.setattr(email_service, "GMAIL_APP_PASSWORD", "x")
    monkeypatch.setattr(email_service, "GMAIL_MAILBOX", "web-research")
    monkeypatch.setattr(email_service.imaplib, "IMAP4_SSL", FakeImap)
    with pytest.raises(RuntimeError, match="web-research"):
        email_service._imap()
    assert opened == ['"web-research"']
