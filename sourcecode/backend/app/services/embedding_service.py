"""BGE-M3 dense embeddings, stored as packed float32 in SQLite with low-RAM BF16 & idle auto-unload."""
import os
import logging
import struct
import threading
import time
from pathlib import Path
from typing import Any, List, Optional

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

# Nếu đã có cache model BAAI/bge-m3 trong máy, bật offline mode để tải tức thì, tránh timeout và request mạng thừa
hf_cache = Path.home() / ".cache" / "huggingface" / "hub" / "models--BAAI--bge-m3"
if hf_cache.exists():
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

from app.config import (
    EMBEDDING_BACKEND,
    EMBEDDING_BATCH_SIZE,
    EMBEDDING_MODEL,
    EMBEDDING_ONNX_FILE,
    ENABLE_DENSE_RETRIEVAL,
)
from app.services.hardware_profile_service import (
    get_active_profile_config,
    get_memory_gb,
    trim_process_memory,
)

logger = logging.getLogger(__name__)

# Tắt các thông báo kết nối kiểm tra ồn ào từ httpx và huggingface
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("huggingface_hub").setLevel(logging.WARNING)
logging.getLogger("sentence_transformers").setLevel(logging.WARNING)

_EMBED_LOCK = threading.Lock()
_ST_MODEL: Any = None
_FE_MODEL: Any = None
_EMBED_LAST_USED_AT: float = 0.0
_EMBED_LOADING: bool = False
_EMBED_ACTIVE_BACKEND: str = EMBEDDING_BACKEND
_EMBED_LAST_LOAD_SECONDS: Optional[float] = None


def _get_runtime_profile() -> dict:
    try:
        return get_active_profile_config()
    except Exception:
        return {"cpu_threads_cap": max(4, os.cpu_count() or 4), "embed_batch_size": EMBEDDING_BATCH_SIZE}


def is_embedding_model_loaded() -> bool:
    return _ST_MODEL is not None or _FE_MODEL is not None


def get_embedding_runtime_status() -> dict:
    """Trả về trạng thái nạp thực tế của mô hình Embedding (warm/cold/loading/backend/latency)."""
    return {
        "enabled": ENABLE_DENSE_RETRIEVAL,
        "model": EMBEDDING_MODEL,
        "configured_backend": EMBEDDING_BACKEND,
        "active_backend": _EMBED_ACTIVE_BACKEND,
        "loaded": is_embedding_model_loaded(),
        "loading": _EMBED_LOADING,
        "last_load_seconds": _EMBED_LAST_LOAD_SECONDS,
    }


def unload_embedding_model(trim_os: bool = True) -> bool:
    """Giải phóng BGE-M3 khỏi RAM ngay lập tức."""
    global _ST_MODEL, _FE_MODEL, _EMBED_LAST_USED_AT
    released = False
    with _EMBED_LOCK:
        if _ST_MODEL is not None:
            _ST_MODEL = None
            released = True
        if _FE_MODEL is not None:
            _FE_MODEL = None
            released = True
        _EMBED_LAST_USED_AT = 0.0
    if released and trim_os:
        trim_process_memory()
    return released


def maybe_evict_idle_embedding_model(max_idle_sec: Optional[float] = None) -> bool:
    """Tự động giải phóng model Embedding sau thời gian nhàn rỗi hoặc khi RAM trống xuống thấp."""
    if not is_embedding_model_loaded() or _EMBED_LAST_USED_AT <= 0:
        return False
    idle = time.monotonic() - _EMBED_LAST_USED_AT
    if max_idle_sec is None:
        profile = _get_runtime_profile()
        avail_ram = float((profile.get("specs") or {}).get("available_ram_gb") or get_memory_gb()[1])
        profile_id = str(profile.get("id") or "balanced").lower()
        if avail_ram < 4.5 or profile_id == "eco":
            max_idle_sec = 60.0
        elif profile_id == "balanced":
            max_idle_sec = 150.0
        else:
            max_idle_sec = 300.0
    if idle >= max_idle_sec:
        logger.info("🧹 Giải phóng Embedding model khỏi RAM sau %.0fs không sử dụng.", idle)
        return unload_embedding_model(trim_os=True)
    return False


def _load_sentence_transformer_instance(use_onnx: bool = False) -> Any:
    import torch
    from sentence_transformers import SentenceTransformer

    profile = _get_runtime_profile()
    cpu_threads = int(profile.get("cpu_threads_cap") or max(4, os.cpu_count() or 4))
    try:
        torch.set_num_threads(cpu_threads)
    except Exception:
        pass

    if use_onnx:
        # Chế độ ONNX Runtime (tùy chọn nhẹ RAM & cold-load nhanh hơn trên máy 16GB/4GB khi cài onnxruntime + optimum)
        onnx_kwargs: dict[str, Any] = {}
        if EMBEDDING_ONNX_FILE:
            onnx_kwargs["file_name"] = EMBEDDING_ONNX_FILE
        model = SentenceTransformer(
            EMBEDDING_MODEL,
            device="cpu",
            backend="onnx",
            local_files_only=True,
            model_kwargs=onnx_kwargs or None,
        )
        model.max_seq_length = 384
        return model

    # Trên CPU phổ thông (không có AVX512-BF16), float32 nhanh hơn ~6x so với bfloat16 giả lập (2.4s vs 14.8s / 8 chunks),
    # đồng thời giữ low_cpu_mem_usage=True để không nhân đôi RAM lúc nạp trọng số.
    load_kwargs = {"low_cpu_mem_usage": True}
    try:
        model = SentenceTransformer(
            EMBEDDING_MODEL,
            device="cpu",
            local_files_only=True,
            model_kwargs=load_kwargs,
        )
    except Exception:
        try:
            model = SentenceTransformer(EMBEDDING_MODEL, device="cpu", local_files_only=True)
        except Exception:
            try:
                model = SentenceTransformer(EMBEDDING_MODEL, device="cpu", model_kwargs=load_kwargs)
            except Exception:
                model = SentenceTransformer(EMBEDDING_MODEL, device="cpu")

    # Chunks tối đa ~1100 ký tự (~220-320 tokens); 384 đủ phủ trọn vẹn mà tăng tốc attention CPU rõ rệt
    model.max_seq_length = 384
    return model


