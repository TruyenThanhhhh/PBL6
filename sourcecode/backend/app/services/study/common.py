"""
Các tiện ích dùng chung cho gói Study Tools:
- Kết nối Ollama (hỗ trợ tương thích mock qua facade `app.services.study_service`)
- Phân tích / cứu dữ liệu JSON từ LLM
- Ánh xạ trích dẫn nguồn (Citation) & tiện ích xử lý mệnh đề / phương án nhiễu
"""
import json
import logging
import re
import sys
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional

import httpx

from app.config import DEFAULT_LLM_MODEL, OLLAMA_BASE_URL, OLLAMA_TIMEOUT
from app.services.hardware_profile_service import (
    get_active_profile_config,
    get_recommended_keep_alive,
)
from app.services.llm_service import check_ollama_status, resolve_available_chat_model

logger = logging.getLogger(__name__)


def _resolve_facade_attr(name: str, default: Any) -> Any:
    """Ưu tiên thuộc tính đã được patch trên facade `app.services.study_service` (tương thích ngược mock/test)."""
    facade = sys.modules.get("app.services.study_service")
    if facade is not None and hasattr(facade, name):
        return getattr(facade, name)
    return default


def _get_check_ollama_status():
    """Trả về hàm check_ollama_status (ưu tiên bản patch trên facade study_service nếu có)."""
    return _resolve_facade_attr("check_ollama_status", check_ollama_status)


def _get_httpx():
    """Trả về module httpx (ưu tiên bản patch trên facade study_service nếu có)."""
    return _resolve_facade_attr("httpx", httpx)


def _parse_json_response(raw: str) -> Any:
    """Bóc tách JSON từ phản hồi LLM, kể cả khi bị bọc bởi markdown code fence."""
    text = (raw or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text).strip()
    if not text:
        raise ValueError("Phản hồi AI rỗng")

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        starts = [idx for idx in (text.find("{"), text.find("[")) if idx != -1]
        if not starts:
            raise
        start = min(starts)
        end = max(text.rfind("}"), text.rfind("]"))
        if end <= start:
            raise
        return json.loads(text[start : end + 1])


def _salvage_json_objects(raw_text: str, required_predicate: Any) -> List[Dict[str, Any]]:
    """Cứu dữ liệu các JSON object hoàn chỉnh thỏa mãn điều kiện ngay cả khi phản hồi bị cắt cụt."""
    salvaged: List[Dict[str, Any]] = []
    text = (raw_text or "").strip()
    if not text:
        return salvaged

    n = len(text)
    i = 0
    while i < n:
        if text[i] == "{":
            depth = 0
            in_str = False
            esc = False
            start = i
            for j in range(i, n):
                ch = text[j]
                if in_str:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == '"':
                        in_str = False
                else:
                    if ch == '"':
                        in_str = True
                    elif ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        if depth == 0:
                            candidate = text[start : j + 1]
                            try:
                                obj = json.loads(candidate)
                                if isinstance(obj, dict) and required_predicate(obj):
                                    salvaged.append(obj)
                                    i = j
                                    break
                            except Exception:
                                pass
                            break
        i += 1
    return salvaged


def _make_citation_from_ref(ref: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "documentId": ref.get("documentId"),
        "documentName": ref.get("documentName") or "Tài liệu",
        "pageNumber": ref.get("pageNumber") or 1,
        "chunkIndex": ref.get("chunkIndex"),
        "snippet": ref.get("snippet") or "",
    }


