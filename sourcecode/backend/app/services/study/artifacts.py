"""
Service sinh các học liệu bổ trợ AI: Sơ đồ tư duy (Mindmap), Ghi chú học tập (Notes) và Lộ trình học tập (Study Plan).
"""
import logging
from datetime import date, timedelta
from typing import Any, Dict, List, Optional
from uuid import uuid4

from app.config import DEFAULT_LLM_MODEL
from app.services.study.common import (
    _call_ollama_chat,
    _ensure_ollama_chat_model,
    _parse_json_response,
    _resolve_facade_attr,
)
from app.services.study.context import _get_document_context

logger = logging.getLogger(__name__)


def _normalize_mindmap_node(node: Any, depth: int, max_depth: int) -> Optional[Dict[str, Any]]:
    """Chuẩn hoá node mindmap do AI trả về về cấu trúc an toàn cho frontend."""
    if not isinstance(node, dict):
        return None
    label = str(node.get("label") or node.get("name") or node.get("title") or "").strip()
    if not label:
        return None

    normalized: Dict[str, Any] = {
        "id": f"ai-mm-{uuid4().hex[:8]}",
        "label": label[:160],
    }
    detail = node.get("detail") or node.get("description")
    if detail:
        normalized["detail"] = str(detail).strip()[:400]

    if depth < max_depth:
        children = node.get("children") or node.get("nodes") or []
        if isinstance(children, list):
            normalized_children = []
            for child in children[:6]:
                normalized_child = _normalize_mindmap_node(child, depth + 1, max_depth)
                if normalized_child:
                    normalized_children.append(normalized_child)
            if normalized_children:
                normalized["children"] = normalized_children

    return normalized


async def generate_ai_mindmap(
    workspace_id: str,
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
    focus_prompt: Optional[str] = None,
    max_depth: int = 3,
    model: str = DEFAULT_LLM_MODEL,
) -> Dict[str, Any]:
    """
    Sinh sơ đồ tư duy (Mindmap) phân cấp bằng AI từ nội dung tài liệu.
    """
    context = _get_document_context(
        workspace_id,
        document_id,
        document_ids,
        max_chunks=16,
        max_chars=8000,
        focus_prompt=focus_prompt,
    )
    if not context:
        return {
            "root": None,
            "error": "Chưa tìm thấy nội dung văn bản từ tài liệu được chọn.",
            "is_mock": False,
        }

    ensure_fn = _resolve_facade_attr("_ensure_ollama_chat_model", _ensure_ollama_chat_model)
    chosen_model, model_error = await ensure_fn(model)
    if model_error or not chosen_model:
        return {
            "root": None,
            "error": model_error or "Ollama chưa được khởi động.",
            "is_mock": True,
        }

    depth_limit = min(max(max_depth, 2), 4)
    system_prompt = (
        "Bạn là chuyên gia thiết kế sơ đồ tư duy học tập. Hãy đọc hiểu tài liệu nguồn và xây dựng "
        "một cây Mindmap phân cấp bằng tiếng Việt, phản ánh logic cấu trúc khái niệm của tài liệu.\n\n"
        "BẠN PHẢI TRẢ VỀ DUY NHẤT MỘT JSON OBJECT CÓ DẠNG:\n"
        "{\n"
        '  "label": "Chủ đề gốc ngắn gọn",\n'
        '  "detail": "Mô tả 1 câu về chủ đề gốc",\n'
        '  "children": [\n'
        '    {"label": "Nhánh chính", "detail": "Giải thích ngắn", "children": [\n'
        '      {"label": "Nhánh con", "detail": "Giải thích ngắn"}\n'
        "    ]}\n"
        "  ]\n"
        "}\n"
        f"LƯU Ý: Tối đa {depth_limit} tầng và mỗi node tối đa 6 nhánh con. Không thêm markdown hay giải thích ngoài JSON."
    )
    user_prompt = f"TÀI LIỆU NGUỒN:\n{context}\n\n"
    if focus_prompt and focus_prompt.strip():
        user_prompt += f"TRỌNG TÂM YÊU CẦU: {focus_prompt.strip()}\n\n"
    user_prompt += "Hãy tạo cây Mindmap dạng JSON object theo đúng cấu trúc:"

    call_fn = _resolve_facade_attr("_call_ollama_chat", _call_ollama_chat)
    try:
        raw_res = await call_fn(system_prompt, user_prompt, model=chosen_model, json_mode=True)
        data = _parse_json_response(raw_res)
        root = _normalize_mindmap_node(data, depth=0, max_depth=depth_limit)
        if not root:
            raise ValueError("AI không trả về cấu trúc Mindmap hợp lệ")
        return {"root": root, "is_mock": False}
    except Exception as exc:
        logger.exception("Lỗi khi sinh Mindmap bằng AI: %s", exc)
        return {
            "root": None,
            "error": f"Không thể sinh Mindmap: {str(exc)}",
            "is_mock": True,
        }


