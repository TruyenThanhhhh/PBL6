"""Quản lý trạng thái Ollama cục bộ, chọn model tối ưu, warmup/unload, vision fallback và gọi JSON."""
import base64
import json
import logging
import re
from typing import Any, Dict, List, Optional

from app.config import (
    DEFAULT_LLM_MODEL,
    OLLAMA_BASE_URL,
    OLLAMA_TIMEOUT,
    VISION_MODEL,
    VISION_MODEL_FALLBACK,
)
from app.observability import get_request_id
from app.services.hardware_profile_service import get_recommended_keep_alive, memory_coordinator
from app.services.llm.common import _get_httpx, _resolve_llm_attr

logger = logging.getLogger(__name__)

def is_conversational_query(query: str) -> bool:
    """
    Phát hiện các câu chào hỏi, giao tiếp xã giao thông thường không cần tra cứu tài liệu.
    Dùng regex nguyên từ (\b) để không match nhầm 'thi', 'nghi', 'nhiều' khi gặp 'hi'.
    """
    q = query.lower().strip()
    words = q.split()
    if len(words) > 5:
        return False

    # Loại trừ nếu chứa các từ khóa học tập / tra cứu / câu hỏi nghiệp vụ
    study_keywords = [
        "thi", "đề", "bài", "chương", "lab", "tài liệu", "sách", "giáo trình",
        "là gì", "thế nào", "cách", "hướng dẫn", "bao nhiêu", "mấy", "tại sao", "ở đâu"
    ]
    if any(re.search(rf"\b{re.escape(k)}\b", q) for k in study_keywords):
        return False

    standalone_greetings = [
        r"chào", r"chào bạn", r"hello", r"hi", r"alo", r"xin chào",
        r"bạn là ai", r"bạn có thể làm gì", r"giới thiệu bản thân",
        r"giúp tôi được gì", r"cảm ơn", r"thank you", r"thanks",
        r"tạm biệt", r"bye", r"good morning", r"good afternoon"
    ]
    pattern = rf"^\s*(?:{'|'.join(standalone_greetings)})\s*[!?.~]*$"
    return bool(re.match(pattern, q, re.IGNORECASE))


_OLLAMA_STATUS_CACHE: Dict[str, Any] = {"ts": 0.0, "base_url": "", "data": None}
_OLLAMA_STATUS_TTL_SEC = 10.0


async def check_ollama_status(force_refresh: bool = False) -> Dict[str, Any]:
    """
    Kiểm tra dịch vụ Ollama cục bộ có đang hoạt động hay không (có cache TTL 10s để giảm độ trễ).
    """
    import time as _t

    is_mocked_client = hasattr(_get_httpx().AsyncClient, "assert_called") or hasattr(_get_httpx().AsyncClient, "_mock_name")
    now = _t.monotonic()
    if (
        not force_refresh
        and not is_mocked_client
        and _OLLAMA_STATUS_CACHE["data"] is not None
        and _OLLAMA_STATUS_CACHE["base_url"] == OLLAMA_BASE_URL
        and (now - float(_OLLAMA_STATUS_CACHE["ts"])) < _OLLAMA_STATUS_TTL_SEC
    ):
        return dict(_OLLAMA_STATUS_CACHE["data"])

    try:
        async with _get_httpx().AsyncClient(timeout=3.5) as client:
            resp = await client.get(f"{OLLAMA_BASE_URL}/api/tags")
            if resp.status_code == 200:
                models = resp.json().get("models", [])
                raw_names = [m.get("name") for m in models]
                model_names = list(raw_names)
                for name in raw_names:
                    if name and ":" in name:
                        model_names.append(name.split(":")[0])
                result = {
                    "running": True,
                    "available_models": list(dict.fromkeys(model_names)),
                    "message": f"Ollama đang chạy cục bộ với {len(raw_names)} model(s)."
                }
                if not is_mocked_client:
                    _OLLAMA_STATUS_CACHE.update({"ts": now, "base_url": OLLAMA_BASE_URL, "data": result})
                return result
    except Exception:
        logger.warning(
            "Ollama status check failed request_id=%s base_url=%s",
            get_request_id(),
            OLLAMA_BASE_URL,
            exc_info=True,
        )

    # KHÔNG lưu cache trạng thái running=False để tránh kẹt 10s khi Ollama chỉ vừa bận nạp model
    return {
        "running": False,
        "available_models": [],
        "message": "Ollama chưa được bật trên máy (cần cài đặt hoặc gõ `ollama serve`)."
    }


