"""
Gói Study Tools đã được mô-đun hóa theo từng trách nhiệm:
- common.py: Ollama client, JSON parser/salvage, Citation & tiện ích dùng chung
- context.py: Trích xuất & lấy mẫu ngữ cảnh tài liệu (FTS5 + Spanning Sampling)
- vocab_parser.py: Bộ phân tích bảng từ vựng / thuật ngữ
- summary.py: Tóm tắt AI đồng bộ & streaming SSE
- quiz.py: Sinh Quiz trắc nghiệm + fallback bám sát nguồn
- flashcards.py: Sinh Flashcards + fallback bám sát nguồn
- artifacts.py: Sinh Mindmap, Notes và Study Plan
"""
from app.services.study.artifacts import (
    generate_ai_mindmap,
    generate_ai_notes,
    generate_ai_plan,
)
from app.services.study.flashcards import generate_ai_flashcards
from app.services.study.quiz import generate_ai_quiz, stream_ai_quiz
from app.services.study.summary import generate_ai_summary, stream_ai_summary

__all__ = [
    "generate_ai_summary",
    "stream_ai_summary",
    "generate_ai_quiz",
    "stream_ai_quiz",
    "generate_ai_flashcards",
    "generate_ai_mindmap",
    "generate_ai_notes",
    "generate_ai_plan",
]