async def generate_ai_notes(
    workspace_id: str,
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
    focus_prompt: Optional[str] = None,
    model: str = DEFAULT_LLM_MODEL,
) -> Dict[str, Any]:
    """
    Sinh ghi chú học tập có cấu trúc Markdown bằng AI từ tài liệu.
    """
    context = _get_document_context(
        workspace_id,
        document_id,
        document_ids,
        max_chunks=16,
        max_chars=8000,
        focus_prompt=focus_prompt,
    )
    if not context:
        return {
            "title": "Ghi chú học tập",
            "markdown": "Chưa tìm thấy nội dung văn bản từ tài liệu được chọn.",
            "error": "Chưa có nội dung tài liệu để tạo ghi chú.",
            "is_mock": False,
        }

    ensure_fn = _resolve_facade_attr("_ensure_ollama_chat_model", _ensure_ollama_chat_model)
    chosen_model, model_error = await ensure_fn(model)
    if model_error or not chosen_model:
        return {
            "title": "Ghi chú học tập",
            "markdown": "",
            "error": model_error or "Ollama chưa được khởi động.",
            "is_mock": True,
        }

    system_prompt = (
        "Bạn là Trợ lý Học tập AI. Hãy đọc hiểu tài liệu nguồn và soạn một bản GHI CHÚ HỌC TẬP "
        "có cấu trúc rõ ràng bằng Markdown tiếng Việt, giúp sinh viên ôn tập nhanh.\n\n"
        "CẤU TRÚC GHI CHÚ:\n"
        "# Ghi chú: <Tên chủ đề>\n"
        "## 1. Tổng quan ngắn gọn\n"
        "## 2. Thuật ngữ & định nghĩa quan trọng (bảng hoặc gạch đầu dòng)\n"
        "## 3. Các ý chính cần nhớ (phân tích bản chất, không chép nguyên văn)\n"
        "## 4. Câu hỏi tự ôn tập (3-5 câu)\n"
        "## 5. Liên hệ & ứng dụng thực tiễn"
    )
    user_prompt = f"TÀI LIỆU NGUỒN:\n{context}\n\n"
    if focus_prompt and focus_prompt.strip():
        user_prompt += f"TRỌNG TÂM YÊU CẦU: {focus_prompt.strip()}\n\n"
    user_prompt += "Hãy soạn ghi chú học tập theo đúng cấu trúc trên:"

    call_fn = _resolve_facade_attr("_call_ollama_chat", _call_ollama_chat)
    try:
        markdown_res = await call_fn(system_prompt, user_prompt, model=chosen_model)
        return {
            "title": "Ghi chú AI · " + (focus_prompt[:40] + "..." if focus_prompt else "Tài liệu học tập"),
            "markdown": markdown_res,
            "is_mock": False,
        }
    except Exception as exc:
        logger.exception("Lỗi khi sinh ghi chú bằng AI: %s", exc)
        return {
            "title": "Ghi chú học tập",
            "markdown": "",
            "error": f"Không thể sinh ghi chú: {str(exc)}",
            "is_mock": True,
        }