def _get_sentence_transformer(use_onnx: bool = False):
    global _ST_MODEL, _EMBED_LAST_USED_AT, _EMBED_LOADING, _EMBED_ACTIVE_BACKEND, _EMBED_LAST_LOAD_SECONDS
    with _EMBED_LOCK:
        if _ST_MODEL is None:
            _EMBED_LOADING = True
            t0 = time.perf_counter()
            try:
                _ST_MODEL = _load_sentence_transformer_instance(use_onnx=use_onnx)
                _EMBED_ACTIVE_BACKEND = "onnx" if use_onnx else "sentence_transformers"
                _EMBED_LAST_LOAD_SECONDS = round(time.perf_counter() - t0, 2)
                logger.info(
                    "✅ Đã nạp Embedding %s (%s) trong %.2fs",
                    EMBEDDING_MODEL,
                    _EMBED_ACTIVE_BACKEND,
                    _EMBED_LAST_LOAD_SECONDS,
                )
            finally:
                _EMBED_LOADING = False
        _EMBED_LAST_USED_AT = time.monotonic()
        return _ST_MODEL


def _get_fastembed_model():
    global _FE_MODEL, _EMBED_LAST_USED_AT, _EMBED_LOADING, _EMBED_ACTIVE_BACKEND, _EMBED_LAST_LOAD_SECONDS
    with _EMBED_LOCK:
        if _FE_MODEL is None:
            _EMBED_LOADING = True
            t0 = time.perf_counter()
            try:
                from fastembed import TextEmbedding
                _FE_MODEL = TextEmbedding(model_name=EMBEDDING_MODEL)
                _EMBED_ACTIVE_BACKEND = "fastembed"
                _EMBED_LAST_LOAD_SECONDS = round(time.perf_counter() - t0, 2)
            finally:
                _EMBED_LOADING = False
        _EMBED_LAST_USED_AT = time.monotonic()
        return _FE_MODEL


def _embed_with_sentence_transformers(texts: List[str], use_onnx: bool = False) -> List[List[float]]:
    import numpy as np

    profile = _get_runtime_profile()
    try:
        import torch
        torch.set_num_threads(int(profile.get("cpu_threads_cap") or 4))
    except Exception:
        pass

    profile_batch = int(profile.get("embed_batch_size") or EMBEDDING_BATCH_SIZE)
    batch_size = min(profile_batch, 12) if profile.get("id") == "eco" else max(EMBEDDING_BATCH_SIZE, profile_batch)
    vectors = _get_sentence_transformer(use_onnx=use_onnx).encode(
        texts,
        batch_size=max(1, batch_size),
        normalize_embeddings=True,
        show_progress_bar=False,
        convert_to_numpy=True,
    )
    arr = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    arr = arr / np.where(norms > 0, norms, 1.0)
    return arr.tolist()


def _embed_with_fastembed(texts: List[str]) -> List[List[float]]:
    return [list(map(float, vector)) for vector in _get_fastembed_model().embed(texts)]


def embed_texts(texts: List[str], allow_unload: bool = True) -> Optional[List[List[float]]]:
    global _EMBED_LAST_USED_AT
    if not ENABLE_DENSE_RETRIEVAL or not texts:
        return None

    backends = [EMBEDDING_BACKEND]
    if EMBEDDING_BACKEND == "onnx" and "sentence_transformers" not in backends:
        backends.append("sentence_transformers")
    if "fastembed" not in backends:
        backends.append("fastembed")

    for backend in backends:
        try:
            if backend == "onnx":
                out = _embed_with_sentence_transformers(texts, use_onnx=True)
            elif backend == "sentence_transformers":
                out = _embed_with_sentence_transformers(texts, use_onnx=False)
            elif backend == "fastembed":
                out = _embed_with_fastembed(texts)
            else:
                continue
            _EMBED_LAST_USED_AT = time.monotonic()
            # Chỉ giải phóng ngay khi không nằm trong vòng lặp batch và RAM trống xuống mức nguy cấp (< 1.4 GB)
            if allow_unload and get_memory_gb()[1] < 1.4:
                unload_embedding_model(trim_os=True)
            return out
        except Exception as exc:
            if backend == "onnx":
                logger.warning(
                    "ONNX embedding backend không khả dụng cho %s (%s) — tự động fallback về PyTorch CPU.",
                    EMBEDDING_MODEL,
                    exc,
                )
            else:
                logger.exception(
                    "Dense embedding backend '%s' unavailable with model %s",
                    backend,
                    EMBEDDING_MODEL,
                )

    logger.error("Dense embedding unavailable; continuing with FTS5")
    return None


def pack_vector(vector: List[float]) -> bytes:
    return struct.pack(f"{len(vector)}f", *vector)


def unpack_vector(blob: bytes, dimensions: int) -> List[float]:
    return list(struct.unpack(f"{dimensions}f", blob))