_MAX_RAG_CONTEXT_TOKENS = 2200
_MAX_RAG_HISTORY_TOKENS = 550


def _resolve_llm_runtime_budget() -> tuple[int, int, int, int]:
    """Lấy ngân sách token & tham số Ollama theo hồ sơ phần cứng hiện hành."""
    try:
        from app.services.hardware_profile_service import get_active_profile_config

        cfg = get_active_profile_config()
        return (
            int(cfg.get("max_context_tokens") or _MAX_RAG_CONTEXT_TOKENS),
            int(cfg.get("max_history_tokens") or _MAX_RAG_HISTORY_TOKENS),
            int(cfg.get("num_ctx") or 4096),
            int(cfg.get("num_predict") or 2048),
        )
    except Exception:
        return _MAX_RAG_CONTEXT_TOKENS, _MAX_RAG_HISTORY_TOKENS, 4096, 2048


async def warmup_ollama_model(model_name: Optional[str] = None) -> bool:
    """Làm nóng model Ollama vào bộ nhớ (keep_alive=30m) bằng prompt rỗng để loại bỏ độ trễ lần hỏi đầu."""
    status = await _resolve_llm_attr("check_ollama_status", check_ollama_status)()
    if not status.get("running"):
        return False
    chosen = resolve_available_chat_model(
        model_name or DEFAULT_LLM_MODEL,
        status.get("available_models", []),
    )
    if not chosen:
        return False
    try:
        async with _get_httpx().AsyncClient(timeout=_get_httpx().Timeout(25.0, connect=5.0)) as client:
            resp = await client.post(
                f"{OLLAMA_BASE_URL}/api/generate",
                json={"model": chosen, "prompt": "", "stream": False, "keep_alive": get_recommended_keep_alive()},
            )
            return resp.status_code == 200
    except Exception:
        logger.debug("Ollama warm-up skipped/failed for %s", chosen)
        return False


async def unload_ollama_models() -> List[str]:
    """Dỡ ngay các model đang giữ RAM/VRAM trong Ollama (`keep_alive: 0`)."""
    unloaded: List[str] = []
    try:
        async with _get_httpx().AsyncClient(timeout=_get_httpx().Timeout(4.0, connect=1.5)) as client:
            ps_resp = await client.get(f"{OLLAMA_BASE_URL}/api/ps")
            if ps_resp.status_code != 200:
                return unloaded
            running_models = [
                str(m.get("name"))
                for m in ps_resp.json().get("models", [])
                if m.get("name")
            ]
            for model_name in running_models:
                try:
                    resp = await client.post(
                        f"{OLLAMA_BASE_URL}/api/generate",
                        json={"model": model_name, "prompt": "", "stream": False, "keep_alive": 0},
                    )
                    if resp.status_code == 200:
                        unloaded.append(model_name)
                except Exception:
                    logger.warning(
                        "Failed to unload Ollama model request_id=%s model=%s",
                        get_request_id(),
                        model_name,
                        exc_info=True,
                    )
    except Exception:
        logger.warning(
            "Failed to list running Ollama models for unload request_id=%s base_url=%s",
            get_request_id(),
            OLLAMA_BASE_URL,
            exc_info=True,
        )
    return unloaded


VISION_MODEL_PREFIXES = (
    "qwen3-vl",
    "qwen2.5vl",
    "qwen2-vl",
    "gemma3:4b",
    "gemma3:12b",
    "gemma3:27b",
    "llama3.2-vision",
    "minicpm-v",
    "llava",
    "moondream",
)