async def generate_ai_plan(
    workspace_id: str,
    document_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
    start_date: Optional[str] = None,
    day_span: int = 7,
    focus_prompt: Optional[str] = None,
    model: str = DEFAULT_LLM_MODEL,
) -> Dict[str, Any]:
    """
    Sinh lộ trình học tập (danh sách nhiệm vụ kèm hạn hoàn thành) bằng AI từ tài liệu.
    """
    context = _get_document_context(
        workspace_id,
        document_id,
        document_ids,
        max_chunks=14,
        max_chars=7000,
        focus_prompt=focus_prompt,
    )
    if not context:
        return {
            "tasks": [],
            "error": "Chưa có nội dung tài liệu để tạo lộ trình học tập.",
            "is_mock": False,
        }

    ensure_fn = _resolve_facade_attr("_ensure_ollama_chat_model", _ensure_ollama_chat_model)
    chosen_model, model_error = await ensure_fn(model)
    if model_error or not chosen_model:
        return {
            "tasks": [],
            "error": model_error or "Ollama chưa được khởi động.",
            "is_mock": True,
        }

    try:
        base_date = date.fromisoformat(start_date) if start_date else date.today()
    except ValueError:
        base_date = date.today()
    span = min(max(day_span, 1), 30)

    system_prompt = (
        "Bạn là Chuyên gia Thiết kế Lộ trình Học tập. Hãy đọc hiểu tài liệu và lập kế hoạch học tập "
        "thực tế bằng tiếng Việt gồm 5-8 nhiệm vụ, sắp xếp theo thứ tự ưu tiên và phân bổ đều thời gian.\n\n"
        "BẠN PHẢI TRẢ VỀ DUY NHẤT MỘT JSON OBJECT CÓ DẠNG:\n"
        "{\n"
        '  "tasks": [\n'
        '    {"title": "Nhiệm vụ cụ thể, bắt đầu bằng động từ", "due_offset_days": 1, '
        '"detail": "Cách thực hiện hoặc tiêu chí hoàn thành ngắn gọn"}\n'
        "  ]\n"
        "}\n"
        f"LƯU Ý: due_offset_days là số nguyên từ 0 đến {span} (số ngày kể từ ngày bắt đầu). "
        "Không thêm markdown hay giải thích ngoài JSON."
    )
    user_prompt = f"TÀI LIỆU NGUỒN:\n{context}\n\n"
    if focus_prompt and focus_prompt.strip():
        user_prompt += f"TRỌNG TÂM LỘ TRÌNH: {focus_prompt.strip()}\n\n"
    user_prompt += f"Hãy tạo lộ trình học tập trong {span} ngày kể từ {base_date.isoformat()}, trả về JSON object có key 'tasks':"

    call_fn = _resolve_facade_attr("_call_ollama_chat", _call_ollama_chat)
    try:
        raw_res = await call_fn(system_prompt, user_prompt, model=chosen_model, json_mode=True)
        data = _parse_json_response(raw_res)
        raw_tasks = data if isinstance(data, list) else data.get("tasks", [])
        if not isinstance(raw_tasks, list):
            raw_tasks = []

        tasks = []
        for i, item in enumerate(raw_tasks[:8]):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            try:
                offset = int(item.get("due_offset_days", i + 1))
            except (TypeError, ValueError):
                offset = i + 1
            offset = min(max(offset, 0), span)
            due_date = (base_date + timedelta(days=offset)).isoformat()
            task = {"title": title[:200], "due_date": due_date}
            detail = item.get("detail")
            if detail:
                task["detail"] = str(detail).strip()[:300]
            tasks.append(task)

        if not tasks:
            raise ValueError("AI không trả về nhiệm vụ học tập hợp lệ")
        return {"tasks": tasks, "is_mock": False}
    except Exception as exc:
        logger.exception("Lỗi khi sinh lộ trình học tập bằng AI: %s", exc)
        return {
            "tasks": [],
            "error": f"Không thể sinh lộ trình: {str(exc)}",
            "is_mock": True,
        }
