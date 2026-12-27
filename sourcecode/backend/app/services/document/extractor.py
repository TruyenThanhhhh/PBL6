"""Trích xuất văn bản đa định dạng (PDF, DOCX, PPTX, Excel, CSV, TXT/MD/Code) và chia chunk đệ quy bảo toàn cấu trúc."""
import csv
import io
import logging
import re
import struct
import zipfile
from xml.parsers import expat
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.config import CHUNK_OVERLAP, CHUNK_SIZE
from app.services.document.pdf_ocr import _extract_pdf_pages_with_ocr_fallback
from app.services.document.tabular import (
    _build_csv_analytics_summary,
    _build_tabular_analytics_summary,
    _extract_docx_blocks,
    _extract_docx_table_lines,
    _unpivot_side_by_side_blocks,
)

logger = logging.getLogger(__name__)

SUPPORTED_TYPES = {"pdf", "docx", "pptx", "txt", "md", "py", "json", "csv", "xlsx", "xls"}


MAX_OFFICE_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_OFFICE_ENTRIES = 10_000


def _sanitize_upload_name(name: Optional[str]) -> str:
    """Keep a portable basename, including on Windows."""
    basename = (name or "upload.txt").replace("\\", "/").rsplit("/", 1)[-1]
    basename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", basename).strip(" .")
    if not basename:
        return "upload.txt"
    stem, suffix = Path(basename).stem, Path(basename).suffix
    if re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", stem.split(".")[0]):
        stem = "_" + stem
    # Leave room for the UUID prefix and avoid filesystem component limits.
    if len(suffix.encode("utf-8")) > 20:
        raise ValueError("Tên tệp có phần mở rộng không hợp lệ.")
    while len((stem + suffix).encode("utf-8")) > 180:
        stem = stem[:-1]
    return (stem or "upload") + suffix


def _validate_office_archive(file_path: Path) -> None:
    """Validate ZIP expansion and reject XML DTDs before Office parsers open it."""
    def reject_declaration(*args):
        raise ValueError("Tệp Office chứa khai báo XML không được phép.")

    def xml_parser():
        parser = expat.ParserCreate()
        parser.StartDoctypeDeclHandler = reject_declaration
        parser.EntityDeclHandler = reject_declaration
        parser.ExternalEntityRefHandler = reject_declaration
        return parser

    try:
        # Check the central directory before ZipFile allocates an object per entry.
        with file_path.open("rb") as raw:
            raw.seek(0, 2)
            raw.seek(max(0, raw.tell() - 65557))
            trailer = raw.read()
        end = trailer.rfind(b"PK\x05\x06")
        if end < 0 or len(trailer) - end < 22:
            raise ValueError("Tệp Office ZIP không hợp lệ.")
        _, disk, directory_disk, disk_entries, count, directory_size, _, comment_size = struct.unpack_from(
            "<4s4H2LH", trailer, end
        )
        if count == 0xFFFF or disk_entries == 0xFFFF or directory_size == 0xFFFFFFFF:
            # ZIP64 uses sentinel values in the ordinary end record.
            if end < 20 or trailer[end - 20:end - 16] != b"PK\x06\x07":
                raise ValueError("Tệp Office ZIP64 không hợp lệ.")
            _, locator_disk, offset, disks = struct.unpack_from("<4sLQL", trailer, end - 20)
            if locator_disk or disks != 1:
                raise ValueError("Tệp Office ZIP64 nhiều đĩa không được hỗ trợ.")
            with file_path.open("rb") as raw:
                raw.seek(offset)
                record = raw.read(56)
            if len(record) != 56:
                raise ValueError("Tệp Office ZIP64 không hợp lệ.")
            signature, size, _, _, disk, directory_disk, disk_entries, count, directory_size, _ = struct.unpack(
                "<4sQ2H2L4Q", record
            )
            if signature != b"PK\x06\x06" or size < 44:
                raise ValueError("Tệp Office ZIP64 không hợp lệ.")
        if (disk or directory_disk or disk_entries != count or count > MAX_OFFICE_ENTRIES
                or directory_size > 16 * 1024 * 1024 or len(trailer) - end != 22 + comment_size):
            raise ValueError("Tệp Office vượt giới hạn ZIP hoặc không được hỗ trợ.")
        with zipfile.ZipFile(file_path) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_OFFICE_ENTRIES or sum(e.file_size for e in entries) > MAX_OFFICE_UNCOMPRESSED_BYTES:
                raise ValueError("Tệp Office vượt giới hạn giải nén hoặc số mục.")
            defaults, overrides = {}, {}
            if "[Content_Types].xml" in archive.namelist():
                with archive.open("[Content_Types].xml") as manifest:
                    data = manifest.read(1_000_001)
                if len(data) > 1_000_000:
                    raise ValueError("Metadata Office vượt giới hạn.")
                parser = xml_parser()
                def content_type(tag, attrs):
                    if tag.rsplit(":", 1)[-1] == "Default":
                        defaults[attrs.get("Extension", "").lower()] = attrs.get("ContentType", "").lower()
                    elif tag.rsplit(":", 1)[-1] == "Override":
                        overrides[attrs.get("PartName", "").lstrip("/").lower()] = attrs.get("ContentType", "").lower()
                parser.StartElementHandler = content_type
                parser.Parse(data, True)
            total = 0
            for entry in entries:
                if entry.flag_bits & 1 or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise ValueError("Tệp Office sử dụng kiểu nén không được hỗ trợ.")
                if entry.is_dir():
                    continue
                name = entry.filename.lower().replace("\\", "/")
                content_type = overrides.get(name, defaults.get(name.rsplit(".", 1)[-1], ""))
                declared_xml = content_type in ("application/xml", "text/xml") or (
                    content_type.endswith("+xml") and content_type != "image/svg+xml"
                )
                binary_part = ("/media/" in "/" + name or "/embeddings/" in "/" + name
                               or name.endswith((".svg", ".bin")))
                is_xml = declared_xml or (not binary_part and name.endswith((".xml", ".rels", ".vml")))
                parser = xml_parser() if is_xml else None
                # Embedded objects and SVGs are opaque to the Office text extractor.
                sniff = not is_xml and not binary_part
                with archive.open(entry) as stream:
                    while chunk := stream.read(65536):
                        total += len(chunk)
                        if total > MAX_OFFICE_UNCOMPRESSED_BYTES:
                            raise ValueError("Tệp Office vượt giới hạn giải nén.")
                        # Relationships can point to XML with arbitrary extensions.
                        if sniff:
                            probe = chunk.replace(b"\x00", b"").lstrip(b"\xef\xbb\xbf\xff\xfe \t\r\n")
                            if probe:
                                sniff = False
                                if probe.startswith(b"<"):
                                    parser = xml_parser()
                        if parser is not None:
                            parser.Parse(chunk, False)
                    if parser is not None:
                        parser.Parse(b"", True)
    except (zipfile.BadZipFile, expat.ExpatError, OSError, RuntimeError, OverflowError, struct.error) as exc:
        raise ValueError("Tệp Office ZIP/XML không hợp lệ.") from exc


