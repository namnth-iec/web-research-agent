"""
File Reader Service - Convert files to Markdown using MarkItDown.
"""

import os
import tempfile
import zipfile
from markitdown import MarkItDown
from markitdown.converters import ZipConverter

# shortcut: chỉ giữ 50.000 ký tự đầu (gửi lại ở mỗi câu hỏi nên tốn token), phần sau agent không thấy; cần đọc hết tài liệu dài thì chia đoạn và tìm đoạn liên quan (RAG).
MAX_CHARS = 50_000
UPLOAD_TYPES = (".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".csv", ".md")
MAX_UNZIPPED_BYTES = 100 * 1024 * 1024


def read_file(file_path: str) -> dict:
    """Read a local file and convert its content to Markdown."""
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"File not found: '{file_path}'")

    if zipfile.is_zipfile(file_path):  # docx/xlsx/pptx là zip: file nhỏ có thể bung ra hàng GB làm cạn RAM
        with zipfile.ZipFile(file_path) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED_BYTES:
                raise ValueError("File giải nén ra quá lớn")

    md = MarkItDown()
    # Bỏ bộ đọc .zip: nó mở tiếp zip lồng bên trong, vượt qua giới hạn kích thước ở trên.
    md._converters = [c for c in md._converters if not isinstance(c.converter, ZipConverter)]
    result = md.convert(file_path)
    text = result.text_content

    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + f"\n\n... [truncated, total {len(text)} chars]"

    return {
        "file_name": os.path.basename(file_path),
        "content": text,
    }


def read_upload(filename: str, data: bytes) -> str:
    """Nội dung chữ của file người dùng tải lên; file gốc chỉ nằm trong thư mục tạm lúc đọc. ValueError = lỗi do file."""
    ext = os.path.splitext(filename)[1].lower()
    if ext not in UPLOAD_TYPES:
        raise ValueError(f"Chưa hỗ trợ loại file này. Các loại đọc được: {', '.join(UPLOAD_TYPES)}")
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "upload" + ext)
        with open(path, "wb") as f:
            f.write(data)
        try:
            text = read_file(path)["content"].strip()
        except ValueError:
            raise
        except Exception as e:
            raise ValueError("Không đọc được file: file hỏng, có mật khẩu hoặc sai định dạng") from e
    if not text:
        raise ValueError("Không thấy chữ trong file. File scan hoặc file ảnh chưa đọc được")
    return text