def _resolve_question_citation(
    raw_q: Dict[str, Any],
    source_refs: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Ánh xạ câu hỏi Quiz / Flashcard về đoạn nguồn tài liệu gốc để người học kiểm chứng."""
    if not source_refs:
        return None

    chosen: Optional[Dict[str, Any]] = None
    src_idx = raw_q.get("sourceIndex") or raw_q.get("source_index")
    if src_idx is not None:
        try:
            idx_num = int(src_idx)
            if 1 <= idx_num <= len(source_refs):
                chosen = source_refs[idx_num - 1]
        except (TypeError, ValueError):
            chosen = None

    if chosen is None:
        q_text = f"{raw_q.get('prompt', '')} {raw_q.get('explanation', '')}".lower()
        q_terms = {t for t in re.findall(r"[\w]{2,}", q_text, flags=re.UNICODE)}
        best_score = -1
        for ref in source_refs:
            haystack = ref.get("_search_text") or ""
            score = sum(1 for term in q_terms if term in haystack)
            if score > best_score:
                best_score = score
                chosen = ref

    if chosen is None:
        chosen = source_refs[0]

    return _make_citation_from_ref(chosen)


def _extract_prose_statements(
    source_refs: List[Dict[str, Any]],
    min_len: int = 35,
    max_len: int = 190,
) -> List[tuple[str, Dict[str, Any]]]:
    """Tách các câu/mệnh đề có nghĩa từ các đoạn văn bản nguồn để làm câu hỏi hoặc flashcard."""
    statements: List[tuple[str, Dict[str, Any]]] = []
    seen_stmts: set[str] = set()

    for ref in source_refs:
        raw = str(ref.get("_raw_text") or ref.get("snippet") or "")
        for part in re.split(r"(?<=[\.\!\?\n])\s+", raw):
            clean = re.sub(r"\s+", " ", part).strip(" -•*\t\r\n")
            if min_len <= len(clean) <= max_len and clean.lower() not in seen_stmts:
                seen_stmts.add(clean.lower())
                statements.append((clean, ref))
    return statements


def _pick_distinct_distractors(
    pool: List[str],
    correct_val: str,
    needed: int,
    seed_offset: int,
) -> List[str]:
    """Chọn các phương án nhiễu khác biệt hoàn toàn với đáp án đúng từ tập dữ liệu tài liệu."""
    distractors: List[str] = []
    correct_norm = correct_val.strip().lower()
    n = len(pool)
    if n == 0:
        return distractors

    for step in range(n):
        cand = pool[(seed_offset + step * 7) % n].strip()
        cand_norm = cand.lower()
        if not cand or cand_norm == correct_norm:
            continue
        if any(d.lower() == cand_norm for d in distractors):
            continue
        distractors.append(cand)
        if len(distractors) >= needed:
            break
    return distractors


async def _ensure_ollama_chat_model(
    requested_model: str = DEFAULT_LLM_MODEL,
) -> tuple[Optional[str], Optional[str]]:
    """Kiểm tra dịch vụ Ollama cục bộ và chọn model chat thực tế khả dụng."""
    status = await _get_check_ollama_status()()
    if not status["running"]:
        return None, "Dịch vụ AI Ollama chưa chạy. Hãy khởi động Ollama để sinh nội dung AI."

    chosen_model = resolve_available_chat_model(requested_model, status["available_models"])
    if not chosen_model:
        return (
            None,
            "Ollama đang chạy nhưng chưa có model chat khả dụng (ví dụ: `ollama pull qwen2.5:3b`).",
        )
    return chosen_model, None


def _get_study_runtime_budget() -> Dict[str, Any]:
    """Lấy ngưỡng context và token sinh theo hồ sơ phần cứng hiện hành (Eco / Balanced / Performance)."""
    profile = get_active_profile_config()
    profile_id = str(profile.get("id") or "balanced").lower()
    num_ctx = int(profile.get("num_ctx") or 4096)
    profile_num_predict = int(profile.get("num_predict") or 1200)
    if profile_id == "eco":
        summary_max_chars = 1500
        summary_max_chunks = 6
        summary_num_predict = min(profile_num_predict, 450)
    elif profile_id == "performance":
        summary_max_chars = 4500
        summary_max_chunks = 10
        summary_num_predict = min(profile_num_predict, 900)
    else:
        summary_max_chars = 3200
        summary_max_chunks = 8
        summary_num_predict = min(profile_num_predict, 700)
    return {
        "profile_id": profile_id,
        "num_ctx": num_ctx,
        "num_predict": profile_num_predict,
        "summary_max_chars": summary_max_chars,
        "summary_max_chunks": summary_max_chunks,
        "summary_num_predict": summary_num_predict,
    }


async def _call_ollama_chat(
    system_prompt: str,
    user_prompt: str,
    model: str = DEFAULT_LLM_MODEL,
    json_mode: bool = False,
    timeout_sec: float = OLLAMA_TIMEOUT,
    num_predict: int = 1200,
    stream_salvage: bool = False,
    is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
) -> str:
    budget = _get_study_runtime_budget()
    effective_num_predict = (
        min(num_predict, budget["num_predict"])
        if budget["profile_id"] == "eco" and num_predict > budget["num_predict"]
        else num_predict
    )
    payload: Dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "stream": False,
        "keep_alive": get_recommended_keep_alive(),
        "options": {
            "temperature": 0.4 if json_mode else 0.7,
            "top_p": 0.9,
            "num_predict": effective_num_predict,
            "num_ctx": budget["num_ctx"],
        },
    }
    if json_mode:
        payload["format"] = "json"

    httpx_mod = _get_httpx()
    timeout = httpx_mod.Timeout(timeout_sec, connect=10.0)
    async with httpx_mod.AsyncClient(timeout=timeout) as client:
        use_stream = (
            stream_salvage
            and type(client).__name__ == "AsyncClient"
            and type(client).__module__.startswith("httpx")
        )
        if use_stream:
            payload["stream"] = True
            stream_timeout = httpx_mod.Timeout(
                connect=10.0,
                read=min(max(timeout_sec, 20.0), 45.0),
                write=15.0,
                pool=10.0,
            )
            collected: List[str] = []
            stream_deadline = time.monotonic() + max(timeout_sec, 15.0)
            try:
                async with client.stream(
                    "POST",
                    f"{OLLAMA_BASE_URL}/api/chat",
                    json=payload,
                    timeout=stream_timeout,
                ) as resp:
                    if resp.status_code >= 400:
                        body_bytes = await resp.aread()
                        detail = body_bytes.decode("utf-8", errors="ignore").strip()[:300]
                        raise RuntimeError(
                            f"Ollama trả về lỗi {resp.status_code}: {detail or resp.reason_phrase}"
                        )
                    async for line in resp.aiter_lines():
                        if is_disconnected and await is_disconnected():
                            break
                        if not line:
                            continue
                        try:
                            chunk_data = json.loads(line)
                        except Exception:
                            continue
                        tok = str(chunk_data.get("message", {}).get("content") or "")
                        if tok:
                            collected.append(tok)
                        if chunk_data.get("done") or time.monotonic() >= stream_deadline:
                            break
            except Exception:
                partial = "".join(collected).strip()
                if len(partial) >= 60:
                    return partial
                raise
            content = "".join(collected).strip()
            if not content:
                raise ValueError("Phản hồi AI rỗng")
            return content

        resp = await client.post(f"{OLLAMA_BASE_URL}/api/chat", json=payload)
        if resp.status_code >= 400:
            detail = ""
            try:
                detail = str(resp.json().get("error") or "").strip()
            except Exception:
                detail = resp.text.strip()[:300]
            raise RuntimeError(f"Ollama trả về lỗi {resp.status_code}: {detail or resp.reason_phrase}")
        content = resp.json().get("message", {}).get("content", "").strip()
        if not content:
            raise ValueError("Phản hồi AI rỗng")
        return content