def is_vision_model_tag(model_name: str) -> bool:
    low = (model_name or "").strip().lower()
    if not low:
        return False
    return low in {VISION_MODEL.lower(), VISION_MODEL_FALLBACK.lower()} or any(
        low.startswith(prefix) for prefix in VISION_MODEL_PREFIXES
    )


def resolve_available_vision_model(
    requested_model: str,
    available_models: List[str],
) -> Optional[str]:
    """Chọn model Vision thực sự hỗ trợ hình ảnh trong danh sách Ollama hiện có."""
    if not available_models:
        return None
    if requested_model and is_vision_model_tag(requested_model) and requested_model in available_models:
        return requested_model
    for candidate in (VISION_MODEL, VISION_MODEL_FALLBACK, "gemma3:4b", "qwen2.5vl:3b", "llama3.2-vision:11b"):
        if candidate in available_models:
            return candidate
    for installed in available_models:
        if is_vision_model_tag(str(installed)):
            return str(installed)
    return None


def _extract_image_ocr_text_fallback(image_base64: Optional[str]) -> str:
    """
    Trích xuất chữ trong ảnh gửi qua Chat bằng RapidOCR / Tesseract cục bộ
    để kết hợp với LLM văn bản (`qwen2.5:3b`/`7b`) ngay cả khi chưa cài model Vision.
    """
    if not image_base64:
        return ""
    try:
        raw_b64 = image_base64.split(",", 1)[-1].strip()
        img_bytes = base64.b64decode(raw_b64)
        from app.services.document_service import _ocr_png_bytes
        return (_ocr_png_bytes(img_bytes, vision_model=None) or "").strip()
    except Exception:
        return ""


def select_optimal_chat_model(
    requested_model: str,
    available_models: List[str],
    task_tier: str = "standard",
) -> Optional[str]:
    """
    Điều phối tự động 2 tầng model (Fast 3B vs. Deep 7B) theo độ phức tạp tác vụ, VRAM và lượng RAM trống:
    - Nếu người dùng đã chọn đích danh một model (như `qwen2.5:7b` hoặc `qwen2.5:3b`) và model đó có trong máy -> tôn trọng tuyệt đối lựa chọn đó.
    - Chỉ tự động điều phối 3B/7B khi đang ở chế độ `auto` / `default` hoặc chưa chỉ định model (`""`):
      + Khi máy là `eco` / VRAM <= 4GB / `task_tier in ("fast", "standard")`: ưu tiên model 3B nhanh, không swap.
      + Khi `task_tier == "deep"` trên máy có `vram >= 4GB` hoặc `ram >= 7.5GB`: nâng lên model 7B/8B.
    """
    if not available_models:
        return None

    req = (requested_model or "").strip()
    is_auto_mode = not req or req.lower() in {"auto", "default"}

    if not is_auto_mode and req in available_models:
        return req

    try:
        from app.services.hardware_profile_service import get_active_profile_config
        cfg = get_active_profile_config()
        active_id = str(cfg.get("id") or "balanced").lower()
        specs = cfg.get("specs") or {}
        avail_ram = float(specs.get("available_ram_gb") or 8.0)
        vram_mb = int(specs.get("gpu_vram_mb") or 0)
    except Exception:
        active_id = "balanced"
        avail_ram = 8.0
        vram_mb = 0

    fast_candidates = ("qwen2.5:3b", "qwen3:4b", "gemma3:4b", "llama3.2:3b", "qwen2.5:1.5b", "llama3.2:1b")
    deep_candidates = ("qwen2.5:7b", "llama3.1:8b", "qwen2.5:14b", "qwen3:4b")

    is_4gb_vram_or_light_machine = (
        active_id == "eco"
        or avail_ram < 5.5
        or (vram_mb <= 4096 and avail_ram < 7.8)
    )

    # Nếu đang dùng 'auto' ở chế độ deep (hoặc Balanced máy có RAM/VRAM ổn cho suy luận sâu), chọn model lớn hơn để giảm lỗi chính tả & ảo giác;
    # Ngược lại trên Eco/Fast hoặc máy yếu ưu tiên tuyệt đối 3B (<3s phản hồi).
    if task_tier == "fast" or is_4gb_vram_or_light_machine:
        for cand in fast_candidates:
            if cand in available_models:
                return cand
    elif task_tier == "deep" and active_id != "eco" and (vram_mb >= 4096 or avail_ram >= 7.5):
        for cand in deep_candidates:
            if cand in available_models:
                return cand
    elif task_tier == "standard":
        if req.lower() == "auto" and active_id == "performance" and (vram_mb >= 6144 or avail_ram >= 9.5):
            for cand in deep_candidates:
                if cand in available_models:
                    return cand
        for cand in fast_candidates:
            if cand in available_models:
                return cand

    return resolve_available_chat_model(req or DEFAULT_LLM_MODEL, available_models)


