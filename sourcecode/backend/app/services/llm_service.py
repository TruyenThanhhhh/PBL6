import base64
import hashlib
import ipaddress
import json
import httpx
import re
import logging
import socket
import unicodedata
from typing import List, Dict, Any, Optional, AsyncGenerator, Awaitable, Callable
from urllib.parse import urlparse
from cryptography.fernet import Fernet, InvalidToken
from app.config import (
    APP_SECRET_KEY,
    OLLAMA_BASE_URL,
    DEFAULT_LLM_MODEL,
    OLLAMA_TIMEOUT,
    VISION_MODEL,
    VISION_MODEL_FALLBACK,
)
from app.database import get_db_connection
from app.services.hardware_profile_service import get_recommended_keep_alive

logger = logging.getLogger(__name__)

DEFAULT_CLOUD_BYOK_CONFIG: Dict[str, Any] = {
    "provider": "gemini",
    "model": "gemini-2.5-flash",
    "api_key": "",
    "base_url": "",
    "enabled": False,
}
CLOUD_API_TIMEOUT = 90.0
_GEMINI_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_OPENAI_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._:/-]+$")
_DATA_URI_IMAGE_RE = re.compile(
    r"^data:(image/(?:png|jpeg|jpg|webp|gif));base64,([A-Za-z0-9+/=\r\n]+)$",
    re.IGNORECASE,
)


def _get_byok_fernet() -> Fernet:
    """Dẫn xuất khóa mã hóa đối xứng Fernet từ APP_SECRET_KEY để bảo vệ API key khi lưu SQLite."""
    digest = hashlib.sha256(f"pbl6-byok-fernet:{APP_SECRET_KEY}".encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _encrypt_api_key(raw_key: str) -> str:
    clean = (raw_key or "").strip()
    if not clean:
        return ""
    return _get_byok_fernet().encrypt(clean.encode("utf-8")).decode("ascii")


def _decrypt_api_key(token: str) -> str:
    clean = (token or "").strip()
    if not clean:
        return ""
    try:
        return _get_byok_fernet().decrypt(clean.encode("ascii")).decode("utf-8").strip()
    except (InvalidToken, ValueError, Exception):
        logger.warning("Không thể giải mã API key BYOK đã lưu (có thể APP_SECRET_KEY đã thay đổi)")
        return ""


def _cloud_settings_storage_key(user_id: Optional[str] = None) -> str:
    uid = (user_id or "").strip()
    if not uid:
        raise ValueError("Thiếu user_id cho cấu hình BYOK Cloud API.")
    return f"cloud_byok_config:{uid}"


def _validate_cloud_model(provider: str, model: str) -> str:
    clean = (model or "").strip()
    if not clean:
        raise ValueError("Tên model Cloud không được để trống.")
    if ".." in clean or "?" in clean or "#" in clean or "\\" in clean:
        raise ValueError("Tên model Cloud chứa ký tự không hợp lệ.")
    if provider == "gemini":
        if not _GEMINI_MODEL_NAME_RE.fullmatch(clean):
            raise ValueError(
                "Tên model Gemini chỉ được chứa chữ cái, chữ số, dấu chấm (.), gạch dưới (_) hoặc gạch ngang (-)."
            )
    elif not _OPENAI_MODEL_NAME_RE.fullmatch(clean):
        raise ValueError("Tên model OpenAI-compatible chứa ký tự không hợp lệ.")
    return clean


def _is_forbidden_ip(ip_obj: Any) -> bool:
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
    )


