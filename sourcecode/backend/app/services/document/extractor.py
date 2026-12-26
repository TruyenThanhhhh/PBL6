"""Trích xuất văn bản đa định dạng (PDF, DOCX, PPTX, Excel, CSV, TXT/MD/Code) và chia chunk đệ quy bảo toàn cấu trúc."""
import csv
import io
import logging
import re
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


def extract_text_from_file(
    file_path: Path,
    file_type: str,
    ocr_report: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Trích xuất text sạch từ file (PDF, DOCX, PPTX, TXT, MD) và giữ metadata số trang/slide.
    """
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