def extract_text_from_file(
    file_path: Path,
    file_type: str,
    ocr_report: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Trích xuất text sạch từ file (PDF, DOCX, PPTX, TXT, MD) và giữ metadata số trang/slide.
    """
    if file_type in {"docx", "pptx", "xlsx"}:
        _validate_office_archive(file_path)
    results = []

    if file_type == "pdf":
        try:
            try:
                import pymupdf  # type: ignore

                doc = pymupdf.open(str(file_path))
                try:
                    results.extend(_extract_pdf_pages_with_ocr_fallback(doc, ocr_report=ocr_report))
                finally:
                    doc.close()
            except ImportError:
                import pypdf

                reader = pypdf.PdfReader(str(file_path))
                for i, page in enumerate(reader.pages):
                    extracted = page.extract_text() or ""
                    if extracted.strip():
                        results.append({"page": i + 1, "text": extracted})
        except ValueError:
            raise
        except Exception as e:
            logger.exception("PDF extraction failed")
            raise ValueError("Không thể trích xuất nội dung PDF") from e

    elif file_type == "docx":
        try:
            import docx
            doc = docx.Document(str(file_path))
            blocks = _extract_docx_blocks(doc)
            full_text = "\n\n".join(blocks)
            if not full_text.strip():
                para_text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
                table_lines: List[str] = []
                for tbl in getattr(doc, "tables", ()):
                    table_lines.extend(_extract_docx_table_lines(tbl))
                full_text = "\n\n".join(
                    part for part in (para_text, "\n".join(table_lines)) if part.strip()
                )
            if full_text.strip():
                results.append({"page": 1, "text": full_text})
        except Exception as e:
            logger.exception("DOCX extraction failed")
            raise ValueError("Không thể trích xuất nội dung DOCX") from e

    elif file_type == "pptx":
        try:
            from pptx import Presentation
            prs = Presentation(str(file_path))
            for i, slide in enumerate(prs.slides):
                slide_texts = []
                for shape in slide.shapes:
                    if hasattr(shape, "text") and shape.text.strip():
                        slide_texts.append(shape.text.strip())
                if slide_texts:
                    results.append({"page": i + 1, "text": "\n".join(slide_texts)})
        except Exception as e:
            logger.exception("PPTX extraction failed")
            raise ValueError("Không thể trích xuất nội dung PPTX") from e

    elif file_type in ["xlsx", "xls"]:
        try:
            if file_type == "xlsx":
                import openpyxl
                wb = openpyxl.load_workbook(str(file_path), data_only=True, read_only=True)
                try:
                    for sheet_idx, sheet_name in enumerate(wb.sheetnames):
                        ws = wb[sheet_name]
                        raw_rows: List[List[str]] = []
                        lines = []
                        for row in ws.iter_rows(values_only=True):
                            row_vals = ["" if c is None else str(c).strip() for c in row]
                            if any(v != "" for v in row_vals):
                                raw_rows.append(row_vals)
                                cells = [v for v in row_vals if v != ""]
                                lines.append(" | ".join(cells))
                        if lines:
                            unpivoted = _unpivot_side_by_side_blocks(raw_rows)
                            if unpivoted:
                                sheet_text = f"Sheet: {sheet_name}\n{unpivoted}"
                            else:
                                summary_header = _build_tabular_analytics_summary(
                                    raw_rows, title=f"Sheet: {sheet_name}"
                                )
                                body = "\n".join(lines)
                                sheet_text = (
                                    f"{summary_header}\n\nSheet: {sheet_name}\n{body}"
                                    if summary_header
                                    else f"Sheet: {sheet_name}\n{body}"
                                )
                            results.append({"page": sheet_idx + 1, "text": sheet_text})
                finally:
                    wb.close()
            else:
                import pandas as pd
                excel_file = pd.ExcelFile(str(file_path))
                for sheet_idx, sheet_name in enumerate(excel_file.sheet_names):
                    df = pd.read_excel(excel_file, sheet_name=sheet_name)
                    df_clean = df.dropna(how="all")
                    if not df_clean.empty:
                        raw_rows = [
                            [str(col).strip() for col in df_clean.columns],
                            *[
                                ["" if pd.isna(v) else str(v).strip() for v in row]
                                for row in df_clean.to_numpy().tolist()
                            ],
                        ]
                        summary_header = _build_tabular_analytics_summary(
                            raw_rows, title=f"Sheet: {sheet_name}"
                        )
                        text = df_clean.to_string(index=False)
                        sheet_text = (
                            f"{summary_header}\n\nSheet: {sheet_name}\n{text}"
                            if summary_header
                            else f"Sheet: {sheet_name}\n{text}"
                        )
                        results.append({"page": sheet_idx + 1, "text": sheet_text})
        except Exception as e:
            logger.exception("Excel extraction failed")
            raise ValueError(f"Không thể trích xuất nội dung tệp Excel: {e}") from e

    elif file_type in ["txt", "md", "py", "json", "csv"]:
        try:
            try:
                with open(file_path, "r", encoding="utf-8-sig") as f:
                    content = f.read()
            except UnicodeDecodeError:
                with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
            if content.strip():
                if file_type == "csv":
                    csv_summary = _build_csv_analytics_summary(content, file_path.name)
                    if csv_summary:
                        content = f"{csv_summary}\n\n{content}"
                results.append({"page": 1, "text": content})
        except Exception as e:
            logger.exception("Text extraction failed")
            raise ValueError("Không thể đọc tệp văn bản") from e

    return results


def recursive_chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> List[str]:
    """
    Phân đoạn ngữ cảnh tự nhiên (Semantic & Markdown-aware Chunking):
    1. Bảo toàn nguyên vẹn Bảng biểu (| ... |) và Khối Code (``` ... ```), không xẻ đôi giữa chừng.
    2. Cắt theo ranh giới đoạn văn tự nhiên và tiêu đề phân cấp (#, ##, Bài, Chương).
    3. Đính kèm siêu dữ liệu cấu trúc (Structural Breadcrumb) [Chương/Bài] vào đầu các chunk tiếp nối
       để tăng cường độ chính xác tìm kiếm của BM25 và Vector BGE-M3.
    """
    text = re.sub(r'\r\n', '\n', text)
    if not text.strip():
        return []
    soft_max = int(chunk_size * 1.35)
    if len(text) <= soft_max:
        return [text.strip()]

    lines = text.split('\n')
    blocks: List[Tuple[str, str]] = []
    current_block: List[str] = []
    current_type: Optional[str] = None

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # 1. Khối mã lệnh Fenced Code Block
        if stripped.startswith('```'):
            if current_block:
                blocks.append((current_type or 'paragraph', '\n'.join(current_block)))
                current_block = []
                current_type = None
            code_lines = [line]
            i += 1
            while i < len(lines):
                code_lines.append(lines[i])
                if lines[i].strip().startswith('```'):
                    break
                i += 1
            blocks.append(('code', '\n'.join(code_lines)))
            i += 1
            continue

        # 2. Khối bảng biểu Markdown Table
        if stripped.startswith('|') and stripped.endswith('|'):
            if current_type != 'table' and current_block:
                blocks.append((current_type or 'paragraph', '\n'.join(current_block)))
                current_block = []
            current_type = 'table'
            current_block.append(line)
            i += 1
            continue
        elif current_type == 'table':
            blocks.append(('table', '\n'.join(current_block)))
            current_block = []
            current_type = None

        # 3. Tiêu đề phân cấp (Header & Section titles - hỗ trợ sách toán, giáo trình, văn bản pháp luật)
        is_heading = bool(
            re.match(r'^#{1,6}\s+', stripped) or
            re.match(
                r'^(?:chương|bài|phần|mục|vấn\s*đề|chuyên\s*đề|điều|khoản|lab|chapter|section)\s+(?:[IVXLCDM]{1,6}|\d{1,3})[:.]?',
                stripped,
                re.IGNORECASE,
            ) or
            re.match(r'^\d{1,2}\.\s+[A-ZÀ-Ỹ0-9][A-ZÀ-Ỹ0-9\s,–\-()]{3,}$', stripped)
        )
        if is_heading:
            if current_block:
                blocks.append((current_type or 'paragraph', '\n'.join(current_block)))
                current_block = []
            blocks.append(('heading', stripped))
            current_type = None
            i += 1
            continue

        # 4. Ngắt dòng đoạn văn (\n\n)
        if not stripped:
            if current_block:
                blocks.append((current_type or 'paragraph', '\n'.join(current_block)))
                current_block = []
                current_type = None
            i += 1
            continue

        current_type = current_type or 'paragraph'
        current_block.append(line)
        i += 1

    if current_block:
        blocks.append((current_type or 'paragraph', '\n'.join(current_block)))

    chunks: List[str] = []
    current_chunk: List[str] = []
    current_len = 0
    active_heading = ''

    for b_type, b_text in blocks:
        if b_type == 'heading':
            # Xả sạch chunk của mục trước bằng active_heading CŨ trước khi chuyển sang tiêu đề mới
            if current_chunk:
                c_content = '\n\n'.join(current_chunk).strip()
                if active_heading and not c_content.startswith(f'[{active_heading}]') and not c_content.startswith(f'# {active_heading}'):
                    c_content = f'[{active_heading}]\n{c_content}'
                if c_content:
                    chunks.append(c_content)
                current_chunk = []
                current_len = 0
            active_heading = re.sub(r'^#{1,6}\s*', '', b_text).strip()
            current_chunk = [b_text]
            current_len = len(b_text)
            continue

        b_len = len(b_text)

        # Xử lý khối đơn lẻ có độ dài vượt quá chunk_size (ví dụ đoạn văn quá dài hoặc bảng khổng lồ)
        if b_len > chunk_size:
            if current_chunk:
                if current_len <= 320:
                    b_text = '\n\n'.join([*current_chunk, b_text]).strip()
                    b_len = len(b_text)
                else:
                    c_content = '\n\n'.join(current_chunk).strip()
                    if active_heading and not c_content.startswith(f'[{active_heading}]') and not c_content.startswith(f'# {active_heading}'):
                        c_content = f'[{active_heading}]\n{c_content}'
                    if c_content:
                        chunks.append(c_content)
                current_chunk = []
                current_len = 0

            sub_start = 0
            while sub_start < b_len:
                if b_len - sub_start <= soft_max:
                    piece = b_text[sub_start:].strip()
                    if piece:
                        chunks.append(piece)
                    break
                sub_end = sub_start + chunk_size
                cut = b_text.rfind('\n', sub_start + chunk_size // 2, sub_end)
                if cut == -1:
                    cut = b_text.rfind('. ', sub_start + chunk_size // 2, sub_end)
                if cut == -1:
                    cut = sub_end
                else:
                    cut += 1
                piece = b_text[sub_start:cut].strip()
                if piece:
                    chunks.append(piece)
                sub_start = cut - overlap if cut - overlap > sub_start else cut
            continue

        if current_len + b_len + 2 > chunk_size and current_chunk:
            c_content = '\n\n'.join(current_chunk).strip()
            if active_heading and not c_content.startswith(f'[{active_heading}]') and not c_content.startswith(f'# {active_heading}'):
                c_content = f'[{active_heading}]\n{c_content}'
            if c_content:
                chunks.append(c_content)

            # Giữ block cuối cho độ gối đầu overlap nếu hợp lý
            last_block = current_chunk[-1]
            if overlap > 0 and len(last_block) <= overlap:
                current_chunk = [last_block, b_text]
                current_len = len(last_block) + b_len + 2
            else:
                current_chunk = [b_text]
                current_len = b_len
        else:
            current_chunk.append(b_text)
            current_len += b_len + 2

    if current_chunk:
        c_content = '\n\n'.join(current_chunk).strip()
        if active_heading and not c_content.startswith(f'[{active_heading}]') and not c_content.startswith(f'# {active_heading}'):
            c_content = f'[{active_heading}]\n{c_content}'
        if c_content:
            chunks.append(c_content)

    return chunks