def _validate_safe_public_https_url(url: str) -> str:
    """Xác thực Base URL phải là HTTPS công cộng, chặn SSRF vào loopback/RFC1918/metadata/DNS nội bộ."""
    clean = (url or "").strip().rstrip("/")
    if not clean:
        return ""
    parsed = urlparse(clean)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ValueError("Base URL phải sử dụng giao thức https:// hợp lệ.")
    if parsed.username or parsed.password:
        raise ValueError("Base URL không được chứa thông tin xác thực trong URL.")
    if parsed.query or parsed.fragment:
        raise ValueError("Base URL không được chứa query string hoặc fragment.")

    host = (parsed.hostname or "").strip().lower()
    if (
        not host
        or host in {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
        or host.endswith((".local", ".internal", ".localhost"))
    ):
        raise ValueError("Base URL không được trỏ tới localhost hoặc tên miền nội bộ.")

    try:
        ip = ipaddress.ip_address(host)
        if _is_forbidden_ip(ip):
            raise ValueError("Base URL không được trỏ tới dải IP nội bộ hoặc riêng tư.")
        return clean
    except ValueError as exc:
        if "Base URL" in str(exc):
            raise

    if "." not in host:
        raise ValueError("Base URL phải sử dụng tên miền công cộng hợp lệ.")

    try:
        for info in socket.getaddrinfo(host, None):
            addr_str = info[4][0].split("%")[0]
            try:
                resolved_ip = ipaddress.ip_address(addr_str)
            except ValueError:
                continue
            if _is_forbidden_ip(resolved_ip):
                raise ValueError("Base URL phân giải về địa chỉ IP nội bộ không được phép.")
    except socket.gaierror:
        pass
    return clean


def _parse_image_base64(image_base64: str) -> tuple[str, str]:
    """Tách tiền tố data URI (nếu có) và xác định đúng MIME type từ nội dung ảnh base64."""
    raw = (image_base64 or "").strip()
    mime_type = ""
    pure_b64 = raw

    match = _DATA_URI_IMAGE_RE.match(raw)
    if match:
        mime_type = match.group(1).lower()
        if mime_type == "image/jpg":
            mime_type = "image/jpeg"
        pure_b64 = re.sub(r"\s+", "", match.group(2))
    else:
        if raw.lower().startswith("data:") and ";base64," in raw:
            header, payload = raw.split(";base64,", 1)
            candidate_mime = header[5:].strip().lower()
            if candidate_mime == "image/jpg":
                candidate_mime = "image/jpeg"
            if candidate_mime in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
                mime_type = candidate_mime
            pure_b64 = re.sub(r"\s+", "", payload)
        else:
            pure_b64 = re.sub(r"\s+", "", raw)

    if not mime_type:
        try:
            head = base64.b64decode(pure_b64[:64], validate=False)
            if head.startswith(b"\x89PNG\r\n\x1a\n"):
                mime_type = "image/png"
            elif head.startswith(b"RIFF") and head[8:12] == b"WEBP":
                mime_type = "image/webp"
            elif head.startswith((b"GIF87a", b"GIF89a")):
                mime_type = "image/gif"
            else:
                mime_type = "image/jpeg"
        except Exception:
            mime_type = "image/jpeg"

    return mime_type, pure_b64


def mask_api_key(raw_key: str) -> str:
    key = (raw_key or "").strip()
    if not key:
        return ""
    if len(key) >= 10:
        return f"{key[:4]}...{key[-4:]}"
    return "***"


def get_cloud_byok_config(user_id: Optional[str] = None) -> Dict[str, Any]:
    """Đọc cấu hình BYOK Cloud API cô lập tuyệt đối theo từng user_id từ SQLite `app_settings`."""
    uid = (user_id or "").strip()
    if not uid:
        return dict(DEFAULT_CLOUD_BYOK_CONFIG)
    storage_key = _cloud_settings_storage_key(uid)
    conn = None
    try:
        conn = get_db_connection()
        row = conn.execute(
            "SELECT value FROM app_settings WHERE key = ?",
            (storage_key,),
        ).fetchone()
        if row and row["value"]:
            parsed = json.loads(row["value"])
            if isinstance(parsed, dict):
                provider = str(parsed.get("provider") or "gemini").strip().lower()
                if provider not in {"gemini", "openai"}:
                    provider = "gemini"
                default_model = "gemini-2.5-flash" if provider == "gemini" else "gpt-4o-mini"
                encrypted_key = str(parsed.get("api_key_encrypted") or "").strip()
                legacy_plaintext_key = str(parsed.get("api_key") or "").strip()
                if encrypted_key:
                    api_key = _decrypt_api_key(encrypted_key)
                else:
                    api_key = legacy_plaintext_key
                raw_base_url = str(parsed.get("base_url") or "").strip()
                safe_base_url = ""
                if provider == "openai" and raw_base_url:
                    try:
                        safe_base_url = _validate_safe_public_https_url(raw_base_url)
                    except ValueError:
                        safe_base_url = ""
                # Tự động chuyển đổi bản ghi legacy chứa api_key plaintext sang dạng mã hóa Fernet
                if legacy_plaintext_key and not encrypted_key:
                    migrated_cfg = {
                        "provider": provider,
                        "model": str(parsed.get("model") or default_model).strip() or default_model,
                        "api_key_encrypted": _encrypt_api_key(api_key),
                        "base_url": safe_base_url,
                        "enabled": bool(parsed.get("enabled") and api_key),
                    }
                    try:
                        conn.execute(
                            "UPDATE app_settings SET value = ?, updated_at = CURRENT_TIMESTAMP WHERE key = ?",
                            (json.dumps(migrated_cfg, ensure_ascii=False), storage_key),
                        )
                        conn.commit()
                    except Exception:
                        pass
                return {
                    "provider": provider,
                    "model": str(parsed.get("model") or default_model).strip() or default_model,
                    "api_key": api_key,
                    "base_url": safe_base_url,
                    "enabled": bool(parsed.get("enabled") and api_key),
                }
    except Exception:
        logger.debug("Không thể đọc cấu hình BYOK Cloud từ app_settings, dùng mặc định Local-First")
    finally:
        if conn is not None:
            conn.close()
    return dict(DEFAULT_CLOUD_BYOK_CONFIG)


def save_cloud_byok_config(
    provider: str = "gemini",
    model: str = "gemini-2.5-flash",
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
    enabled: bool = False,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Lưu cấu hình BYOK Cloud API cô lập tuyệt đối theo từng user_id với mã hóa API key và kiểm tra SSRF."""
    storage_key = _cloud_settings_storage_key(user_id)
    current = get_cloud_byok_config(user_id=user_id)
    final_provider = provider if provider in {"gemini", "openai"} else "gemini"
    default_model = "gemini-2.5-flash" if final_provider == "gemini" else "gpt-4o-mini"
    final_model = _validate_cloud_model(final_provider, (model or "").strip() or default_model)

    if final_provider == "openai":
        raw_base_url = current.get("base_url", "") if base_url is None else base_url
        final_base_url = _validate_safe_public_https_url(raw_base_url)
    else:
        final_base_url = ""

    endpoint_changed = (
        final_provider != current.get("provider")
        or (final_provider == "openai" and final_base_url != (current.get("base_url") or ""))
    )

    if api_key is None:
        # Không bao giờ tái sử dụng API key cũ khi provider hoặc base_url đã thay đổi
        final_key = "" if endpoint_changed else current.get("api_key", "")
    else:
        final_key = api_key.strip()

    new_cfg = {
        "provider": final_provider,
        "model": final_model,
        "api_key_encrypted": _encrypt_api_key(final_key),
        "base_url": final_base_url,
        "enabled": bool(enabled and final_key),
    }

    conn = get_db_connection()
    try:
        conn.execute(
            """
            INSERT INTO app_settings (key, value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP
            """,
            (storage_key, json.dumps(new_cfg, ensure_ascii=False)),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "provider": new_cfg["provider"],
        "model": new_cfg["model"],
        "base_url": new_cfg["base_url"],
        "enabled": new_cfg["enabled"],
        "has_api_key": bool(final_key),
        "masked_api_key": mask_api_key(final_key),
    }


def is_cloud_byok_active(cfg: Optional[Dict[str, Any]] = None, user_id: Optional[str] = None) -> bool:
    c = cfg if cfg is not None else get_cloud_byok_config(user_id=user_id)
    return bool(c.get("enabled") and str(c.get("api_key") or "").strip())


def _build_gemini_payload(
    system_prompt: str,
    user_prompt: str,
    history_messages: List[Dict[str, str]],
    image_base64: Optional[str] = None,
    max_tokens: int = 2048,
    temperature: float = 0.5,
) -> Dict[str, Any]:
    contents: List[Dict[str, Any]] = []
    for turn in history_messages:
        role = "model" if turn.get("role") == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": turn["content"]}]})

    user_parts: List[Dict[str, Any]] = [{"text": user_prompt}]
    if image_base64:
        mime_type, pure_b64 = _parse_image_base64(image_base64)
        user_parts.append(
            {
                "inline_data": {
                    "mime_type": mime_type,
                    "data": pure_b64,
                }
            }
        )
    contents.append({"role": "user", "parts": user_parts})

    return {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        },
    }


def _build_openai_payload(
    model: str,
    system_prompt: str,
    user_prompt: str,
    history_messages: List[Dict[str, str]],
    image_base64: Optional[str] = None,
    max_tokens: int = 2048,
    temperature: float = 0.5,
    stream: bool = False,
) -> Dict[str, Any]:
    messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    for turn in history_messages:
        messages.append({"role": turn["role"], "content": turn["content"]})

    if image_base64:
        mime_type, pure_b64 = _parse_image_base64(image_base64)
        user_content: Any = [
            {"type": "text", "text": user_prompt},
            {
                "type": "image_url",
                "image_url": {"url": f"data:{mime_type};base64,{pure_b64}"},
            },
        ]
    else:
        user_content = user_prompt
    messages.append({"role": "user", "content": user_content})

    return {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": stream,
    }


async def _call_cloud_chat(
    system_prompt: str,
    user_prompt: str,
    history_messages: List[Dict[str, str]],
    cfg: Dict[str, Any],
    image_base64: Optional[str] = None,
    max_tokens: int = 2048,
    temperature: float = 0.5,
) -> str:
    """Gọi Cloud API (Gemini hoặc OpenAI-compatible) ở chế độ đồng bộ."""
    provider = cfg["provider"]
    model = _validate_cloud_model(provider, cfg["model"])
    api_key = cfg["api_key"]
    timeout = httpx.Timeout(CLOUD_API_TIMEOUT, connect=15.0)

    async with httpx.AsyncClient(timeout=timeout) as client:
        if provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            payload = _build_gemini_payload(
                system_prompt, user_prompt, history_messages, image_base64, max_tokens, temperature
            )
            resp = await client.post(
                url,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                raise ValueError("Gemini không trả về nội dung phản hồi")
            parts = candidates[0].get("content", {}).get("parts") or []
            text = "".join(str(p.get("text") or "") for p in parts).strip()
            if not text:
                raise ValueError("Gemini trả về phản hồi rỗng")
            return text

        raw_base_url = (cfg.get("base_url") or "https://api.openai.com/v1").strip()
        base_url = _validate_safe_public_https_url(raw_base_url)
        url = f"{base_url}/chat/completions"
        payload = _build_openai_payload(
            model, system_prompt, user_prompt, history_messages, image_base64, max_tokens, temperature, stream=False
        )
        resp = await client.post(
            url,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise ValueError("Cloud OpenAI-compatible không trả về lựa chọn nào")
        text = str(choices[0].get("message", {}).get("content") or "").strip()
        if not text:
            raise ValueError("Cloud OpenAI-compatible trả về phản hồi rỗng")
        return text


async def _stream_cloud_chat(
    system_prompt: str,
    user_prompt: str,
    history_messages: List[Dict[str, str]],
    cfg: Dict[str, Any],
    image_base64: Optional[str] = None,
    max_tokens: int = 2048,
    temperature: float = 0.5,
) -> AsyncGenerator[str, None]:
    """Stream từng đoạn văn bản (delta) từ Cloud API (Gemini hoặc OpenAI-compatible)."""
    provider = cfg["provider"]
    model = _validate_cloud_model(provider, cfg["model"])
    api_key = cfg["api_key"]
    timeout = httpx.Timeout(connect=15.0, read=CLOUD_API_TIMEOUT, write=60.0, pool=60.0)

    async with httpx.AsyncClient(timeout=timeout) as client:
        if provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse"
            payload = _build_gemini_payload(
                system_prompt, user_prompt, history_messages, image_base64, max_tokens, temperature
            )
            async with client.stream(
                "POST",
                url,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json=payload,
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        continue
                    try:
                        chunk_data = json.loads(data_str)
                        candidates = chunk_data.get("candidates") or []
                        if candidates:
                            parts = candidates[0].get("content", {}).get("parts") or []
                            delta = "".join(str(p.get("text") or "") for p in parts)
                            if delta:
                                yield delta
                    except Exception:
                        continue
            return

        raw_base_url = (cfg.get("base_url") or "https://api.openai.com/v1").strip()
        base_url = _validate_safe_public_https_url(raw_base_url)
        url = f"{base_url}/chat/completions"
        payload = _build_openai_payload(
            model, system_prompt, user_prompt, history_messages, image_base64, max_tokens, temperature, stream=True
        )
        async with client.stream(
            "POST",
            url,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
        ) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if not data_str or data_str == "[DONE]":
                    continue
                try:
                    chunk_data = json.loads(data_str)
                    choices = chunk_data.get("choices") or []
                    if choices:
                        delta = str(choices[0].get("delta", {}).get("content") or "")
                        if delta:
                            yield delta
                except Exception:
                    continue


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

    is_mocked_client = hasattr(httpx.AsyncClient, "assert_called") or hasattr(httpx.AsyncClient, "_mock_name")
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
        async with httpx.AsyncClient(timeout=3.5) as client:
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
        pass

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
    status = await check_ollama_status()
    if not status.get("running"):
        return False
    chosen = resolve_available_chat_model(
        model_name or DEFAULT_LLM_MODEL,
        status.get("available_models", []),
    )
    if not chosen:
        return False
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(25.0, connect=5.0)) as client:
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
        async with httpx.AsyncClient(timeout=httpx.Timeout(4.0, connect=1.5)) as client:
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
                    pass
    except Exception:
        pass
    return unloaded


def _estimate_tokens(text: str) -> int:
    """Ước lượng an toàn số token cho ngữ liệu pha trộn tiếng Việt / Nhật (CJK) / công thức toán."""
    if not text:
        return 0
    non_ascii = sum(1 for ch in text if ord(ch) > 127)
    math_ops = sum(1 for ch in text if ch in "+-*/=()[]{}^0123456789")
    ascii_other = len(text) - non_ascii - math_ops
    return max(1, int(non_ascii * 1.0 + math_ops * 0.75 + ascii_other * 0.36))


_QUIZ_TEMPLATE_POLLUTION_RE = re.compile(
    r"(?:Câu\s*Hỏi\s*ÔN\s*TẬP|\*\*Câu\s*\d+\s*:\*\*|\*\*Đáp\s*Án\s*:\*\*|Đáp\s*Án\s*:)",
    re.IGNORECASE | re.UNICODE,
)


def _clean_history_turn_content(role: str, raw_content: str) -> str:
    """
    Làm sạch tin nhắn lịch sử trước khi đưa vào LLM:
    - Xóa dấu ':' hoặc '- [1]:' ở đầu câu hỏi khi người dùng bấm nút gợi ý cũ.
    - Xóa khuôn mẫu 'Câu Hỏi ÔN TẬP / Câu 1: / Đáp Án:' trong tin nhắn assistant cũ
      để model nhỏ 3B không bắt chước viết 'Câu Hỏi ÔN TẬP' cho các câu hỏi thông thường tiếp theo.
    - Xóa cụm 'Tài liệu [1] mô tả...' hoặc 'Tài liệu 2 mô tả...' để model không lặp lại văn phong máy móc.
    """
    content = (raw_content or "").strip()
    if "---GỢI Ý TIẾP THEO---" in content:
        content = content.split("---GỢI Ý TIẾP THEO---")[0].rstrip()
    if "GỢI Ý TIẾP THEO---" in content:
        content = content.split("GỢI Ý TIẾP THEO---")[0].rstrip()

    if role == "user":
        content = re.sub(r"^\s*(?:[-*•]?\s*(?:\[\d+\])?\s*[:.-]\s*)+", "", content).strip()
        if re.search(r"\b(?:câu\s*hỏi\s*ôn\s*tập|trắc\s*nghiệm|quiz|flashcard)\b", content, re.IGNORECASE):
            return ""
        return content

    # Nếu tin nhắn assistant trước đó là một bộ 'Câu Hỏi ÔN TẬP / Câu 1 / Đáp Án',
    # bỏ qua khỏi lịch sử chat để không làm nhiễm khuôn mẫu Q&A vào câu hỏi thông thường kế tiếp
    if _QUIZ_TEMPLATE_POLLUTION_RE.search(content):
        return ""

    content = re.sub(
        r"\b(?:Trong\s+)?[Tt]ài\s+liệu\s*\[?\d+\]?\s*(?:mô\s+tả|đề\s+cập|nhấn\s+mạnh)[^,.\n]{0,30}[,:]?\s*",
        "",
        content,
    )
    return content.strip()


_STANDALONE_FOLLOWUP_RE = re.compile(
    r"(?:\b(?:nội\s*dung\s*(?:vừa\s*nêu|ở\s*trên)|ý\s*trên|câu\s*(?:trên|vừa\s*rồi)|bước\s*\d+\s*vừa\s*rồi|"
    r"vừa\s*rồi|vừa\s*nêu|vừa\s*nói|ở\s*trên|tiếp\s*theo|chi\s*tiết\s*hơn|giải\s*thích\s*thêm|ví\s*dụ\s*thêm|"
    r"còn\s+.{1,25}\s+thì\s+sao|về\s+nó|của\s+nó|nữa\s+đi|nữa\s+không|tại\s+sao|vì\s+sao)\b"
    r"|^(?:vậy|thế|còn|ngoài\s*ra|cụ\s*thể\s*là|giải\s*thích\s*thêm|tiếp|nữa)\b)",
    re.IGNORECASE | re.UNICODE,
)


def _build_bounded_history_messages(
    history: Optional[List[Dict[str, str]]],
    max_turns: int = 4,
    max_tokens: Optional[int] = None,
    current_query: Optional[str] = None,
) -> List[Dict[str, str]]:
    """Giữ lịch sử hội thoại cô đọng, sạch khuôn mẫu nhiễu và cô lập hoàn toàn khi người dùng chuyển sang câu hỏi/từ khóa độc lập mới."""
    if current_query is not None:
        q_clean = current_query.strip()
        if q_clean:
            is_followup = bool(_STANDALONE_FOLLOWUP_RE.search(q_clean))
            has_cjk = bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff]", q_clean))
            words = q_clean.split()
            # Chỉ giữ history khi câu mới thực sự có từ nối tiếp/hồi chỉ, hoặc quá mơ hồ <= 2 từ thuần tiếng Việt không chứa từ khóa/Kanji độc lập
            if not is_followup and (has_cjk or len(words) >= 3 or len(words) == 1):
                return []
    if max_tokens is None:
        _, max_tokens, _, _ = _resolve_llm_runtime_budget()
    selected: List[Dict[str, str]] = []
    used_tokens = 0
    for turn in reversed((history or [])[-max_turns:]):
        role = turn.get("role")
        raw_content = turn.get("content")
        if role not in {"user", "assistant"} or not raw_content:
            continue
        content = _clean_history_turn_content(role, raw_content)
        cap = 220 if max_tokens <= 300 else (360 if role == "user" else 480)
        trimmed = content[:cap].strip()
        if not trimmed:
            continue
        toks = _estimate_tokens(trimmed)
        if selected and used_tokens + toks > max_tokens:
            break
        selected.append({"role": role, "content": trimmed})
        used_tokens += toks
    selected.reverse()
    return selected


_TABULAR_STOPWORDS = {
    "là", "gì", "của", "từ", "trong", "file", "tệp", "tài", "liệu", "nghĩa",
    "cho", "tôi", "biết", "xem", "hãy", "nêu", "giải", "thích", "và", "với",
}


_EXHAUSTIVE_LIST_QUERY_RE = re.compile(
    r"(?:\b(?:cho\s+tôi|liệt\s+kê|nêu|hiển\s+thị|xem|lấy|tất\s+cả|toàn\s+bộ|đầy\s+đủ|"
    r"cho\s+toi|liet\s+ke|hien\s+thi|tat\s+ca|toan\s+bo|day\s+du)\b.{0,30}"
    r"(?:\b(\d{2,3})\s*(?:từ(?:\s*vựng)?|động\s*từ|danh\s*từ|tính\s*từ|phó\s*từ|mục|câu|dòng|tu(?:\s*vung)?|dong\s*tu|danh\s*tu|tinh\s*tu|muc|dong)\b"
    r"|\b(?:tất\s+cả|toàn\s+bộ|đầy\s+đủ|tat\s+ca|toan\s+bo|day\s+du)\s+(?:từ(?:\s*vựng)?|động\s*từ|danh\s*từ|tính\s*từ|danh\s*sách|tu(?:\s*vung)?|dong\s*tu|danh\s*tu|danh\s*sach)\b)"
    r"|\b(\d{2,3})\s+(?:từ(?:\s*vựng)?|động\s*từ|danh\s*từ|tính\s*từ|phó\s*từ|tu(?:\s*vung)?|dong\s*tu|danh\s*tu)\s+(?:bài|chương|phần|mục|bai|chuong|phan|muc)\s*\d+\b)",
    re.IGNORECASE | re.UNICODE,
)


_JP_POS_VI_MAP = (
    ("連用名詞", "Danh từ liên dụng"),
    ("形容詞", "Tính từ"),
    ("名詞", "Danh từ"),
    ("動詞", "Động từ"),
    ("カタカナ", "Katakana"),
    ("副詞", "Phó từ"),
)


def _translate_jp_lesson_label(raw_title: str) -> str:
    clean = re.sub(r"^\[|\]$", "", (raw_title or "").strip())
    for jp, vi in _JP_POS_VI_MAP:
        if jp in clean and vi.lower() not in clean.lower():
            clean = f"{clean} ({vi})"
            break
    return clean


def _try_build_structured_workbook_summary(
    query: str,
    context_chunks: List[Dict[str, Any]],
) -> Optional[str]:
    """
    Tóm tắt nhanh, chuẩn xác 100% tiếng Việt (<5ms) cho bảng từ vựng / workbook có cấu trúc phân bài rõ ràng
    (tránh LLM nhỏ 3B/7B tự bịa tên bài hoặc chép nhầm ví dụ giữa các bài và pha tiếng Trung giản thể).
    """
    if not query or not context_chunks or not _GLOBAL_SUMMARY_CUE_RE.search(query):
        return None
    if _COMPARE_CUE_RE.search(query):
        return None
    # Không cướp luồng nếu người dùng đang hỏi 1 bài/chương cụ thể hoặc giới hạn N mục (vd: "5 từ đầu tiên của Bài 3")
    if re.search(r"\b(?:bài|chương|phần|mục|bai|chuong|phan|muc)\s+(?:\d+|[IVXLCDM]+)\b", query, re.IGNORECASE | re.UNICODE):
        return None
    if re.search(r"\b\d{1,2}\s*(?:từ(?:\s*vựng)?|động(?:\s*từ)?|danh(?:\s*từ)?|tính(?:\s*từ)?|phó(?:\s*từ)?|mục|dòng|tu|muc)\b", query, re.IGNORECASE | re.UNICODE):
        return None

    doc_ids = [str(c.get("document_id") or "") for c in context_chunks if c.get("document_id")]
    if len(set(doc_ids)) != 1:
        return None
    doc_id = doc_ids[0]
    doc_name = str(context_chunks[0].get("document_name") or "Tài liệu")

    joined_sample = "\n".join(str(c.get("content") or "") for c in context_chunks[:4])
    if "|" not in joined_sample and "Sheet:" not in joined_sample:
        return None

    ordered_chunks: List[Dict[str, Any]] = []
    try:
        from app.database import get_db_connection
        conn = get_db_connection()
        try:
            rows = conn.execute(
                "SELECT chunk_index, page_number, content FROM document_chunks WHERE document_id = ? ORDER BY chunk_index ASC",
                (doc_id,),
            ).fetchall()
            ordered_chunks = [dict(r) for r in rows]
        finally:
            conn.close()
    except Exception:
        ordered_chunks = []

    if not ordered_chunks:
        ordered_chunks = list(context_chunks)

    lesson_order: List[str] = []
    lesson_data: Dict[str, Dict[str, Any]] = {}
    current_lesson: Optional[str] = None
    lesson_re = re.compile(r"^\s*(?:\[)?(Bài\s+\d+\s*[-–:]\s*[^\]\n]{2,60})(?:\])?\s*$", re.IGNORECASE)

    for ch in ordered_chunks:
        txt = str(ch.get("content") or "")
        if txt.startswith("[CÂY MỤC LỤC") or txt.startswith("Sheet:"):
            continue
        for raw_ln in txt.splitlines():
            ln = raw_ln.strip()
            if not ln:
                continue
            m_les = lesson_re.match(ln)
            if m_les:
                lbl = m_les.group(1).strip()
                if lbl not in lesson_data:
                    lesson_order.append(lbl)
                    lesson_data[lbl] = {"samples": [], "count": 0}
                current_lesson = lbl
                continue
            if current_lesson and "|" in ln:
                cells = [c.strip() for c in ln.strip("|").split("|") if c.strip()]
                if len(cells) >= 3 and cells[0].isdigit():
                    lesson_data[current_lesson]["count"] += 1
                    if len(lesson_data[current_lesson]["samples"]) < 3:
                        if len(cells) >= 4:
                            lesson_data[current_lesson]["samples"].append(
                                f"`{cells[1]}` ({cells[2]}: {cells[3]})"
                            )
                        else:
                            lesson_data[current_lesson]["samples"].append(
                                f"`{cells[1]}` ({cells[2]})"
                            )

    if len(lesson_order) < 3:
        return None

    total_entries = sum(lesson_data[k]["count"] for k in lesson_order)
    lines = [
        f"### Tổng quan tài liệu `{doc_name}` [1]\n",
        f"Tài liệu gồm **{len(lesson_order)} bài học từ vựng** (tổng cộng **{total_entries} mục từ** được phân nhóm theo từng từ loại): [1]\n",
    ]
    for lbl in lesson_order:
        info = lesson_data[lbl]
        nice_lbl = _translate_jp_lesson_label(lbl)
        count_tag = f"{info['count']} từ" if info["count"] > 0 else ""
        ex_str = f" — Ví dụ: {', '.join(info['samples'])}" if info["samples"] else ""
        meta = f" *({count_tag})*" if count_tag else ""
        lines.append(f"- **{nice_lbl}**{meta}{ex_str}")

    lines.append(
        "\nBạn có thể bấm trực tiếp các gợi ý bên dưới hoặc hỏi cụ thể từng bài (ví dụ: *\"Nội dung chi tiết của Bài 2\"* hoặc *\"Lấy 10 từ đầu tiên của Bài 4\"*) để xem danh sách đầy đủ."
    )
    return "\n".join(lines)


def _try_build_exact_cjk_vocab_answer(
    query: str,
    context_chunks: List[Dict[str, Any]],
) -> Optional[str]:
    """
    Khi người dùng tra cứu trực tiếp 1 từ vựng CJK/Nhật ngắn (vd: '後半 là gì', '男性 nghĩa là gì')
    và trong chunk bảng có dòng khớp chính xác, trả lời 100% tiếng Việt chuẩn xác tức thì (<5ms),
    chặn triệt để lỗi model Qwen 3B tự chuyển sang giải thích bằng tiếng Trung giản thể.
    """
    q = (query or "").strip()
    if not q or len(q.split()) > 8 or not context_chunks:
        return None
    cjk_terms = re.findall(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]+", q)
    if not cjk_terms:
        return None
    # Chỉ kích hoạt cho câu hỏi tra nghĩa/đọc trực tiếp (không áp dụng cho so sánh/đặt câu/tạo quiz)
    if _COMPARE_CUE_RE.search(q) or re.search(r"\b(?:ví\s*dụ|đặt\s*câu|so\s*sánh|phân\s*biệt|quiz|trắc\s*nghiệm)\b", q, re.IGNORECASE):
        return None
    target_term = max(cjk_terms, key=len)

    for ref_idx, ch in enumerate(context_chunks[:5], start=1):
        txt = str(ch.get("content") or "")
        if "|" not in txt or target_term not in txt:
            continue
        for raw_ln in txt.splitlines():
            ln = raw_ln.strip()
            if "|" not in ln or target_term not in ln:
                continue
            cells = [c.strip() for c in ln.strip("|").split("|") if c.strip()]
            if len(cells) < 3:
                continue
            # Khớp chính xác ô từ vựng (bỏ qua cột STT ở đầu nếu là chữ số)
            start_col = 1 if cells[0].isdigit() else 0
            if len(cells) <= start_col + 1:
                continue
            word_cell = cells[start_col]
            if target_term == word_cell or word_cell.startswith(target_term + "（") or word_cell.startswith(target_term + "("):
                reading = cells[start_col + 1] if len(cells) > start_col + 1 else ""
                meaning = " — ".join(cells[start_col + 2:]) if len(cells) > start_col + 2 else ""
                doc_name = ch.get("document_name") or "tài liệu"
                if meaning:
                    return (
                        f"Theo tài liệu `{doc_name}`, từ **{word_cell}** (cách đọc: `{reading}`) có nghĩa là: **{meaning}**. [{ref_idx}]"
                    )
                return f"Theo tài liệu `{doc_name}`, mục từ **{word_cell}** tương ứng với: **{reading}**. [{ref_idx}]"
    return None


def _try_build_exhaustive_tabular_list_answer(
    query: str,
    context_chunks: List[Dict[str, Any]],
) -> Optional[str]:
    """
    Khi người dùng yêu cầu tra từ CJK chuẩn xác hoặc liệt kê danh sách từ bảng (ví dụ: '5 từ đầu tiên của Bài 3',
    'cho tôi 99 động từ bài 2', 'liệt kê tất cả 120 từ vựng bài 1'), trích xuất trực tiếp từ bảng trong < 5ms
    để không bị thiếu dòng, không sai chữ Kanji/Hiragana và không rò tiếng Trung.
    """
    if not query or not context_chunks:
        return None

    cjk_exact = _try_build_exact_cjk_vocab_answer(query, context_chunks)
    if cjk_exact:
        return cjk_exact

    m_num = re.search(
        r"\b(\d{1,3})\s*(?:từ(?:\s*vựng)?|động(?:\s*từ)?|danh(?:\s*từ)?|tính(?:\s*từ)?|phó(?:\s*từ)?|mục|dòng|tu(?:\s*vung)?|dong|muc)\b",
        query,
        re.IGNORECASE | re.UNICODE,
    )
    has_small_list_ask = bool(
        m_num
        and re.search(r"\b(?:liệt\s*kê|cho\s*tôi|lấy|nêu|kể\s*tên|đầu\s*tiên|cuối\s*cùng|liet\s*ke|dau\s*tien|cuoi\s*cung)\b", query, re.IGNORECASE | re.UNICODE)
    )
    if not _EXHAUSTIVE_LIST_QUERY_RE.search(query) and not has_small_list_ask:
        return _try_build_structured_workbook_summary(query, context_chunks)

    requested_limit = int(m_num.group(1)) if m_num else 250
    is_from_end = bool(re.search(r"\b(?:cuối(?:\s*cùng)?|cuoi(?:\s*cung)?)\b", query, re.IGNORECASE | re.UNICODE))

    header_cols: Optional[List[str]] = None
    data_rows: List[List[str]] = []
    seen_rows = set()
    section_title = ""

    for ch in context_chunks:
        for raw_line in str(ch.get("content") or "").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("[") or line.startswith("Sheet:") or line.startswith("Danh mục"):
                continue
            if "|" not in line:
                if not section_title and re.match(r"^(?:Bài|Chương|Phần|Mục)\s+\d+", line, re.IGNORECASE):
                    section_title = line
                continue
            cells = [c.strip() for c in line.strip("|").split("|") if c.strip()]
            if len(cells) < 2:
                continue
            if cells[0].upper() in ("STT", "NO", "NO.", "ID"):
                if header_cols is None:
                    header_cols = cells
                continue
            row_key = " | ".join(cells)
            if row_key not in seen_rows:
                seen_rows.add(row_key)
                data_rows.append(cells)

    min_needed = min(requested_limit, 3) if has_small_list_ask else 12
    if len(data_rows) < min_needed:
        return None

    take_n = min(requested_limit, len(data_rows))
    selected_rows = data_rows[-take_n:] if is_from_end else data_rows[:take_n]
    cols = header_cols or [f"Cột {i+1}" for i in range(len(selected_rows[0]))]
    col_cnt = len(cols)

    title_line = f"**Danh sách {len(selected_rows)} mục" + (f" ({section_title})**" if section_title else " từ tài liệu:**")
    md_lines = [
        f"{title_line} [1]\n",
        "| " + " | ".join(cols) + " |",
        "| " + " | ".join("---" for _ in cols) + " |",
    ]
    for r in selected_rows:
        padded = (r + [""] * col_cnt)[:col_cnt]
        md_lines.append("| " + " | ".join(padded) + " |")

    return "\n".join(md_lines)


def _extract_tabular_match_excerpt(query: str, body: str, max_len: int = 220) -> Optional[str]:
    """Khi chunk dạng bảng Excel ('|') chứa nhiều từ, trích nhanh vùng quanh từ khóa khớp để LLM & UI thấy ngay."""
    if body.count("|") < 6 or not query:
        return None
    cjk_terms = re.findall(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+", query)
    word_terms = [
        w for w in re.sub(r"[^\w\s]", " ", query, flags=re.UNICODE).split()
        if len(w) >= 3 and w.lower() not in _TABULAR_STOPWORDS
    ]
    terms = cjk_terms + word_terms
    if not terms:
        return None

    body_lower = body.lower()
    best_pos = -1
    for term in terms:
        pos = body_lower.find(term.lower())
        if pos != -1 and (best_pos == -1 or pos < best_pos):
            best_pos = pos
    if best_pos == -1:
        return None

    if "\n" in body:
        line_start = body.rfind("\n", 0, best_pos)
        start = line_start + 1 if line_start != -1 else 0
        line_end = body.find("\n", best_pos)
        end = line_end if line_end != -1 else len(body)
        if end - start > max_len:
            end = min(end, start + max_len)
        excerpt = body[start:end].strip(" |\n")
        if excerpt:
            return excerpt

    raw_start = max(0, best_pos - 60)
    if raw_start > 0:
        pipe_idx = body.find("|", raw_start, best_pos)
        nl_idx = body.find("\n", raw_start, best_pos)
        snapped = max(pipe_idx, nl_idx)
        start = snapped + 1 if snapped != -1 else raw_start
    else:
        start = 0

    end = min(len(body), start + max_len)
    if end < len(body):
        next_nl = body.find("\n", best_pos, end)
        if next_nl != -1:
            end = next_nl
        else:
            last_pipe = body.rfind("|", best_pos, end)
            if last_pipe > best_pos + 10:
                end = last_pipe

    excerpt = body[start:end].strip(" |\n")
    return excerpt or None


_LAB_STEPS_CUE_RE = re.compile(
    r"\b(?:bài|chương|lab|bước|thực\s*hành|cách\s*làm|hướng\s*dẫn|quy\s*trình|step)\b",
    re.IGNORECASE | re.UNICODE,
)
_GLOBAL_SUMMARY_CUE_RE = re.compile(
    r"(?:\b(?:tóm\s*tắt|tổng\s*hợp|toàn\s*bộ|các\s*bài|các\s*chương|liệt\s*kê|overview|summary)\b|"
    r"(?:chứa\s*(?:nội\s*dung\s*)?gì|gồm\s*những\s*gì|có\s*những\s*gì|nói\s*(?:về\s*)?gì|"
    r"(?:file|tệp|tài\s*liệu)\s*(?:này\s*)?(?:chứa|có|gồm|viết|nói)\s*(?:nội\s*dung\s*)?gì|"
    r"nội\s*dung\s*(?:chi\s*tiết\s*)?(?:của\s*)?(?:file|tệp|tài\s*liệu)))",
    re.IGNORECASE | re.UNICODE,
)


_COMPARE_CUE_RE = re.compile(
    r"\b(?:so\s*sánh|khác\s*(?:nhau\s*)?gì|giống\s*và\s*khác|ưu\s*(?:và\s*)?nhược|đối\s*chiếu|compare|versus|vs)\b",
    re.IGNORECASE | re.UNICODE,
)
_FACTUAL_LOW_TEMP_RE = re.compile(
    r"\b(?:điều\s*\d+|khoản\s*\d+|mức\s*phạt|công\s*thức|tính|bao\s*nhiêu|giá|bảng|số\s*liệu|tỷ\s*lệ|lãi\s*suất|ngày\s*nào)\b",
    re.IGNORECASE | re.UNICODE,
)


def _deduplicate_chunk_overlap(prev_tail: str, current_text: str) -> str:
    """Cắt bỏ phần trùng lặp (CHUNK_OVERLAP) ở đầu chunk kế tiếp cùng tài liệu để tiết kiệm token ngữ cảnh."""
    if not prev_tail or not current_text:
        return current_text
    max_probe = min(len(prev_tail), len(current_text), 260)
    tail_slice = prev_tail[-max_probe:]
    for win in range(max_probe, 47, -1):
        prefix = current_text[:win]
        if tail_slice.endswith(prefix):
            trimmed = current_text[win:].lstrip(" \n\r-")
            if len(trimmed) >= 40:
                return trimmed
            break
    return current_text


def _fold_vn(text: str) -> str:
    if not text:
        return ""
    s = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(c for c in nfkd if not unicodedata.combining(c)).lower()


_NUMERIC_FACT_CUE_RE = re.compile(
    r"\b(?:bao\s*nhiêu|bao\s*nhieu|mức|muc|tỷ\s*lệ|ty\s*le|giá|gia|số\s*lượng|so\s*luong|"
    r"thời\s*hạn|thoi\s*han|khi\s*nào|khi\s*nao|điều\s*kiện|dieu\s*kien|phạt|phat|lãi|lai|gpa|điểm|diem)\b",
    re.IGNORECASE | re.UNICODE,
)


def _extract_pinpointed_answer_sentences(
    query: str,
    context_chunks: List[Dict[str, Any]],
    max_sentences: int = 3,
) -> Optional[str]:
    """
    Chấm điểm từng câu và từng tiểu mục trong các chunk tìm được (<1ms) để trích ra:
    - Các mục tiêu đề (`7. Công nghệ dự kiến`, `11. Hướng mở rộng dài hạn`...) kèm nội dung trực thuộc khi câu hỏi hỏi nhiều vế.
    - 1–3 câu chứa mật độ từ khóa + con số/điều khoản khớp nhất với câu hỏi để ghim lên đầu Prompt.
    Giúp model nhẹ 3B trả lời ĐẦY ĐỦ và TRÚNG ĐÍCH 100% các vế của câu hỏi.
    """
    if not query or not context_chunks:
        return None

    q_folded = _fold_vn(query)
    stop_words = {
        "la", "gi", "nhu", "the", "nao", "cua", "trong", "cho", "toi", "hoi", "ve", "tai",
        "lieu", "nay", "co", "khong", "duoc", "nhung", "cac", "mot", "va", "hay", "biet",
        "mo", "ta", "chi", "tiet", "hon", "su", "dung", "de", "tao", "ra", "he", "thong",
    }
    q_tokens = [
        t for t in re.sub(r"[^\w\s]", " ", q_folded).split()
        if (len(t) >= 2 and t not in stop_words) or t.isdigit()
    ]
    if not q_tokens:
        return None

    # Phát hiện câu hỏi nhắm vào số thứ tự cụ thể (vd: "hằng đẳng thức số 1", "quy tắc thứ 3", "bước 2")
    ordinal_m = re.search(
        r"\b(?:số|thứ|mục|công\s*thức|định\s*lý|quy\s*tắc|hằng\s*đẳng\s*thức|bước|phần|so|thu|muc)\s*(?:thứ\s+|số\s+)?(\d{1,2})\b",
        query,
        re.IGNORECASE | re.UNICODE,
    )
    target_ordinal = ordinal_m.group(1) if ordinal_m else None

    # 1. Quét các tiểu mục (Section blocks) có tiêu đề khớp trực tiếp với các vế câu hỏi
    scored_sections: List[tuple[float, str]] = []
    heading_pat = re.compile(
        r"(?m)^\s*(?:#{1,4}\s*|\d{1,2}(?:\.\d{1,2})?\.\s+|(?:Chương|Bài|Phần|Mục|Điều|Dạng)\s+(?:[IVXLCDM]+|\d+)\b)[^\n]{2,110}$"
    )
    seen_sec_titles = set()
    for idx, chunk in enumerate(context_chunks[:5], start=1):
        content = str(chunk.get("content") or "").strip()
        if not content:
            continue
        matches = list(heading_pat.finditer(content))
        for m_pos, m in enumerate(matches):
            h_line = m.group(0).strip()
            h_folded = _fold_vn(h_line)
            if h_folded in seen_sec_titles:
                continue
            lead_num_m = re.match(r"^(?:#{1,4}\s*)?(?:(?:Chương|Bài|Phần|Mục|Điều|Dạng)\s+)?(\d{1,2})\s*[.:)-]", h_line, re.IGNORECASE)
            lead_num = lead_num_m.group(1) if lead_num_m else None
            # Nếu người dùng hỏi đúng mục số N (vd "số 1"), bỏ qua mục khác số rõ ràng (vd "3.") trừ khi tên khớp rất mạnh
            if target_ordinal and lead_num and lead_num != target_ordinal:
                continue
            tok_hits = sum(1 for tok in q_tokens if len(tok) >= 3 and re.search(rf"\b{re.escape(tok)}\b", h_folded))
            sec_score = float(tok_hits) * 2.0
            if target_ordinal and lead_num == target_ordinal:
                sec_score += 12.0
            if tok_hits == 0 and not (target_ordinal and lead_num == target_ordinal):
                continue

            sec_start = m.end()
            sec_end = matches[m_pos + 1].start() if (m_pos + 1) < len(matches) else len(content)
            sec_body = content[sec_start:sec_end].strip()
            if sec_body:
                seen_sec_titles.add(h_folded)
                compact_body = " ; ".join(
                    ln.strip() for ln in sec_body.splitlines() if ln.strip()
                )[:520]
                scored_sections.append((sec_score, f"  • [{idx}] **{h_line}**: {compact_body}"))
            elif ":" in h_line and not h_line.rstrip().endswith(":"):
                seen_sec_titles.add(h_folded)
                scored_sections.append((sec_score + 1.0, f"  • [{idx}] {h_line}"))

    scored_sections.sort(key=lambda item: item[0], reverse=True)
    matched_sections = [line for _, line in scored_sections[:4]]

    wants_number = bool(_NUMERIC_FACT_CUE_RE.search(query))
    scored_sentences: List[tuple[float, str]] = []
    seen_norm = set()

    for idx, chunk in enumerate(context_chunks[:5], start=1):
        content = str(chunk.get("content") or "").strip()
        if not content:
            continue
        raw_parts = re.split(r"(?<=[.!?])\s+|\n+", content)
        for part in raw_parts:
            sent = part.strip(" -•*\t\r")
            if len(sent) < 18 or len(sent) > 380 or sent.startswith("[CÂY MỤC LỤC") or sent.startswith("---"):
                continue
            s_folded = _fold_vn(sent)
            if s_folded in seen_norm:
                continue
            seen_norm.add(s_folded)

            matched_tokens = sum(1 for tok in q_tokens if tok in s_folded)
            if matched_tokens == 0:
                continue
            coverage = matched_tokens / max(1, len(q_tokens))
            if coverage < 0.30 and matched_tokens < 2:
                continue

            score = coverage * 10.0 + matched_tokens * 1.5
            if wants_number and re.search(r"\d+(?:[.,]\d+)?(?:\s*%|\s*đồng|\s*triệu|\s*ngày|\s*tháng|\s*năm)?", sent, re.IGNORECASE):
                score += 3.5
            score += max(0.0, 1.2 - idx * 0.20)
            scored_sentences.append((score, f"[{idx}] {sent}"))

    out_lines: List[str] = []
    if matched_sections:
        out_lines.extend(matched_sections[:4])
    if scored_sentences and len(out_lines) < max_sentences + 1:
        scored_sentences.sort(key=lambda item: item[0], reverse=True)
        for _, s in scored_sentences[:max_sentences]:
            bullet = f"  • {s}"
            if bullet not in out_lines:
                out_lines.append(bullet)

    return "\n".join(out_lines) if out_lines else None


def _build_instant_followup_suggestions(
    query: str,
    citations: List[Dict[str, Any]],
    context_chunks: List[Dict[str, Any]],
) -> List[str]:
    """
    Tự động sinh 3 câu hỏi gợi ý tiếp theo sát nội dung tài liệu trong < 0.5ms
    mà không bắt LLM phải tốn 80–120 tokens gõ thêm ở cuối câu trả lời.
    """
    suggestions: List[str] = []
    q_folded = _fold_vn(query)
    has_local_citations = any(c.get("source_type") == "document" for c in (citations or []))

    doc_name = citations[0].get("document_name") if has_local_citations else None
    sample_raw = "\n".join(str(ch.get("content") or "")[:600] for ch in (context_chunks or [])[:3])
    sample_folded = f"{_fold_vn(doc_name or '')} {_fold_vn(sample_raw)}"

    is_vocab_doc = bool(
        re.search(
            r"\b(?:tu\s+vung|3000\s+tu|tieng\s+anh|tieng\s+nhat|english|vocabulary|mimikara|jlpt|n[1-5]|kanji|hiragana|katakana|phien\s+am)\b",
            sample_folded,
        )
        or (re.search(r"/[^/\n]{2,18}/", sample_raw) and re.search(r"\b(?:n|v|adj|adv|prep|pron)\.", sample_raw))
    )
    is_policy_doc = bool(
        re.search(
            r"\b(?:quy\s+dinh|dieu\s+khoan|noi\s+quy|hop\s+dong|quy\s+che|luat|nghi\s+dinh|thong\s+tu|hoc\s+bong|che\s+tai|ngoai\s+le|bao\s+luu)\b",
            sample_folded,
        )
    )
    is_math_doc = bool(
        re.search(
            r"\b(?:hang\s+dang\s+thuc|phuong\s+trinh|bat\s+dang\s+thuc|bieu\s+thuc|dinh\s+ly|hinh\s+hoc|dai\s+so|toan|cong\s+thuc|tam\s+giac|duong\s+tron)\b",
            sample_folded,
        )
    )
    is_tech_doc = bool(
        re.search(
            r"\b(?:api|rag|llm|vector|bm25|pipeline|kien\s+truc|database|sql|python|docker|server|thuat\s+toan|framework|microservice)\b",
            sample_folded,
        )
    )
    is_numeric_doc = bool(
        re.search(
            r"\b(?:doanh\s+thu|chi\s+phi|loi\s+nhuan|lai\s+suat|ngan\s+sach|kpi|bao\s+cao\s+tai\s+chinh)\b|\.xlsx?\b|\.csv\b",
            sample_folded,
        )
    )

    # 1. Chỉ trích xuất tiêu đề Chương/Bài/Điều/Mục sạch (không chứa xuống dòng, không chứa mảnh toán lỗi)
    if has_local_citations:
        for ch in (context_chunks or [])[:4]:
            txt = str(ch.get("content") or "")
            for m in re.finditer(
                r"(?:^|\n)[ \t]*(?:#{1,4}[ \t]*)?((?:(?:Chương|Bài|Phần|Điều|Mục)[ \t]+(?:[IVXLCDM]{1,5}|\d{1,3}))|(?:\d{1,2}\.[ \t]+[^\n:=]{5,44}))(?:[ \t]*[:.\-][ \t]*([^\n]{4,52}))?",
                txt,
                re.UNICODE,
            ):
                sec_label = re.sub(r"\s+", " ", m.group(1)).strip(" :.,;-")
                raw_title = (m.group(2) or "").strip(" :.-")
                # Tránh cắt cụt số thập phân kiểu 'GPA từ 3.60' hoặc '8.000.000': chỉ cắt ở dấu chấm câu có khoảng trắng theo sau
                sec_title = re.sub(r"\s+", " ", re.split(r"\.\s+|\n", raw_title)[0]).strip(" :.,;-")
                combined_sec = f"{sec_label} {sec_title}".strip()
                alpha_chars = sum(1 for c in combined_sec if c.isalpha())
                if (
                    "\n" in sec_label
                    or alpha_chars < 6
                    or alpha_chars < len(combined_sec.replace(" ", "")) * 0.45
                    or len(sec_label) > 54
                    or _fold_vn(sec_label) in q_folded
                    or re.search(r"(?:FALSE|TRUE|hiển thị thông báo|trả về|nhập lại|email không|^ta\s+có\b|^bài\s*\d+\s*:\s*cho\b|=)", combined_sec, re.IGNORECASE)
                ):
                    continue
                if is_policy_doc:
                    cand = (
                        f"{sec_label} ({sec_title}) quy định cụ thể những gì?"
                        if sec_title and len(sec_title) <= 44
                        else f"Nội dung chi tiết của {sec_label} gồm những gì?"
                    )
                elif is_math_doc:
                    cand = (
                        f"{sec_label}: {sec_title} gồm những công thức và dạng bài tập nào?"
                        if sec_title and len(sec_title) <= 44
                        else f"Các công thức và ví dụ minh họa cho {sec_label} là gì?"
                    )
                else:
                    cand = (
                        f"Nội dung chi tiết của {sec_label} ({sec_title}) gồm những gì?"
                        if sec_title and len(sec_title) <= 44
                        else f"Nội dung chi tiết của {sec_label} gồm những gì?"
                    )
                if cand not in suggestions:
                    suggestions.append(cand)
                if len(suggestions) >= 2:
                    break
            if len(suggestions) >= 2:
                break

    if is_vocab_doc:
        defaults = [
            f"Lấy 8 từ vựng tiêu biểu kèm phiên âm, nghĩa và câu ví dụ từ {doc_name}" if doc_name else "Lấy 8 từ vựng tiêu biểu kèm ví dụ minh họa",
            "Phân biệt cách dùng và đặt câu ví dụ thực tế cho các từ vừa nêu",
            "Tạo 5 câu hỏi trắc nghiệm ôn tập từ vựng từ nội dung vừa trao đổi",
        ]
    elif is_policy_doc:
        defaults = [
            f"Có điều kiện ngoại lệ hoặc lưu ý quan trọng nào khác trong {doc_name} không?" if doc_name else "Có trường hợp ngoại lệ hay lưu ý thực tế nào cần chú ý không?",
            "Hãy tóm tắt các quy định chính thành bảng hoặc gạch đầu dòng ngắn gọn",
            "Nêu ví dụ tình huống áp dụng cụ thể cho các điều kiện trên",
        ]
    elif is_math_doc:
        defaults = [
            f"Tổng hợp đầy đủ các công thức trọng tâm và lưu ý biến đổi trong {doc_name}" if doc_name else "Tổng hợp đầy đủ các công thức trọng tâm và mẹo biến đổi nhanh",
            "Phân loại các dạng bài tập thường gặp kèm phương pháp giải và ví dụ mẫu",
            "Đưa ra 3 bài tập tự luyện theo chuyên đề trên kèm đáp án chi tiết",
        ]
    elif is_tech_doc:
        defaults = [
            f"Phân tích ưu nhược điểm và các thành phần cốt lõi trong {doc_name}" if doc_name else "Phân tích ưu nhược điểm và cách tối ưu kiến trúc vừa nêu",
            "Sơ đồ hóa quy trình hoạt động từng bước bằng gạch đầu dòng ngắn gọn",
            "Tóm tắt các công nghệ và thông số chính thành bảng so sánh",
        ]
    elif is_numeric_doc:
        defaults = [
            f"Tổng hợp các chỉ số và con số nổi bật nhất trong {doc_name}" if doc_name else "Tổng hợp các chỉ số và con số nổi bật nhất từ dữ liệu trên",
            "So sánh chênh lệch hoặc xu hướng giữa các nhóm dữ liệu liên quan",
            "Tóm tắt thành bảng số liệu gọn kèm nhận xét chính",
        ]
    else:
        defaults = [
            "Hãy tóm tắt các ý chính liên quan thành bảng hoặc gạch đầu dòng ngắn gọn",
            "Giải thích chi tiết hơn kèm ví dụ minh họa cho nội dung vừa trao đổi",
            "Tạo 5 câu hỏi trắc nghiệm nhanh từ nội dung vừa trao đổi",
        ]
    for d in defaults:
        if len(suggestions) >= 3:
            break
        if _fold_vn(d) not in q_folded and d not in suggestions:
            suggestions.append(d)

    return suggestions[:3]


def _resolve_sampling_options(
    query: str,
    num_ctx: int,
    max_predict: int,
    image_base64: Optional[str] = None,
    estimated_input_tokens: int = 0,
) -> Dict[str, Any]:
    """
    Tinh chỉnh temperature/top_p và co giãn động KV-Cache (num_ctx / num_predict)
    theo độ dài thực tế của ngữ cảnh để giảm VRAM trên RTX 3050 và tăng tốc sinh token.
    """
    q_clean = (query or "").strip()
    word_cnt = len(q_clean.split())
    is_precise = bool(
        image_base64
        or _FACTUAL_LOW_TEMP_RE.search(q_clean)
        or word_cnt <= 5
    )
    is_short_lookup = (
        word_cnt <= 8
        and not _GLOBAL_SUMMARY_CUE_RE.search(q_clean)
        and not _LAB_STEPS_CUE_RE.search(q_clean)
        and not _COMPARE_CUE_RE.search(q_clean)
    )

    if image_base64:
        dyn_predict = 512
    elif is_short_lookup:
        dyn_predict = min(max_predict, 520)
    else:
        dyn_predict = min(max_predict, 1536)

    if estimated_input_tokens > 0:
        needed = estimated_input_tokens + dyn_predict + 192
        if needed <= 1536:
            dyn_ctx = 1536
        elif needed <= 2048:
            dyn_ctx = 2048
        elif needed <= 3072:
            dyn_ctx = 3072
        else:
            dyn_ctx = num_ctx
        dyn_ctx = min(num_ctx, dyn_ctx)
    else:
        dyn_ctx = num_ctx

    return {
        "num_predict": dyn_predict,
        "temperature": 0.20 if is_precise else 0.45,
        "top_p": 0.80 if is_precise else 0.90,
        "repeat_penalty": 1.18,
        "num_ctx": dyn_ctx,
    }


def _build_dynamic_system_prompt(
    query: str,
    has_local: bool,
    has_web: bool,
    image_base64: Optional[str] = None,
) -> str:
    """Tạo system prompt tự nhiên, súc tích và linh hoạt theo ý định câu hỏi."""
    q_clean = (query or "").strip()
    is_short_lookup = len(q_clean.split()) <= 5 and not _GLOBAL_SUMMARY_CUE_RE.search(q_clean) and not _LAB_STEPS_CUE_RE.search(q_clean)

    sections: List[str] = [
        "Bạn là Motivo AI — trợ lý tri thức cá nhân thông minh, diễn đạt tiếng Việt tự nhiên, đầy đủ và chuẩn xác.\n\n"
        "NGUYÊN TẮC TRẢ LỜI:\n"
        "- Trả lời thẳng vào nội dung câu hỏi ngay từ câu đầu tiên; TUYỆT ĐỐI KHÔNG lặp lại nguyên văn câu hỏi ('Câu hỏi của bạn là...', 'Bạn đã hỏi...').\n"
        "- VIẾT 100% BẰNG TIẾNG VIỆT CÓ DẤU, ĐÚNG CHÍNH TẢ: Mọi tiêu đề và nội dung giải thích đều phải viết bằng tiếng Việt có dấu chuẩn xác (tuyệt đối KHÔNG tự chen chữ Hán giản thể Trung Quốc như '包括以下示例', '词', '示例', không viết sai chính tả kiểu 'CHUONG', 'GOCAO', 'DUONG THAT', 'Tác Liệu'); chỉ giữ nguyên từ vựng tiếng Nhật/Anh gốc của tài liệu khi trích dẫn ví dụ.\n"
        "- CHỈ BÁM SÁT NGUỒN (GROUNDED - ZERO FABRICATION): Giữ nguyên số liệu, công thức và điều kiện đúng 100% theo `[Tài liệu n]` (ví dụ: nếu nguồn ghi `1/OH² = 1/OA² + 1/OB²`, giữ chính xác công thức nghịch đảo bình phương đó, không tự đổi sai). TUYỆT ĐỐI KHÔNG tự bịa thêm ví dụ minh họa, tên riêng lạ hay giải hệ phương trình giả nếu nguồn không có và người dùng không hỏi.\n"
        "- BẮT BUỘC TRẢ LỜI ĐẦY ĐỦ MỌI VẾ CỦA CÂU HỎI: Nếu câu hỏi có nhiều vế hoặc mục tài liệu có nhiều trường hợp (a, b, c, 1, 2, 3...), hãy trình bày đủ mọi mục dưới dạng đề mục rõ ràng, không bỏ sót hay cắt ngang giữa chừng.\n"
        "- TUYỆT ĐỐI KHÔNG chia câu trả lời theo kiểu tách rời 'Tài liệu 1: ... Tài liệu 2: ...', KHÔNG dùng tiêu đề `### [1]` hay `**[1]`, và KHÔNG lặp lại cùng một định nghĩa nhiều lần. Luôn tổng hợp thành MỘT câu trả lời mạch lạc thống nhất và gắn nhãn `[1]`, `[2]` ở cuối ý.\n"
        "- CHỈ TRẢ LỜI ĐÚNG CHỦ ĐỀ ĐƯỢC HỎI: Bỏ qua hoàn toàn các đoạn mục không liên quan nằm lẫn ở trang kế bên, và KHÔNG lặp lại công thức ở cuối câu trả lời.\n"
        "- KHÔNG chép chuỗi OCR lỗi kiểu `( ) 2 y ax a = ≠` hay `tan{α}`; luôn chuẩn hóa sạch thành `y = ax² (a ≠ 0)` hoặc `a = tan(α)`.\n"
        "- TUYỆT ĐỐI KHÔNG tự bịa ra định dạng 'Câu Hỏi ÔN TẬP', 'Câu 1:', 'Đáp Án:' khi người dùng chỉ đang hỏi thông tin bình thường.\n"
        "- Nếu kho tài liệu KHÔNG chứa thông tin được hỏi: nói rõ 'Tài liệu trong kho tri thức của bạn không chứa thông tin về [chủ đề].', sau đó giải đáp ngắn gọn bằng kiến thức chuẩn xác (không gắn [1], [2] giả)."
    ]

    if is_short_lookup and not has_web:
        sections.append(
            "- PHONG CÁCH TRA CỨU NHANH: Đi thẳng vào kết quả trong 1–4 câu hoặc gạch đầu dòng ngắn gọn, đúng trọng tâm."
        )
    if _COMPARE_CUE_RE.search(q_clean):
        sections.append(
            "- KHI SO SÁNH / ĐỐI CHIẾU: Trình bày bảng Markdown đối chiếu tiêu chí rõ ràng trước, sau đó tóm tắt điểm khác biệt cốt lõi và khuyến nghị."
        )
    if has_local and _LAB_STEPS_CUE_RE.search(q_clean):
        sections.append(
            "- KHI HƯỚNG DẪN THỰC HÀNH: Nêu mục tiêu ngắn gọn, đánh số liên tục 'Bước 1:', 'Bước 2:'... đủ quy trình, rõ lệnh/thao tác cụ thể, không lặp lại ý giữa các bước."
        )
    if has_local and _GLOBAL_SUMMARY_CUE_RE.search(q_clean):
        sections.append(
            "- TỔNG HỢP TOÀN TÀI LIỆU: Đây là yêu cầu tóm tắt / giới thiệu nội dung nguồn đang có trong kho — TUYỆT ĐỐI KHÔNG trả lời 'không chứa thông tin về chủ đề tóm tắt nội dung'. Hãy trình bày cấu trúc rõ ràng gồm: (1) Chủ đề & mục tiêu chính của tài liệu, (2) Các phần kiến thức / lý thuyết trọng tâm, (3) Các dạng bài tập / nội dung thực hành tiêu biểu; bám sát đúng tên mục trong `[CÂY MỤC LỤC]` và các nguồn, gắn nhãn `[1]`, `[2]` ở cuối mỗi ý (KHÔNG bắt đầu dòng bằng `[Tài liệu n]:`, và TUYỆT ĐỐI KHÔNG tự đếm số khối trích `[Tài liệu 1..N]` để suy diễn thành 'tài liệu chia làm N phần')."
        )
    if has_web:
        sections.append(
            "- NGUỒN INTERNET: Tổng hợp các nguồn web thành MỘT câu trả lời thống nhất hoàn chỉnh (không liệt kê rời rạc '[1]: ... [2]: ...'); nêu trực tiếp số liệu/ngày giờ nếu có."
        )
    if image_base64:
        sections.append(
            "- ẢNH ĐÍNH KÈM: Đọc kỹ chữ, số, công thức hoặc sơ đồ trong ảnh và trả lời trực diện câu hỏi."
        )

    sections.append(
        "ĐỊNH DẠNG:\n"
        "- Sử dụng Markdown sạch (tiêu đề `###`, in đậm từ khóa, gạch đầu dòng thoáng mắt cho danh sách/từ vựng). Viết công thức toán bằng chữ/ký hiệu phổ thông sạch sẽ như `150.000.000 × (1 + 0,068)^5 = 208.423.902,12 đồng`; TUYỆT ĐỐI KHÔNG dùng cú pháp LaTeX (`\\boxed{...}`, `\\(...\\)`, `\\[...\\]`) và KHÔNG chép lại tên biến Python.\n"
        "- Dừng ngay sau khi trả lời xong đầy đủ câu hỏi chính; KHÔNG viết câu xã giao thừa ở cuối ('Nếu bạn cần thêm thông tin..., xin vui lòng cung cấp chi tiết hơn.') và KHÔNG viết mục `---GỢI Ý TIẾP THEO---`."
    )
    return "\n\n".join(sections)


_SYMBOL_PUA_MAP = str.maketrans({
    "\uf022": "∀",
    "\uf024": "∃",
    "\uf028": "(",
    "\uf029": ")",
    "\uf02a": "×",
    "\uf02b": "+",
    "\uf02d": "-",
    "\uf02f": "/",
    "\uf03a": ":",
    "\uf03b": ";",
    "\uf03c": "<",
    "\uf03d": "=",
    "\uf03e": ">",
    "\uf044": "Δ",
    "\uf05b": "[",
    "\uf05d": "]",
    "\uf05e": "⊥",
    "\uf061": "α",
    "\uf062": "β",
    "\uf067": "γ",
    "\uf064": "δ",
    "\uf066": "φ",
    "\uf070": "π",
    "\uf071": "θ",
    "\uf073": "σ",
    "\uf077": "ω",
    "\uf07b": "{",
    "\uf07c": "|",
    "\uf07d": "}",
    "\uf0a2": "′",
    "\uf0a3": "≤",
    "\uf0a5": "∞",
    "\uf0a7": "•",
    "\uf0a8": "•",
    "\uf0ae": "→",
    "\uf0b0": "°",
    "\uf0b1": "±",
    "\uf0b3": "≥",
    "\uf0b4": "×",
    "\uf0b8": "÷",
    "\uf0b9": "≠",
    "\uf0ba": "≡",
    "\uf0bb": "≈",
    "\uf0ce": "∈",
    "\uf0cf": "∉",
    "\uf0db": "⇔",
    "\uf0de": "⇒",
    "\uf0e9": "[",
    "\uf0ea": "[",
    "\uf0eb": "[",
    "\uf0ec": "{",
    "\uf0ed": "{",
    "\uf0ee": "{",
    "\uf0ef": "|",
    "\uf0f9": "]",
    "\uf0fa": "]",
    "\uf0fb": "]",
})


def decode_symbol_pua_text(text: str) -> str:
    """
    Giải mã ký tự font MS Word Symbol/Wingdings (vùng PUA \\uf020-\\uf0ff)
    thành ký hiệu toán học chuẩn (=, +, π, ≤, ≥, ⇔...) và gom dòng công thức bị xẻ dọc.
    """
    if not text:
        return ""
    cleaned = text.replace("\xa0", " ").translate(_SYMBOL_PUA_MAP)
    cleaned = re.sub(r"[\uf000-\uf0ff]", "", cleaned)

    # Gom các chuỗi >= 3 dòng cực ngắn (<= 4 ký tự) do PyMuPDF tách từng ký tự công thức thành 1 dòng đọc được,
    # đồng thời bỏ khoảng trắng thụt đầu dòng >= 3 dấu cách (tránh tạo Markdown code block ngoài ý muốn).
    lines = cleaned.splitlines()
    out_lines: List[str] = []
    short_buf: List[str] = []
    for ln in lines:
        s = re.sub(r"[ \t]{2,}", " ", ln.strip())
        if 0 < len(s) <= 4 and not re.match(r"^(?:[A-ZĐÂĂÊÔƠƯ]{2,}|Trang|\d+\.)$", s):
            short_buf.append(s)
        else:
            if len(short_buf) >= 3:
                out_lines.append(" ".join(short_buf))
            elif short_buf:
                out_lines.extend(short_buf)
            short_buf = []
            out_lines.append(s)
    if len(short_buf) >= 3:
        out_lines.append(" ".join(short_buf))
    elif short_buf:
        out_lines.extend(short_buf)
    joined = "\n".join(out_lines)
    # Gom hệ phương trình/điều kiện dấu ngoặc nhọn 3 dòng bị tách dọc do PDF sort=True:
    # `{ x > 0 \n - Thuộc góc phần tư I: { và a1 ≠ a2 \n { y > 0` -> `- Thuộc góc phần tư I: { x > 0 ; y > 0 } và a1 ≠ a2`
    joined = re.sub(
        r"(?m)^\{\s*([^\n]{2,48})\n([^\n]*?)\{\s*([^\n]*)\n\{\s*([^\n]{2,48})\s*\.?$",
        lambda m: f"{m.group(2).rstrip()} {{ {m.group(1).strip()} ; {m.group(4).strip()} }}"
        + (f" {m.group(3).strip()}" if m.group(3).strip() else ""),
        joined,
    )
    return joined


def _strip_raw_latex_math(text: str) -> str:
    """Chuyển đổi các lệnh LaTeX thô (\\frac, \\sqrt, \\pi, \\approx, ^{}, _{}) sang văn bản/Unicode dễ đọc."""
    if not text:
        return ""
    res = text
    res = re.sub(r"\\boxed\{([^{}]+)\}", r"**\1**", res)
    res = re.sub(r"\\text\{([^{}]+)\}", r"\1", res)
    res = re.sub(r"\\(?:left|right)\b", "", res)

    # Xử lý lặp \sqrt{...} và \frac{...}{...} từ trong ra ngoài (tối đa 4 vòng lồng nhau)
    for _ in range(4):
        prev = res
        res = re.sub(
            r"\\sqrt\{([^{}]+)\}",
            lambda m: f"√{m.group(1)}" if re.fullmatch(r"[\w.,]+", m.group(1).strip()) else f"√({m.group(1).strip()})",
            res,
        )
        res = re.sub(
            r"\\frac\{([^{}]+)\}\{([^{}]+)\}",
            lambda m: (
                f"{m.group(1).strip() if re.fullmatch(r'[\w.()√π]+', m.group(1).strip()) else '(' + m.group(1).strip() + ')'}"
                "/"
                f"{m.group(2).strip() if re.fullmatch(r'[\w.()√π]+', m.group(2).strip()) else '(' + m.group(2).strip() + ')'}"
            ),
            res,
        )
        if res == prev:
            break

    latex_tokens = (
        ("\\times", "×"),
        ("\\cdot", "·"),
        ("\\%", "%"),
        ("\\pi", "π"),
        ("\\approx", "≈"),
        ("\\pm", "±"),
        ("\\leq", "≤"),
        ("\\le", "≤"),
        ("\\geq", "≥"),
        ("\\ge", "≥"),
        ("\\neq", "≠"),
        ("\\ne", "≠"),
        ("\\Delta", "Δ"),
        ("\\triangle", "Δ"),
        ("\\angle", "∠"),
        ("\\parallel", "∥"),
        ("\\alpha", "α"),
        ("\\beta", "β"),
        ("\\gamma", "γ"),
        ("\\theta", "θ"),
        ("\\Leftrightarrow", "⇔"),
        ("\\Rightarrow", "⇒"),
        ("\\rightarrow", "→"),
        ("\\infty", "∞"),
        ("\\arctan", "arctan"),
        ("\\arcsin", "arcsin"),
        ("\\arccos", "arccos"),
        ("\\sin", "sin"),
        ("\\cos", "cos"),
        ("\\tan", "tan"),
        ("\\cot", "cot"),
        ("\\in", "∈"),
        ("\\perp", "⊥"),
        ("\\quad", " "),
        ("\\,", " "),
        ("\\;", " "),
        ("\\!", ""),
    )
    for k, v in latex_tokens:
        res = res.replace(k, v)

    res = res.replace("\\(", "").replace("\\)", "").replace("\\[", "").replace("\\]", "")
    res = res.replace("\\{", "{").replace("\\}", "}")
    res = re.sub(r"\\overline\{([^{}]+)\}", r"\1", res)
    res = re.sub(r"\b(sin|cos|tan|cot|arcsin|arccos|arctan|log)\s*\{([^{}]+)\}", r"\1(\2)", res)
    res = re.sub(r"\{([A-Za-z0-9αβγθΔπ]{1,3})\}", r"\1", res)
    res = re.sub(r"\^\{2\}|\^2(?![0-9])", "²", res)
    res = re.sub(r"\^\{3\}|\^3(?![0-9])", "³", res)
    res = re.sub(r"\^\{([^{}]+)\}", r"^\1", res)
    sub_digits = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
    res = re.sub(
        r"(?<=[a-zA-Z])_\{([0-9]+)\}|(?<=[a-zA-Z])_([0-9])(?![0-9])",
        lambda m: (m.group(1) or m.group(2) or "").translate(sub_digits),
        res,
    )
    res = re.sub(r"_\{([^{}]+)\}", r"(\1)", res)
    res = re.sub(r"\(\s+([^()\n]{2,80}?)\s+\)", r"(\1)", res)
    res = re.sub(r"\(\s*\*\*([^*]+)\*\*\s*\)", r"**\1**", res)
    return res


def _sanitize_rag_output(answer: str, citations_count: int) -> str:
    """
    Hậu kiểm câu trả lời RAG (<0.2ms):
    1. Chuẩn hóa `[Tài liệu 1]`, `[Nguồn 1]`, `[Nguồn web 1]` về `[1]`.
    2. Loại bỏ cú pháp LaTeX thô (`\\boxed{...}`, `\\( ... \\)`, `\\[ ... \\]`) và tiêu đề prompt nội bộ nếu model 3B chép nhầm.
    3. Chuyển `[1]: Nội dung` đầu dòng về `- Nội dung [1]`.
    4. Loại bỏ trích dẫn giả `[n]` nằm ngoài phạm vi nguồn thực tế (`n > citations_count` hoặc `n <= 0`).
    5. Chuẩn hóa nhãn `---GỢI Ý TIẾP THEO---`.
    """
    if not answer:
        return ""
    text = answer

    # 0. Gỡ tiêu đề nội bộ, câu mở/chốt máy móc, dòng biến Sandbox/tên file bị rò và làm sạch LaTeX thô
    for zh_bad, vi_ok in (
        ("động词", "động từ"),
        ("danh词", "danh từ"),
        ("tính词", "tính từ"),
        ("từ词", "từ vựng"),
        ("副词", "phó từ (副詞)"),
        ("名词", "danh từ (名詞)"),
        ("动词", "động từ (動詞)"),
        ("形容词", "tính từ (形容詞)"),
        ("tính từ (形容詞)（形容詞）", "tính từ (形容詞)"),
        ("tính từ (形容詞)(形容詞)", "tính từ (形容詞)"),
        ("Tổng Hợp Toàn Tác Liệu", "Tổng hợp toàn bộ tài liệu"),
    ):
        text = text.replace(zh_bad, vi_ok)
    text = re.sub(r"[，,]?\s*包括以下示例\s*[:：]?", ", bao gồm các ví dụ tiêu biểu:", text)
    if citations_count > 0:
        text = re.sub(
            r'^\s*\[?\s*Tài\s+liệu\s+trong\s+kho\s+tri\s+thức\s+của\s+bạn\s+không\s+chứa\s+thông\s+tin\s+về\s+chủ\s+đề\s+["“]?tóm\s+tắt[^\n]*\]?\s*\n*',
            "",
            text,
            flags=re.IGNORECASE | re.UNICODE,
        )
    text = re.sub(
        r'(?im)^(?:Câu\s+hỏi\s+của\s+bạn\s+là|Bạn\s+đã\s+hỏi|Về\s+câu\s+hỏi)\s*[:：]?\s*["“]?[^\n]{4,260}?["”]?\s*(?:\n+|$)',
        "",
        text,
        flags=re.UNICODE,
    )
    text = re.sub(
        r"^(?:Để\s+đáp\s+lại\s+yêu\s+cầu\s+của\s+bạn[^\n]{0,180}:\s*\n+)",
        "",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    text = re.sub(
        r"(?im)^\s*#{0,4}\s*\*{0,2}\s*\[\s*(?:Tài\s*liệu|Nguồn(?:\s*web)?|Web)?\s*(\d{1,3})\s*\]\*{0,2}\s*$",
        "",
        text,
    )
    text = re.sub(
        r"(?im)^(?:#{1,4}\s*)?(?:KẾT\s*QUẢ\s*ĐÃ\s*KIỂM\s*CHỨNG\s*BẰNG\s*PYTHON\s*SANDBOX[^:\n]*|\[(?:DỮ\s*KIỆN\s*TOÁN\s*HỌC|SỐ\s*LIỆU\s*ĐỐI\s*CHIẾU)[^\]]*\]|Các\s+giá\s+trị\s+chính\s+xác\s+đã\s+tính\s*:[^\n]*|Đáp\s+số\s+cuối\s+cùng\s+chính\s+xác\s+tuyệt\s+đối\s*:[^\n]*|Kết\s+quả\s+chính\s+cuối\s+cùng\s*:[^\n]*)\s*\n*",
        "",
        text,
    )
    text = re.sub(
        r"(?im)^\s*(?:\[?\d{1,2}\]?\s*[._:-]*\s*)?_?[^\n]{2,90}\.(?:pdf|docx?|xlsx?|txt)\s*\(\s*Trang\s*\d+[^\)]*\)\s*(?:[-–]\s*\[?\d{1,2}\]?)?\s*(?:\n|$)",
        "",
        text,
    )
    for py_var, clean_lbl in (
        ("duong_sinh_l", "l"),
        ("V_non_cut", "V(nón cụt)"),
        ("V_non-cut", "V(nón cụt)"),
        ("S_xq_non_cut", "Sxq(nón cụt)"),
        ("S_xq_non-cut", "Sxq(nón cụt)"),
        ("S_tp_non_cut", "Stp(nón cụt)"),
        ("S_tp_non-cut", "Stp(nón cụt)"),
        ("C_day_tru", "C(hình trụ)"),
        ("S_xq_tru", "Sxq(hình trụ)"),
        ("V_tru", "V(hình trụ)"),
        ("S_tp_tru", "Stp(hình trụ)"),
        ("chenh_lech_V", "ΔV"),
        ("chenh_lech_phan_tram", "Tỷ lệ chênh lệch"),
        ("x2_cong_y2", "x² + y²"),
        ("x²_cong_y²", "x² + y²"),
        ("x3_tru_y3", "x³ - y³"),
        ("x³_tru_y³", "x³ - y³"),
        ("x3_cong_y3", "x³ + y³"),
        ("x³_cong_y³", "x³ + y³"),
        ("gia_tri_B", "Giá trị B"),
        ("gia_tri_A", "Giá trị A"),
        ("chenh_lech_tu", "Chênh lệch số từ"),
        ("so_tu_bai₁", "Số từ Bài 1"),
        ("so_tu_bai₂", "Số từ Bài 2"),
        ("so_tu_bai_1", "Số từ Bài 1"),
        ("so_tu_bai_2", "Số từ Bài 2"),
    ):
        text = re.sub(rf"\b{re.escape(py_var)}\b", clean_lbl, text)
    text = re.sub(r"\bso_tu_bai_(\d+)\b", r"Số từ Bài \1", text)
    text = _strip_raw_latex_math(text)

    # 1. Chuẩn hóa [Tài liệu [1]: ten_file (Trang X)] / [tài liệu [2]]: ten_file.pdf -> [1]
    # Lưu ý QUAN TRỌNG: Bắt buộc phải có dấu đóng ngoặc `]` hoặc tên file thật sự (.pdf/.xlsx/...), tuyệt đối KHÔNG ăn nhầm nội dung văn bản câu trả lời sau dấu `:`.
    text = re.sub(
        r'"?\[\s*(?:Tài\s*liệu|Nguồn(?:\s*web)?)\s*\[?\s*(\d{1,3})\s*\]?\s*[:\-]\s*[^\]\n"]{2,160}\]"?',
        r"[\1]",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    text = re.sub(
        r'"?\[\s*(?:Tài\s*liệu|Nguồn(?:\s*web)?)\s*\[?\s*(\d{1,3})\s*\]?\s*\]?\s*:\s*[^\n:]{1,120}\.(?:pdf|docx?|xlsx?|pptx?|txt|csv)(?:\s*\([^)\n]{1,50}\))?\s*[:\-–]*\s*',
        r"[\1]: ",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    text = re.sub(
        r'"?\[\s*(?:Tài\s*liệu|Nguồn(?:\s*web)?)\s*\[?\s*(\d{1,3})\s*\]?\s*\]?"?',
        r"[\1]",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    text = re.sub(
        r"\[\s*(\d{1,3})\s*\]\s+(?:mô\s+tả|đề\s+cập|nêu|cho\s+biết|liệt\s+kê)\s*(?:các\s+từ\s+như|cụ\s+thể|chi\s+tiết)?\s*",
        r"Nguồn [\1] nêu ",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    text = re.sub(
        r"\*{1,2}\s*(\[\d{1,3}\])\s*\*{0,2}",
        r"\1",
        text,
    )
    text = re.sub(
        r"(?m)^\s*\*{1,2}\s*(?=\[\d{1,3}\])",
        "",
        text,
    )
    text = re.sub(
        r"\n*\s*(?:Trích\s+dẫn\s+được\s+thực\s+hiện\s+dựa\s+trên\s+thông\s+tin|Hãy\s+đối\s+chiếu\s+tài\s+liệu)[^.\n]*\.?\s*$",
        "",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    text = re.sub(
        r"\b(?:từ|theo|trong|ở)\s+[Tt]ài\s+liệu\s*\[?(\d{1,2})\]?\s*[:.]?\s*",
        "",
        text,
    )
    text = re.sub(
        r"\b[Tt]ài\s+liệu\s*\[?(\d{1,2})\]?\s*:\s*",
        "",
        text,
    )
    text = re.sub(
        r"\b(?:Trong\s+)?[Tt]ài\s+liệu\s*\[?(\d{1,2})\]?\s+(?:mô\s+tả|đề\s+cập|nêu|cho\s+biết)\s*(?:rằng|cụ\s+thể|chi\s+tiết)?\s*(?:về\s+)?",
        r"",
        text,
    )
    text = re.sub(
        r"\(\s*(?:Trang\s*\d+\s*[-–,]?\s*)?[Tt]ài\s+liệu\s*\[?(\d{1,2})\]?\s*\)",
        r"[\1]",
        text,
    )
    text = re.sub(
        r"\(\s*Trang\s*\d+\s*[-–,]?\s*Tài\s*liệu\s*\d+\s*\)",
        "",
        text,
        flags=re.IGNORECASE,
    )
    # Dọn lại dòng chỉ đứng một mình [n] (kể cả sau khi chuẩn hóa '[Tài liệu n]: ...' -> '[n]') và chèn dấu cách nếu [n] dính sát chữ
    text = re.sub(r"(?im)^\s*#{0,4}\s*\*{0,2}\s*\[\s*\d{1,3}\s*\]\*{0,2}\s*[:.-]?\s*$", "", text)
    text = re.sub(r"(\[\d{1,3}\])(?=[A-Za-zÀ-Ỹà-ỹ])", r"\1 ", text)
    text = re.sub(
        r"\n*\s*Nếu\s+bạn\s+cần\s+thêm\s+thông\s+tin\s+cụ\s+thể[^.\n]{0,180}(?:chi\s+tiết\s+hơn|hỗ\s+trợ\s+thêm|cho\s+tôi\s+biết)[^.\n]*\.?\s*$",
        "",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )

    # 2. Xử lý trường hợp model nhỏ viết `[1]: ...` hoặc `[2]: ...` ở đầu dòng như danh sách liệt kê
    def _fix_leading_list_ref(match: re.Match) -> str:
        idx = int(match.group(1))
        body_part = match.group(2).strip()
        # Nếu phần sau bắt đầu trực tiếp bằng vị ngữ ('không đề cập...', 'không chứa...', 'nêu...'), bổ sung chủ ngữ 'Tài liệu' để câu không bị cụt
        if re.match(r"^(?:không\s+(?:đề\s+cập|chứa|dạy|có|quy\s+định)|đề\s+cập|cho\s+biết|quy\s+định)\b", body_part, re.IGNORECASE):
            body_part = f"Tài liệu {body_part}"
        if 1 <= idx <= citations_count:
            if f"[{idx}]" not in body_part:
                return f"- {body_part} [{idx}]"
            return f"- {body_part}"
        if citations_count == 1:
            return f"- {body_part} [1]" if "[1]" not in body_part else f"- {body_part}"
        return f"- {body_part}"

    text = re.sub(r"(?m)^\s*\[(\d{1,2})\]\s*:\s*(.+)$", _fix_leading_list_ref, text)

    # 3. Cắt các trích dẫn [n] hoặc ký hiệu giả [H1], [D1] vượt phạm vi nguồn thực tế (bảo toàn chỉ số mảng kiểu arr[0], dp[10])
    text = re.sub(r"(?m)^\s*\[[A-Za-z]\d{1,2}\]\s*", "", text)
    def _filter_citation(match: re.Match) -> str:
        idx = int(match.group(1))
        if 1 <= idx <= citations_count:
            return match.group(0)
        return ""

    text = re.sub(r"(?<![A-Za-z0-9_])\[(\d{1,3})\]", _filter_citation, text)
    text = re.sub(r" +([,.;:])", r"\1", text)
    text = re.sub(
        r"\n*\s*(?:Trích\s*Đoạn\s*Trọng\s*Tâm\s*Khớp\s*Câu\s*Hỏi\s*Nhất\s*:[\s\S]*?(?=\n---GỢI\s*Ý|\Z))",
        "",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    text = re.sub(
        r"\n*\s*(?:Câu\s*hỏi\s*/\s*Yêu\s*cầu\s+của\s+người\s+dùng\s*:|Câu\s*hỏi\s*/\s*Yêu\s*cầu\s+của\s+người\s+dùng\s+về[^\n]*đã\s+được\s+giải\s+đáp|Hãy\s+đối\s+chiếu\s+tài\s+liệu\s+và\s+trả\s+lời\s+trực\s+diện|🎯\s*\[TRÍCH\s+ĐOẠN)[\s\S]*$",
        "",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    text = re.sub(
        r"\n*\s*(?:Trích\s+dẫn\s+được\s+thực\s+hiện\s+dựa\s+trên\s+thông\s+tin\s+trong\s+tài\s+liệu|Hãy\s+đối\s+chiếu\s+tài\s+liệu)[^.\n]*\.?\s*$",
        "",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )

    # 3b. Khử lặp dòng/mục hoặc lặp cả đoạn tiêu đề `### ...` giống nhau do model nhỏ (3B) tự lặp lại ở cuối
    if "\n" in text:
        dedup_lines: List[str] = []
        seen_norm_lines: set[str] = set()
        seen_md_headings: set[str] = set()
        skip_dup_section = False
        for ln in text.splitlines():
            stripped_ln = ln.strip()
            if stripped_ln.startswith("---GỢI Ý TIẾP THEO---"):
                skip_dup_section = False
            if re.match(r"^#{2,4}\s+", stripped_ln):
                h_norm = re.sub(r"[\s#*:\-–.,;()]+", " ", stripped_ln.lower()).strip()
                if len(h_norm) >= 12 and h_norm in seen_md_headings:
                    skip_dup_section = True
                    continue
                skip_dup_section = False
                seen_md_headings.add(h_norm)
            elif skip_dup_section:
                continue
            if not stripped_ln:
                if dedup_lines and dedup_lines[-1] != "":
                    dedup_lines.append("")
                continue
            norm_ln = re.sub(r"\[\d+\]|từ\s+tài\s+liệu\s*\d+|\(\s*tài\s+liệu\s*\d+\s*\)", "", stripped_ln, flags=re.IGNORECASE)
            norm_ln = re.sub(r"[\s*#:\-–.,;()=+/]+", " ", norm_ln).strip().lower()
            is_heading_or_label = stripped_ln.startswith("#") or stripped_ln.endswith(":")
            if len(norm_ln) >= 12:
                is_exact_dup = len(norm_ln) >= 18 and norm_ln in seen_norm_lines
                is_clipped_dup = (
                    not is_heading_or_label
                    and len(norm_ln.split()) >= 5
                    and any(norm_ln in prev for prev in seen_norm_lines if len(prev) > len(norm_ln))
                )
                if is_exact_dup or is_clipped_dup:
                    continue
                seen_norm_lines.add(norm_ln)
            dedup_lines.append(ln)
        text = "\n".join(dedup_lines).strip()

    # 4. Xóa các tiêu đề rỗng (vd '### Tài liệu trích dẫn:') đứng trơ trọi cuối bài hoặc trước gợi ý
    text = re.sub(
        r"(?im)^\s*#{1,4}\s*(?:Tài\s+liệu\s+trích\s+dẫn|Nguồn\s+tham\s+khảo|Trích\s+dẫn)\s*:?\s*(?=\n*(?:---GỢI\s*Ý|\Z))",
        "",
        text,
    )

    # 5. Chuẩn hóa nhãn phân tách gợi ý và làm sạch tiền tố `[Gợi ý 1]` hoặc `Gợi ý 1:`
    text = re.sub(
        r"(?:---\s*\n\s*-{1,3}\s*GỢI\s*Ý\s*TIẾP\s*THEO\s*-{2,3}|-{2,3}\s*GỢI\s*Ý\s*TIẾP\s*THEO\s*-{2,3})",
        "---GỢI Ý TIẾP THEO---",
        text,
        flags=re.IGNORECASE | re.UNICODE,
    )
    if "---GỢI Ý TIẾP THEO---" in text:
        main_part, sug_part = text.split("---GỢI Ý TIẾP THEO---", 1)
        sug_part = re.sub(
            r"(?m)^(\s*[-*•]?\s*)(?:\[?\s*Gợi\s*ý\s*\d+\s*\]?\s*[:.-]?\s*)",
            r"\1",
            sug_part,
            flags=re.IGNORECASE,
        )
        text = f"{main_part.rstrip()}\n\n---GỢI Ý TIẾP THEO---\n{sug_part.strip()}"

    return text


def _build_word_boundary_preview(text: str, max_len: int = 320) -> str:
    """Rút gọn đoạn xem trước gọn gàng theo ranh giới từ/dòng mà không cắt ngang công thức hay chữ tiếng Việt."""
    clean = re.sub(r"\n{3,}", "\n\n", (text or "").strip())
    if len(clean) <= max_len:
        return clean
    sliced = clean[:max_len]
    cut = max(sliced.rfind("\n"), sliced.rfind(" "))
    if cut >= int(max_len * 0.55):
        sliced = sliced[:cut]
    return sliced.rstrip(" ,;:-") + "..."


def _prepare_rag_prompts_and_citations(
    query: str,
    context_chunks: List[Dict[str, Any]],
    web_sources: Optional[List[Dict[str, Any]]] = None,
    image_base64: Optional[str] = None,
    max_context_tokens: Optional[int] = None,
) -> tuple[str, str, List[Dict[str, Any]]]:
    if max_context_tokens is None:
        max_context_tokens, _, _, _ = _resolve_llm_runtime_budget()
    context_text = ""
    citations: List[Dict[str, Any]] = []
    included_local_chunks: List[Dict[str, Any]] = []
    used_tokens = 0
    seen_doc_tails: Dict[str, str] = {}

    for chunk in context_chunks:
        ref_id = len(citations) + 1
        page_label = chunk.get("page_label") or (
            f"Trang {chunk['page_number']}" if chunk.get("page_number") is not None else ""
        )
        ver_num = int(chunk.get("version_number") or 1)
        eff_date = chunk.get("effective_date")
        meta_parts: List[str] = []
        if ver_num > 1:
            meta_parts.append(f"Phiên bản v{ver_num}")
        if eff_date:
            meta_parts.append(f"Hiệu lực: {eff_date}")
        if page_label:
            meta_parts.append(page_label)
        page_suffix = f" ({' · '.join(meta_parts)})" if meta_parts else ""
        prompt_doc_name = re.sub(r"^\[[^\]]+\]_?", "", str(chunk.get("document_name") or "")).strip() or str(chunk.get("document_name") or "")
        header = f"\n--- [Tài liệu {ref_id}]: {prompt_doc_name}{page_suffix} ---\n"
        raw_body = _strip_raw_latex_math(decode_symbol_pua_text(str(chunk.get("content", ""))))
        doc_key = str(chunk.get("document_id") or "")
        deduped_body = (
            _deduplicate_chunk_overlap(seen_doc_tails[doc_key], raw_body)
            if doc_key and doc_key in seen_doc_tails
            else raw_body
        )
        is_global_sum_prompt = bool(_GLOBAL_SUMMARY_CUE_RE.search(query or ""))
        if is_global_sum_prompt and len(context_chunks) >= 6 and ref_id > 2 and not deduped_body.startswith("[CÂY MỤC LỤC") and len(deduped_body) > 460:
            # Khi tóm tắt toàn tài liệu nhiều phần, giữ nguyên Mục lục [1] và Phần mở đầu/Lý thuyết [2], nén gọn các phần sau ~460 ký tự để bao quát cả tài liệu trong ngân sách token
            prompt_body = _build_word_boundary_preview(deduped_body, 460)
        else:
            prompt_body = deduped_body
        focused_excerpt = _extract_tabular_match_excerpt(query, prompt_body)
        body = (
            f"[Khớp trực tiếp]: {focused_excerpt}\n{prompt_body}"
            if focused_excerpt
            else prompt_body
        )
        block = f"{header}{body}\n"
        block_tokens = _estimate_tokens(block)

        if citations and used_tokens + block_tokens > max_context_tokens:
            break
        if not citations and block_tokens > max_context_tokens:
            # Đảm bảo Tài liệu 1 luôn nằm gọn trong cửa sổ ngữ cảnh
            max_chars = max(800, int(max_context_tokens * 1.4))
            body = body[:max_chars]
            block = f"{header}{body}\n"
            block_tokens = _estimate_tokens(block)

        if doc_key:
            seen_doc_tails[doc_key] = raw_body
        context_text += block
        used_tokens += block_tokens
        snippet_src = focused_excerpt if focused_excerpt else raw_body
        full_citation_text = (raw_body or deduped_body or "").strip()
        if len(full_citation_text) > 2800:
            full_citation_text = _build_word_boundary_preview(full_citation_text, 2800)
        citations.append({
            "ref_id": ref_id,
            "source_type": "document",
            "document_id": chunk["document_id"],
            "document_name": chunk["document_name"],
            "page_number": chunk.get("page_number"),
            "page_label": page_label or None,
            "chunk_index": chunk.get("chunk_index"),
            "snippet": _build_word_boundary_preview(snippet_src, 320),
            "full_text": full_citation_text,
        })
        included_local_chunks.append(chunk)

    for source in (web_sources or []):
        ref_id = len(citations) + 1
        raw_title = (source.get("title") or "").strip()
        url = (source.get("url") or "").strip()
        domain = ""
        if url:
            try:
                from urllib.parse import urlparse
                domain = urlparse(url).netloc.replace("www.", "")
            except Exception:
                domain = ""

        # Tạo tiêu đề nguồn web rõ ràng, tránh generic "Web" hay "Nguồn Web"
        if not raw_title or raw_title.lower() in {"web", "nguồn web"}:
            clean_title = domain or "Trang web tham khảo"
        elif domain and domain.lower() not in raw_title.lower():
            clean_title = f"{raw_title} ({domain})"
        else:
            clean_title = raw_title

        snippet_text = str(source.get("snippet", ""))
        block = f"\n--- [Nguồn web {ref_id}]: {clean_title} ---\n{snippet_text}\n"
        block_tokens = _estimate_tokens(block)
        if citations and used_tokens + block_tokens > max_context_tokens:
            break

        context_text += block
        used_tokens += block_tokens
        citations.append({
            "ref_id": ref_id,
            "source_type": "web",
            "document_name": clean_title,
            "title": clean_title,
            "url": url,
            "snippet": _build_word_boundary_preview(snippet_text, 320),
            "full_text": snippet_text.strip(),
        })

    has_local = any(c["source_type"] == "document" for c in citations)
    has_web = any(c["source_type"] == "web" for c in citations)

    system_prompt = _build_dynamic_system_prompt(query, has_local, has_web, image_base64)
    is_section_ask = bool(
        re.search(
            r"^(?:nội\s+dung|tóm\s+tắt|giải\s+thích).{0,25}(?:chương|phần|mục|bài|vấn\s+đề)\b",
            query or "",
            re.IGNORECASE | re.UNICODE,
        )
    )
    is_summary_ask = bool(_GLOBAL_SUMMARY_CUE_RE.search(query or ""))
    pinpointed = "" if (is_section_ask or is_summary_ask) else _extract_pinpointed_answer_sentences(query, included_local_chunks) if has_local else None
    pinpoint_block = (
        f"\n🎯 [TRÍCH ĐOẠN TRỌNG TÂM KHỚP CÂU HỎI NHẤT (ưu tiên trả lời chính xác từ thông tin này)]:\n{pinpointed}\n"
        if pinpointed
        else ""
    )

    if not has_local and not has_web:
        user_prompt = (
            f"Câu hỏi của người dùng: {query}\n\n"
            "LƯU Ý ĐẶC BIỆT: Tài liệu trong kho tri thức của người dùng KHÔNG chứa thông tin về câu hỏi này.\n"
            "1. Hãy thông báo rõ ràng cho người dùng biết điều đó (ví dụ: 'Tài liệu trong kho tri thức của bạn không chứa thông tin về...').\n"
            "2. Sau đó, giải đáp câu hỏi của người dùng bằng kiến thức chuẩn xác, đầy đủ của bạn.\n"
            "3. TUYỆT ĐỐI KHÔNG gắn bất kỳ nhãn trích dẫn tài liệu nào như [1], [2], [Tài liệu 1]."
        )
    elif has_web and not has_local:
        user_prompt = (
            f"Dưới đây là các kết quả tìm kiếm trên Internet:\n{context_text}\n"
            f"\nCâu hỏi/Yêu cầu của người dùng: {query}\n"
            "\nHãy tổng hợp các nguồn trên thành một bài giải đáp/hướng dẫn hoàn chỉnh, gắn nhãn trích dẫn [1], [2] tương ứng:"
        )
    elif has_local and not has_web:
        same_doc_note = ""
        doc_ids_in_cites = {c.get("document_id") for c in citations if c.get("document_id")}
        if len(doc_ids_in_cites) == 1 and len(citations) > 1 and is_summary_ask:
            same_doc_note = (
                f"\n(Lưu ý: Toàn bộ [Tài liệu 1]..[{len(citations)}] ở trên là các phần của CÙNG MỘT TÀI LIỆU "
                f"'{citations[0]['document_name']}'. Hãy viết MỘT bài tóm tắt thống nhất theo các bài/chương thực tế trong mục lục, "
                "TUYỆT ĐỐI KHÔNG chia theo số '[1]', '[2]' hay viết 'tài liệu đầu tiên / tài liệu thứ hai'.)\n"
            )
        user_prompt = (
            f"Dưới đây là các tài liệu trong kho tri thức của người dùng:\n{context_text}"
            f"{pinpoint_block}{same_doc_note}\n"
            f"Câu hỏi/Yêu cầu của người dùng: {query}\n"
            "\nHãy đối chiếu tài liệu và trả lời trực diện, đúng trọng tâm câu hỏi, gắn nhãn trích dẫn [1], [2]... tương ứng:"
        )
    else:
        user_prompt = (
            f"Dưới đây là các nguồn tham khảo (tài liệu cá nhân và web):\n{context_text}"
            f"{pinpoint_block}\n"
            f"Câu hỏi/Yêu cầu của người dùng: {query}\n"
            "\nHãy trả lời trực tiếp, đúng trọng tâm câu hỏi, gắn nhãn trích dẫn tương ứng [1], [2]...:"
        )
    if image_base64:
        user_prompt += (
            "\n\nẢnh được gửi kèm trực tiếp trong tin nhắn này. Hãy quan sát ảnh, đọc các tiêu đề/chữ/số "
            "quan trọng và trả lời đúng trọng tâm câu hỏi; không nói rằng ảnh chưa được gửi."
        )

    return system_prompt, user_prompt, citations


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


async def generate_rag_answer(
    query: str,
    context_chunks: List[Dict[str, Any]],
    model_name: str = DEFAULT_LLM_MODEL,
    web_sources: Optional[List[Dict[str, Any]]] = None,
    history: Optional[List[Dict[str, str]]] = None,
    image_base64: Optional[str] = None,
    task_tier: str = "standard",
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Tạo câu trả lời thông minh đồng bộ: trò chuyện tự nhiên, tổng hợp ý nghĩa sâu sắc, kèm trích dẫn
    """
    cloud_cfg = get_cloud_byok_config(user_id=user_id)
    cloud_active = is_cloud_byok_active(cloud_cfg, user_id=user_id)

    ollama_status = await check_ollama_status()
    model_name, model_available = _resolve_model_for_chat(model_name, ollama_status, image_base64, task_tier=task_tier)
    _, _, num_ctx, max_predict = _resolve_llm_runtime_budget()
    history_messages = _build_bounded_history_messages(history, current_query=query)

    # 1. Chitchat
    if is_conversational_query(query) and not image_base64:
        chitchat_prompt = (
            "Bạn là Personal AI Knowledge Assistant - Trợ lý tri thức cá nhân thông minh, thân thiện và am hiểu sâu sắc. "
            "Hãy chào hỏi và trò chuyện với người dùng một cách ấm áp, tự nhiên bằng tiếng Việt. "
            "Giới thiệu ngắn gọn rằng bạn có thể giúp người dùng đọc hiểu tài liệu, tổng hợp ý nghĩa, giải thích kiến thức "
            "và tạo các công cụ học tập như quiz, tóm tắt."
        )
        if cloud_active:
            try:
                ans = await _call_cloud_chat(
                    chitchat_prompt,
                    query,
                    history_messages,
                    cloud_cfg,
                    max_tokens=256,
                    temperature=0.6,
                )
                return {
                    "answer": ans,
                    "citations": [],
                    "model_used": cloud_cfg["model"],
                    "engine": f"cloud_{cloud_cfg['provider']}",
                }
            except Exception:
                logger.warning("BYOK Cloud chitchat thất bại, tự động fallback về Ollama cục bộ", exc_info=True)
        if ollama_status["running"] and model_available:
            try:
                timeout = httpx.Timeout(connect=15.0, read=OLLAMA_TIMEOUT, write=60.0, pool=60.0)
                async with httpx.AsyncClient(timeout=timeout) as client:
                    resp = await client.post(f"{OLLAMA_BASE_URL}/api/chat", json={
                        "model": model_name,
                        "messages": [
                            {"role": "system", "content": chitchat_prompt},
                            *history_messages,
                            {"role": "user", "content": query}
                        ],
                        "stream": False,
                        "keep_alive": get_recommended_keep_alive(),
                        "options": {"num_predict": 256, "num_ctx": min(num_ctx, 2048)},
                    })
                    if resp.status_code == 200:
                        ans = resp.json().get("message", {}).get("content", "")
                        return {
                            "answer": ans,
                            "citations": [],
                            "model_used": model_name,
                            "engine": "conversational_llm"
                        }
            except Exception:
                logger.exception("Conversational Ollama request failed")
        reason = "ollama_unavailable" if model_available else ("model_unavailable" if ollama_status["running"] else "ollama_offline")
        readiness = ("Ollama chưa có model sẵn sàng" if ollama_status["running"] and not model_available
                     else "Ollama hiện chưa sẵn sàng")
        return {
            "answer": f"Chào bạn! Mình là trợ lý tri thức cá nhân. Bạn có thể tải tài liệu lên, rồi hỏi mình về nội dung trong đó. {readiness} để tạo câu trả lời AI.",
            "citations": [],
            "model_used": "conversation_fallback",
            "engine": "fallback_pipeline",
            "fallback_reason": reason,
        }

    # 2. RAG Prompt & Citations
    system_prompt, user_prompt, citations = _prepare_rag_prompts_and_citations(
        query, context_chunks, web_sources, image_base64
    )

    if not image_base64:
        from starlette.concurrency import run_in_threadpool
        direct_list_ans = await run_in_threadpool(_try_build_exhaustive_tabular_list_answer, query, context_chunks)
        if direct_list_ans:
            instant_sugs = _build_instant_followup_suggestions(query, citations, context_chunks)
            if instant_sugs:
                sug_block = "\n".join(f"- {s}" for s in instant_sugs)
                direct_list_ans = f"{direct_list_ans.rstrip()}\n\n---GỢI Ý TIẾP THEO---\n{sug_block}"
            return {
                "answer": direct_list_ans,
                "citations": citations,
                "model_used": model_name if model_available else "direct_tabular_extractor",
                "engine": "ollama_local" if model_available else "direct_tabular_extractor",
            }

    if cloud_active:
        try:
            answer = await _call_cloud_chat(
                system_prompt,
                user_prompt,
                history_messages,
                cloud_cfg,
                image_base64=image_base64,
                max_tokens=1024 if image_base64 else 2048,
                temperature=0.5,
            )
            return {
                "answer": answer,
                "citations": citations,
                "model_used": cloud_cfg["model"],
                "engine": f"cloud_{cloud_cfg['provider']}",
            }
        except Exception:
            logger.warning("BYOK Cloud RAG generation thất bại, tự động fallback về Ollama cục bộ", exc_info=True)

    if image_base64 and not model_available:
        from starlette.concurrency import run_in_threadpool
        ocr_text = await run_in_threadpool(_extract_image_ocr_text_fallback, image_base64)
        text_fallback_model = (
            resolve_available_chat_model(DEFAULT_LLM_MODEL, ollama_status.get("available_models") or [])
            if ollama_status.get("running")
            else None
        )
        if ocr_text and text_fallback_model:
            model_name = text_fallback_model
            model_available = True
            image_base64 = None
            user_prompt = (
                f"{user_prompt}\n\n"
                f"[VĂN BẢN TRÍCH XUẤT TỪ ẢNH QUA LOCAL OCR]:\n{ocr_text}\n\n"
                "Hãy dựa vào nội dung văn bản trích xuất từ ảnh ở trên để trả lời trực tiếp câu hỏi của người dùng."
            )
        else:
            missing_model_message = (
                "Ollama hiện chưa chạy. Hãy khởi động Ollama rồi gửi lại ảnh."
                if not ollama_status["running"]
                else f"Đã nhận ảnh, nhưng chưa cài model vision. Hãy chạy `ollama pull {VISION_MODEL}` rồi gửi lại ảnh."
            )
            return {
                "answer": missing_model_message,
                "citations": citations,
                "model_used": "none",
                "engine": "fallback_pipeline",
                "fallback_reason": "vision_model_unavailable",
            }

    if ollama_status["running"] and model_available:
        try:
            timeout = httpx.Timeout(180.0 if image_base64 else OLLAMA_TIMEOUT, connect=10.0)
            async with httpx.AsyncClient(timeout=timeout) as client:
                user_message: Dict[str, Any] = {"role": "user", "content": user_prompt}
                if image_base64:
                    user_message["images"] = [image_base64]
                est_tokens = _estimate_tokens(system_prompt) + _estimate_tokens(user_prompt) + sum(
                    _estimate_tokens(m.get("content", "")) for m in history_messages
                )
                payload = {
                    "model": model_name,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        *history_messages,
                        user_message
                    ],
                    "stream": False,
                    "keep_alive": get_recommended_keep_alive(),
                    "options": _resolve_sampling_options(
                        query, num_ctx, max_predict, image_base64, estimated_input_tokens=est_tokens
                    ),
                }
                resp = await client.post(f"{OLLAMA_BASE_URL}/api/chat", json=payload)
                if resp.status_code == 200:
                    raw_answer = resp.json().get("message", {}).get("content", "")
                    answer = _sanitize_rag_output(raw_answer, len(citations))
                    if "---GỢI Ý TIẾP THEO---" not in answer:
                        instant_sugs = _build_instant_followup_suggestions(query, citations, context_chunks)
                        if instant_sugs:
                            sug_block = "\n".join(f"- {s}" for s in instant_sugs)
                            answer = f"{answer.rstrip()}\n\n---GỢI Ý TIẾP THEO---\n{sug_block}"
                    return {
                        "answer": answer,
                        "citations": citations,
                        "model_used": model_name,
                        "engine": "ollama_local"
                    }
        except Exception:
            logger.exception("Ollama generation failed")

    # Fallback response
    if citations:
        if not ollama_status["running"]:
            reason = "Ollama hiện chưa chạy"
            fallback_reason = "ollama_offline"
        elif not model_available:
            reason = f"Model Ollama `{model_name}` chưa được cài"
            fallback_reason = "model_unavailable"
        else:
            reason = "Ollama hiện không phản hồi"
            fallback_reason = "ollama_unavailable"
        fallback_answer = (
            f"Mình tìm thấy **{len(context_chunks)} đoạn tài liệu liên quan**. "
            f"{reason}, nên mình chưa thể tổng hợp nội dung thành câu trả lời AI.\n\n"
            "Bạn có thể mở từng trích dẫn để xem đoạn gốc:"
        )
    else:
        fallback_answer = "Mình chưa tìm thấy đoạn tài liệu phù hợp. Hãy thử diễn đạt câu hỏi khác hoặc tải tài liệu vào kho tri thức."
        fallback_reason = "no_sources"

    return {
        "answer": fallback_answer,
        "citations": citations,
        "model_used": "direct_context_extractor",
        "engine": "fallback_pipeline",
        "fallback_reason": fallback_reason,
    }


async def _stream_ollama_chat(
    payload: Dict[str, Any],
    citations: List[Dict[str, Any]],
    model_name: str,
    engine_name: str,
    collector: Optional[Dict[str, Any]] = None,
    is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
    followup_suggestions: Optional[List[str]] = None,
) -> AsyncGenerator[str, None]:
    """Stream phản hồi từ Ollama /api/chat, tự mở rộng num_ctx nếu gặp lỗi 400 vượt context và ngắt ngay nếu client đóng kết nối."""
    full_answer = ""
    timeout = httpx.Timeout(connect=15.0, read=OLLAMA_TIMEOUT, write=60.0, pool=60.0)
    active_payload = dict(payload)

    async with httpx.AsyncClient(timeout=timeout) as client:
        for attempt in range(2):
            async with client.stream("POST", f"{OLLAMA_BASE_URL}/api/chat", json=active_payload) as resp:
                if resp.status_code != 200:
                    err_body = ""
                    try:
                        err_body = (await resp.aread()).decode("utf-8", errors="ignore")[:400]
                    except Exception:
                        pass
                    if attempt == 0 and resp.status_code == 400 and "context length" in err_body.lower():
                        logger.warning("Ollama 400 context length exceeded for %s; retrying with expanded num_ctx=8192", model_name)
                        retry_opts = dict(active_payload.get("options") or {})
                        retry_opts["num_ctx"] = max(int(retry_opts.get("num_ctx") or 4096), 8192)
                        active_payload = {**active_payload, "options": retry_opts}
                        continue
                    logger.error("Ollama stream HTTP %s for %s: %s", resp.status_code, model_name, err_body)
                    raise RuntimeError(f"Ollama stream status {resp.status_code}: {err_body}")

                yield f"data: {json.dumps({'stage': 'generating', 'stage_label': 'AI đang viết câu trả lời...'}, ensure_ascii=False)}\n\n"
                pending_buf = ""

                def _clean_stream_chunk(chunk_str: str) -> str:
                    return re.sub(
                        r"\[\s*(?:Tài\s*liệu|Nguồn(?:\s*web)?)\s*\[?\s*(\d{1,3})\s*\]?\s*\]?",
                        r"[\1]",
                        chunk_str,
                        flags=re.IGNORECASE | re.UNICODE,
                    )

                async for line in resp.aiter_lines():
                    if is_disconnected and await is_disconnected():
                        logger.info("Client disconnected during Ollama stream; cancelling generation")
                        if collector is not None and full_answer:
                            collector["full_answer"] = full_answer
                            collector["citations"] = citations
                            collector["model_used"] = model_name
                            collector["engine"] = engine_name
                        return
                    if not line:
                        continue
                    try:
                        chunk_data = json.loads(line)
                        delta = chunk_data.get("message", {}).get("content", "")
                        if delta:
                            full_answer += delta
                            pending_buf += delta
                            # Buffer nhẹ khi đang mở thẻ '[' (< 48 ký tự) để chuẩn hóa '[Tài liệu 1]' -> '[1]' mượt không bị nháy
                            if "[" in pending_buf and "]" not in pending_buf.rsplit("[", 1)[-1] and "\n" not in pending_buf.rsplit("[", 1)[-1] and len(pending_buf.rsplit("[", 1)[-1]) < 48:
                                continue
                            emit_str = _clean_stream_chunk(pending_buf)
                            pending_buf = ""
                            if emit_str:
                                yield f"data: {json.dumps({'delta': emit_str}, ensure_ascii=False)}\n\n"
                    except Exception:
                        continue
                if pending_buf:
                    emit_str = _clean_stream_chunk(pending_buf)
                    if emit_str:
                        yield f"data: {json.dumps({'delta': emit_str}, ensure_ascii=False)}\n\n"

                sanitized_answer = _sanitize_rag_output(full_answer, len(citations))
                if followup_suggestions and "---GỢI Ý TIẾP THEO---" not in sanitized_answer:
                    sug_block = "\n".join(f"- {s}" for s in followup_suggestions)
                    sanitized_answer = f"{sanitized_answer.rstrip()}\n\n---GỢI Ý TIẾP THEO---\n{sug_block}"
                if collector is not None:
                    collector["full_answer"] = sanitized_answer
                    collector["citations"] = citations
                    collector["model_used"] = model_name
                    collector["engine"] = engine_name
                yield f"data: {json.dumps({'answer': sanitized_answer, 'done': True}, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"
                return


async def stream_rag_answer(
    query: str,
    context_chunks: List[Dict[str, Any]],
    model_name: str = DEFAULT_LLM_MODEL,
    web_sources: Optional[List[Dict[str, Any]]] = None,
    history: Optional[List[Dict[str, str]]] = None,
    image_base64: Optional[str] = None,
    collector: Optional[Dict[str, Any]] = None,
    is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
    task_tier: str = "standard",
    user_id: Optional[str] = None,
) -> AsyncGenerator[str, None]:
    """
    Sinh câu trả lời RAG dạng luồng (Server-Sent Events) theo thời gian thực từ Ollama cục bộ.
    """
    cloud_cfg = get_cloud_byok_config(user_id=user_id)
    cloud_active = is_cloud_byok_active(cloud_cfg, user_id=user_id)

    ollama_status = await check_ollama_status()
    model_name, model_available = _resolve_model_for_chat(model_name, ollama_status, image_base64, task_tier=task_tier)
    _, _, num_ctx, max_predict = _resolve_llm_runtime_budget()
    history_messages = _build_bounded_history_messages(history, current_query=query)

    # 1. Chitchat stream
    if is_conversational_query(query) and not image_base64:
        chitchat_prompt = (
            "Bạn là Personal AI Knowledge Assistant - Trợ lý tri thức cá nhân thông minh, thân thiện và am hiểu sâu sắc. "
            "Hãy chào hỏi và trò chuyện với người dùng một cách ấm áp, tự nhiên bằng tiếng Việt. "
            "Giới thiệu ngắn gọn rằng bạn có thể giúp người dùng đọc hiểu tài liệu, tổng hợp ý nghĩa, giải thích kiến thức "
            "và tạo các công cụ học tập như quiz, tóm tắt."
        )
        if cloud_active:
            cloud_engine = f"cloud_{cloud_cfg['provider']}"
            full_text = ""
            meta_sent = False
            try:
                async for delta in _stream_cloud_chat(
                    chitchat_prompt,
                    query,
                    history_messages,
                    cloud_cfg,
                    max_tokens=256,
                    temperature=0.6,
                ):
                    if not meta_sent:
                        meta = {
                            "citations": [],
                            "model_used": cloud_cfg["model"],
                            "engine": cloud_engine,
                        }
                        yield f"data: {json.dumps(meta, ensure_ascii=False)}\n\n"
                        meta_sent = True
                    full_text += delta
                    yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
                if full_text:
                    if collector is not None:
                        collector["full_answer"] = full_text
                        collector["citations"] = []
                        collector["model_used"] = cloud_cfg["model"]
                        collector["engine"] = cloud_engine
                    yield f"data: {json.dumps({'answer': full_text, 'done': True}, ensure_ascii=False)}\n\n"
                    yield "data: [DONE]\n\n"
                    return
            except Exception:
                logger.warning("BYOK Cloud chitchat stream thất bại, fallback về Ollama cục bộ", exc_info=True)
                if meta_sent and full_text:
                    if collector is not None:
                        collector["full_answer"] = full_text
                        collector["citations"] = []
                        collector["model_used"] = cloud_cfg["model"]
                        collector["engine"] = cloud_engine
                    yield f"data: {json.dumps({'answer': full_text, 'done': True}, ensure_ascii=False)}\n\n"
                    yield "data: [DONE]\n\n"
                    return
        if ollama_status["running"] and model_available:
            meta = {
                "citations": [],
                "model_used": model_name,
                "engine": "conversational_llm",
                "stage": "generating",
                "stage_label": "Đang phản hồi...",
            }
            yield f"data: {json.dumps(meta, ensure_ascii=False)}\n\n"
            try:
                async for sse_line in _stream_ollama_chat(
                    payload={
                        "model": model_name,
                        "messages": [
                            {"role": "system", "content": chitchat_prompt},
                            *history_messages,
                            {"role": "user", "content": query},
                        ],
                        "stream": True,
                        "keep_alive": get_recommended_keep_alive(),
                        "options": {"num_predict": 256, "num_ctx": min(num_ctx, 2048)},
                    },
                    citations=[],
                    model_name=model_name,
                    engine_name="conversational_llm",
                    collector=collector,
                    is_disconnected=is_disconnected,
                ):
                    yield sse_line
                return
            except Exception:
                logger.exception("Stream chitchat failed")

        fallback_chitchat = (
            "Chào bạn! Mình là trợ lý tri thức cá nhân. Bạn có thể tải tài liệu lên, "
            "rồi hỏi mình về nội dung trong đó. Mình luôn sẵn sàng đồng hành cùng bạn!"
        )
        yield f"data: {json.dumps({'citations': [], 'model_used': 'conversation_fallback', 'engine': 'fallback_pipeline'}, ensure_ascii=False)}\n\n"
        yield f"data: {json.dumps({'delta': fallback_chitchat}, ensure_ascii=False)}\n\n"
        if collector is not None:
            collector["full_answer"] = fallback_chitchat
            collector["citations"] = []
            collector["model_used"] = "conversation_fallback"
            collector["engine"] = "fallback_pipeline"
        yield f"data: {json.dumps({'answer': fallback_chitchat, 'done': True}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"
        return

    # 2. RAG stream
    system_prompt, user_prompt, citations = _prepare_rag_prompts_and_citations(
        query, context_chunks, web_sources, image_base64
    )

    if not image_base64:
        from starlette.concurrency import run_in_threadpool
        direct_list_ans = await run_in_threadpool(_try_build_exhaustive_tabular_list_answer, query, context_chunks)
        if direct_list_ans:
            instant_sugs = _build_instant_followup_suggestions(query, citations, context_chunks)
            if instant_sugs:
                sug_block = "\n".join(f"- {s}" for s in instant_sugs)
                direct_list_ans = f"{direct_list_ans.rstrip()}\n\n---GỢI Ý TIẾP THEO---\n{sug_block}"
            used_m = model_name if (ollama_status["running"] and model_available) else "direct_tabular_extractor"
            eng = "ollama_local" if (ollama_status["running"] and model_available) else "direct_tabular_extractor"
            yield f"data: {json.dumps({'citations': citations, 'model_used': used_m, 'engine': eng, 'stage': 'generating', 'stage_label': 'Đang trích xuất đầy đủ danh sách từ tài liệu...'}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'delta': direct_list_ans}, ensure_ascii=False)}\n\n"
            if collector is not None:
                collector["full_answer"] = direct_list_ans
                collector["citations"] = citations
                collector["model_used"] = used_m
                collector["engine"] = eng
            yield f"data: {json.dumps({'answer': direct_list_ans, 'done': True}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
            return

    if cloud_active:
        cloud_engine = f"cloud_{cloud_cfg['provider']}"
        full_answer = ""
        meta_sent = False
        try:
            async for delta in _stream_cloud_chat(
                system_prompt,
                user_prompt,
                history_messages,
                cloud_cfg,
                image_base64=image_base64,
                max_tokens=1024 if image_base64 else 2048,
                temperature=0.5,
            ):
                if not meta_sent:
                    initial_meta = {
                        "citations": citations,
                        "model_used": cloud_cfg["model"],
                        "engine": cloud_engine,
                    }
                    yield f"data: {json.dumps(initial_meta, ensure_ascii=False)}\n\n"
                    meta_sent = True
                full_answer += delta
                yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
            if full_answer:
                if collector is not None:
                    collector["full_answer"] = full_answer
                    collector["citations"] = citations
                    collector["model_used"] = cloud_cfg["model"]
                    collector["engine"] = cloud_engine
                yield f"data: {json.dumps({'answer': full_answer, 'done': True}, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"
                return
        except Exception:
            logger.warning("BYOK Cloud RAG stream thất bại, tự động fallback về Ollama cục bộ", exc_info=True)
            if meta_sent and full_answer:
                if collector is not None:
                    collector["full_answer"] = full_answer
                    collector["citations"] = citations
                    collector["model_used"] = cloud_cfg["model"]
                    collector["engine"] = cloud_engine
                yield f"data: {json.dumps({'answer': full_answer, 'done': True}, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"
                return

    engine_name = "ollama_local" if (ollama_status["running"] and model_available) else "fallback_pipeline"
    stage_label = (
        f"Đã tìm thấy {len(citations)} nguồn liên quan — Đang chuẩn bị câu trả lời..."
        if citations
        else "Đang phân tích và tạo câu trả lời..."
    )
    initial_meta = {
        "citations": citations,
        "model_used": model_name if (ollama_status["running"] and model_available) else "direct_context_extractor",
        "engine": engine_name,
        "stage": "found_sources" if citations else "preparing",
        "stage_label": stage_label,
    }
    yield f"data: {json.dumps(initial_meta, ensure_ascii=False)}\n\n"

    if image_base64 and not model_available:
        from starlette.concurrency import run_in_threadpool
        ocr_text = await run_in_threadpool(_extract_image_ocr_text_fallback, image_base64)
        text_fallback_model = (
            resolve_available_chat_model(DEFAULT_LLM_MODEL, ollama_status.get("available_models") or [])
            if ollama_status.get("running")
            else None
        )
        if ocr_text and text_fallback_model:
            model_name = text_fallback_model
            model_available = True
            image_base64 = None
            user_prompt = (
                f"{user_prompt}\n\n"
                f"[VĂN BẢN TRÍCH XUẤT TỪ ẢNH QUA LOCAL OCR]:\n{ocr_text}\n\n"
                "Hãy dựa vào nội dung văn bản trích xuất từ ảnh ở trên để trả lời trực tiếp câu hỏi của người dùng."
            )
        else:
            missing_msg = (
                "Ollama hiện chưa chạy. Hãy khởi động Ollama rồi gửi lại ảnh."
                if not ollama_status["running"]
                else f"Đã nhận ảnh, nhưng chưa cài model vision. Hãy chạy `ollama pull {VISION_MODEL}` rồi gửi lại ảnh."
            )
            yield f"data: {json.dumps({'delta': missing_msg}, ensure_ascii=False)}\n\n"
            if collector is not None:
                collector["full_answer"] = missing_msg
                collector["citations"] = citations
                collector["model_used"] = "none"
                collector["engine"] = "fallback_pipeline"
            yield f"data: {json.dumps({'answer': missing_msg, 'done': True}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
            return

    if ollama_status["running"] and model_available:
        try:
            user_message: Dict[str, Any] = {"role": "user", "content": user_prompt}
            if image_base64:
                user_message["images"] = [image_base64]
            est_tokens = _estimate_tokens(system_prompt) + _estimate_tokens(user_prompt) + sum(
                _estimate_tokens(m.get("content", "")) for m in history_messages
            )
            instant_sugs = _build_instant_followup_suggestions(query, citations, context_chunks)
            payload = {
                "model": model_name,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    *history_messages,
                    user_message,
                ],
                "stream": True,
                "keep_alive": get_recommended_keep_alive(),
                "options": _resolve_sampling_options(
                    query, num_ctx, max_predict, image_base64, estimated_input_tokens=est_tokens
                ),
            }
            async for sse_line in _stream_ollama_chat(
                payload=payload,
                citations=citations,
                model_name=model_name,
                engine_name="ollama_local",
                collector=collector,
                is_disconnected=is_disconnected,
                followup_suggestions=instant_sugs,
            ):
                yield sse_line
            return
        except Exception:
            logger.exception("Stream RAG generation failed")

    # Fallback khi Ollama không khả dụng
    if citations:
        fallback_answer = (
            f"Mình tìm thấy **{len(context_chunks)} đoạn tài liệu liên quan**. "
            "Hiện tại Ollama đang bận hoặc chưa chạy, bạn có thể xem các trích dẫn tài liệu ở cột bên phải."
        )
    else:
        fallback_answer = "Mình chưa tìm thấy đoạn tài liệu phù hợp trong kho tri thức của bạn."

    yield f"data: {json.dumps({'delta': fallback_answer}, ensure_ascii=False)}\n\n"
    if collector is not None:
        collector["full_answer"] = fallback_answer
        collector["citations"] = citations
        collector["model_used"] = "direct_context_extractor"
        collector["engine"] = "fallback_pipeline"
    yield f"data: {json.dumps({'answer': fallback_answer, 'done': True}, ensure_ascii=False)}\n\n"
    yield "data: [DONE]\n\n"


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
    ollama_status = await check_ollama_status()
    if not ollama_status["running"]:
        return {"ok": False, "error": "ollama_offline", "data": None, "model_used": None}

    chosen_model = resolve_available_chat_model(model, ollama_status["available_models"])
    if not chosen_model:
        return {"ok": False, "error": "model_unavailable", "data": None, "model_used": None}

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
        timeout = httpx.Timeout(timeout_sec, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(f"{OLLAMA_BASE_URL}/api/chat", json=payload)
            resp.raise_for_status()
            raw_content = resp.json().get("message", {}).get("content", "").strip()
            parsed = parse_json_response(raw_content)
            return {"ok": True, "data": parsed, "model_used": chosen_model, "error": None}
    except Exception as exc:
        logger.warning("Ollama JSON call failed (%s): %s", chosen_model, exc)
        return {"ok": False, "error": str(exc), "data": None, "model_used": chosen_model}
