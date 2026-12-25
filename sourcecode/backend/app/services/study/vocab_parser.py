"""
Bộ phân tích (parser) bảng từ vựng / thuật ngữ dạng STT | Từ | Cách đọc | Nghĩa.
"""
import re
from typing import Any, Dict, List

_VOCAB_ROW_PATTERN = re.compile(
    r"(?:^|\||\s)(\d{1,4})\s*\|\s*([^|\n]{1,35}?)\s*\|\s*([^|\n]{1,40}?)\s*\|\s*([^|\n]{2,90}?)(?=\s*(?:\|\s*\d{1,4}\s*\||\s+\d{1,4}\s*\||\r?\n|$))"
)

_HEADER_WORDS = {
    "stt",
    "kanji",
    "hiragana",
    "katakana",
    "meaning",
    "nghĩa",
    "nghia",
    "từ vựng",
    "tu vung",
    "cách đọc",
    "cach doc",
    "word",
    "reading",
}


def _extract_vocab_entries(source_refs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Trích xuất các mục từ vựng dạng bảng (STT | Từ | Cách đọc | Nghĩa) từ các đoạn nguồn."""
    entries: List[Dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    for ref in source_refs:
        raw_text = str(ref.get("_raw_text") or ref.get("snippet") or "")
        if not raw_text:
            continue
        for match in _VOCAB_ROW_PATTERN.finditer(raw_text):
            _stt, term_raw, reading_raw, meaning_raw = match.groups()
            term = term_raw.strip().strip("[]")
            reading = reading_raw.strip().strip("[]")
            meaning = meaning_raw.strip().strip("[]")
            if not term or not reading or not meaning:
                continue
            if term.lower() in _HEADER_WORDS or reading.lower() in _HEADER_WORDS or meaning.lower() in _HEADER_WORDS:
                continue
            if re.match(r"^bài\s*\d+", term.lower()):
                continue
            if not re.search(r"[a-zA-ZÀ-ỹ]", meaning):
                continue
            key = (term, reading, meaning.lower())
            if key in seen:
                continue
            seen.add(key)
            entries.append(
                {
                    "term": term,
                    "reading": reading,
                    "meaning": meaning,
                    "ref": ref,
                }
            )
    return entries
