"""
Facade tương thích ngược 100% cho `app.services.study_service`.
Toàn bộ logic đã được tách gọn theo trách nhiệm vào gói `app.services.study.*`:
- `app.services.study.common`
- `app.services.study.context`
- `app.services.study.vocab_parser`
- `app.services.study.summary`
- `app.services.study.quiz`
- `app.services.study.flashcards`
- `app.services.study.artifacts`
"""
import httpx

from app.services.llm_service import check_ollama_status, resolve_available_chat_model
from app.services.study.artifacts import (
    _normalize_mindmap_node,
    generate_ai_mindmap,
    generate_ai_notes,
    generate_ai_plan,
)
from app.services.study.common import (
    _call_ollama_chat,
    _ensure_ollama_chat_model,
    _extract_prose_statements,
    _get_study_runtime_budget,
    _make_citation_from_ref,
    _parse_json_response,
    _pick_distinct_distractors,
    _resolve_question_citation,
    _salvage_json_objects,
)
from app.services.study.context import (
    _GENERIC_FOCUS_TERMS,
    _get_document_context,
    _get_document_context_items,
    _is_generic_focus_prompt,
    _is_low_value_header_chunk,
    _resolve_document_ids,
)
from app.services.study.flashcards import (
    _FC_BACK_KEYS,
    _FC_FRONT_KEYS,
    _FLASHCARD_STYLE_GUIDE,
    _build_prose_grounded_flashcards,
    _build_vocab_grounded_flashcards,
    _extract_and_normalize_llm_flashcards,
    _first_nonempty_str,
    generate_ai_flashcards,
)
from app.services.study.quiz import (
    _build_prose_grounded_questions,
    _build_vocab_grounded_questions,
    _extract_and_normalize_llm_questions,
    _resolve_answer_index,
    _salvage_json_question_dicts,
    generate_ai_quiz,
    stream_ai_quiz,
)
from app.services.study.summary import (
    _prepare_summary_prompts,
    generate_ai_summary,
    stream_ai_summary,
)
from app.services.study.vocab_parser import (
    _HEADER_WORDS,
    _VOCAB_ROW_PATTERN,
    _extract_vocab_entries,
)

__all__ = [
    "httpx",
    "check_ollama_status",
    "resolve_available_chat_model",
    "generate_ai_summary",
    "stream_ai_summary",
    "generate_ai_quiz",
    "stream_ai_quiz",
    "generate_ai_flashcards",
    "generate_ai_mindmap",
    "generate_ai_notes",
    "generate_ai_plan",
    "_prepare_summary_prompts",
    "_get_study_runtime_budget",
    "_get_document_context",
    "_get_document_context_items",
    "_resolve_document_ids",
    "_is_generic_focus_prompt",
    "_is_low_value_header_chunk",
    "_extract_vocab_entries",
    "_parse_json_response",
    "_salvage_json_objects",
    "_salvage_json_question_dicts",
    "_make_citation_from_ref",
    "_resolve_question_citation",
    "_resolve_answer_index",
    "_extract_and_normalize_llm_questions",
    "_build_vocab_grounded_questions",
    "_build_prose_grounded_questions",
    "_extract_prose_statements",
    "_pick_distinct_distractors",
    "_extract_and_normalize_llm_flashcards",
    "_build_vocab_grounded_flashcards",
    "_build_prose_grounded_flashcards",
    "_first_nonempty_str",
    "_normalize_mindmap_node",
    "_ensure_ollama_chat_model",
    "_call_ollama_chat",
    "_GENERIC_FOCUS_TERMS",
    "_HEADER_WORDS",
    "_VOCAB_ROW_PATTERN",
    "_FLASHCARD_STYLE_GUIDE",
    "_FC_FRONT_KEYS",
    "_FC_BACK_KEYS",
]
