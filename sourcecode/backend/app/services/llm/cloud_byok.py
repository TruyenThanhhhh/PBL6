"""Quản lý cấu hình BYOK Cloud API (Gemini / OpenAI) và gọi/stream chat bảo mật (Fernet + SSRF guard)."""
import base64
import hashlib
import ipaddress
import json
import logging
import re
import socket
from typing import Any, AsyncGenerator, Awaitable, Callable, Dict, List, Optional
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken

from app.config import APP_SECRET_KEY
from app.database import get_db_connection
from app.observability import get_request_id
from app.services.llm.common import _get_httpx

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
                        logger.warning(
                            "Failed to persist migrated Fernet BYOK config request_id=%s storage_key=%s",
                            get_request_id(),
                            storage_key,
                            exc_info=True,
                        )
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
    timeout = _get_httpx().Timeout(CLOUD_API_TIMEOUT, connect=15.0)

    async with _get_httpx().AsyncClient(timeout=timeout) as client:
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
    timeout = _get_httpx().Timeout(connect=15.0, read=CLOUD_API_TIMEOUT, write=60.0, pool=60.0)

    async with _get_httpx().AsyncClient(timeout=timeout) as client:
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