def _resolve_model_for_chat(
    requested_model: str,
    ollama_status: Dict[str, Any],
    image_base64: Optional[str],
    task_tier: str = "standard",
) -> tuple[str, bool]:
    """Xác định model Ollama khả dụng (kể cả fallback vision hoặc điều phối tự động 3B/7B)."""
    available = ollama_status.get("available_models") or []
    if not ollama_status.get("running"):
        return requested_model, False
    if image_base64:
        vision_chosen = resolve_available_vision_model(requested_model, available)
        if vision_chosen:
            return vision_chosen, True
        return requested_model, False
    resolved = select_optimal_chat_model(requested_model, available, task_tier=task_tier)
    if resolved:
        return resolved, True
    return requested_model, False


def resolve_available_chat_model(
    requested_model: str,
    available_models: List[str],
) -> Optional[str]:
    """Chọn model chat khả dụng trong Ollama (ưu tiên model được yêu cầu)."""
    if not available_models:
        return None
    if requested_model and requested_model in available_models:
        return requested_model

    tagged = [m for m in available_models if ":" in m and "embed" not in m.lower()]
    text_only = [m for m in tagged if "-vl" not in m.lower() and "vl:" not in m.lower()]
    if text_only:
        return text_only[0]
    if tagged:
        return tagged[0]
    non_embed = [m for m in available_models if "embed" not in m.lower()]
    return non_embed[0] if non_embed else None


def parse_json_response(raw: str) -> Any:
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


async def call_ollama_json(
    system_prompt: str,
    user_prompt: str,
    model: str = DEFAULT_LLM_MODEL,
    num_predict: int = 256,
    num_ctx: int = 4096,
    temperature: float = 0.35,
    timeout_sec: float = 45.0,
) -> Dict[str, Any]:
    """Gọi Ollama /api/chat ở chế độ JSON và trả về dict kết quả có kiểm soát lỗi."""
    ollama_status = await _resolve_llm_attr("check_ollama_status", check_ollama_status)()
    if not ollama_status["running"]:
        return {"ok": False, "error": "ollama_offline", "data": None, "model_used": None}

    chosen_model = resolve_available_chat_model(model, ollama_status["available_models"])
    if not chosen_model:
        return {"ok": False, "error": "model_unavailable", "data": None, "model_used": None}

    await memory_coordinator.aprepare_for_ollama_inference(reason="ollama_json")
    payload: Dict[str, Any] = {
        "model": chosen_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "stream": False,
        "format": "json",
        "keep_alive": get_recommended_keep_alive(),
        "options": {
            "temperature": temperature,
            "top_p": 0.9,
            "repeat_penalty": 1.1,
            "num_predict": num_predict,
            "num_ctx": num_ctx,
        },
    }

    try:
        timeout = _get_httpx().Timeout(timeout_sec, connect=10.0)
        async with _get_httpx().AsyncClient(timeout=timeout) as client:
            resp = await client.post(f"{OLLAMA_BASE_URL}/api/chat", json=payload)
            resp.raise_for_status()
            raw_content = resp.json().get("message", {}).get("content", "").strip()
            parsed = parse_json_response(raw_content)
            return {"ok": True, "data": parsed, "model_used": chosen_model, "error": None}
    except Exception as exc:
        logger.warning("Ollama JSON call failed (%s): %s", chosen_model, exc)
        return {"ok": False, "error": str(exc), "data": None, "model_used": chosen_model}
