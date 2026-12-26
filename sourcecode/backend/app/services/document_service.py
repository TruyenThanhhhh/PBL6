"""
Facade tương thích ngược 100% cho `app.services.document_service`.
Toàn bộ logic đã được tách gọn theo trách nhiệm vào gói `app.services.document.*`:
- `app.services.document.common`
- `app.services.document.tabular`
- `app.services.document.pdf_ocr`
- `app.services.document.extractor`
- `app.services.document.indexing`
"""
import httpx

from app.config import UPLOAD_DIR
from app.services.document.extractor import (
    SUPPORTED_TYPES,
    extract_text_from_file,
    recursive_chunk_text,
)
from app.services.document.indexing import (
    _BG_EMBED_LOCK,
    _index_chunk_vectors_in_batches,
    _invalidate_vector_cache_safe,
    _is_mocked_callable,
    _schedule_background_chunk_embeddings,
    build_document_guide,
    process_and_index_document,
    rebuild_document_from_source,
    reindex_document_embeddings,
)
from app.services.document.pdf_ocr import (
    _RAPIDOCR_CHECKED,
    _RAPIDOCR_ENGINE,
    _SUPERSCRIPT_CHAR_MAP,
    _extract_pdf_page_clean_text,
    _extract_pdf_pages_with_ocr_fallback,
    _get_pdf_ocr_page_limit,
    _get_rapidocr_engine,
    _ocr_png_bytes,
    _ocr_via_ollama_vision,
    _resolve_sync_ollama_vision_model,
    _strip_repeated_pdf_headers_footers,
)
from app.services.document.tabular import (
    _NUMERIC_CLEAN_RE,
    _OUTLINE_HEADING_RE,
    _build_csv_analytics_summary,
    _build_document_outline_summary,
    _build_tabular_analytics_summary,
    _extract_docx_blocks,
    _extract_docx_table_lines,
    _fmt_num,
    _try_parse_number,
    _unpivot_side_by_side_blocks,
)
from app.services.embedding_service import embed_texts

__all__ = [
    "httpx",
    "UPLOAD_DIR",
    "embed_texts",
    "SUPPORTED_TYPES",
    "extract_text_from_file",
    "recursive_chunk_text",
    "process_and_index_document",
    "reindex_document_embeddings",
    "rebuild_document_from_source",
    "build_document_guide",
    "_extract_docx_table_lines",
    "_extract_docx_blocks",
    "_NUMERIC_CLEAN_RE",
    "_OUTLINE_HEADING_RE",
    "_try_parse_number",
    "_fmt_num",
    "_build_tabular_analytics_summary",
    "_unpivot_side_by_side_blocks",
    "_build_csv_analytics_summary",
    "_build_document_outline_summary",
    "_RAPIDOCR_ENGINE",
    "_RAPIDOCR_CHECKED",
    "_get_pdf_ocr_page_limit",
    "_get_rapidocr_engine",
    "_resolve_sync_ollama_vision_model",
    "_ocr_via_ollama_vision",
    "_ocr_png_bytes",
    "_SUPERSCRIPT_CHAR_MAP",
    "_extract_pdf_page_clean_text",
    "_extract_pdf_pages_with_ocr_fallback",
    "_strip_repeated_pdf_headers_footers",
    "_BG_EMBED_LOCK",
    "_is_mocked_callable",
    "_invalidate_vector_cache_safe",
    "_index_chunk_vectors_in_batches",
    "_schedule_background_chunk_embeddings",
]
