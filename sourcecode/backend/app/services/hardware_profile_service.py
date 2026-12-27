"""Nhận diện phần cứng cục bộ và quản lý hồ sơ hiệu năng (Eco / Balanced / Performance)."""
import ctypes
import gc
import logging
import os
import subprocess
import sys
from datetime import datetime, timezone
from functools import lru_cache
import threading
from typing import Any, Dict, List, Optional, Tuple

from app.database import get_app_setting, set_app_setting

logger = logging.getLogger(__name__)

VALID_PROFILE_MODES = ("auto", "eco", "balanced", "performance")
HARDWARE_PROFILE_SETTING_KEY = "hardware_profile_mode"
LOW_RAM_EVICT_THRESHOLD_GB = 4.5
ABUNDANT_RAM_THRESHOLD_GB = 7.5

PROFILE_DEFINITIONS: Dict[str, Dict[str, Any]] = {
    "eco": {
        "id": "eco",
        "label": "Eco (Máy yếu / Tiết kiệm RAM)",
        "description": "Ưu tiên tìm kiếm FTS5 tức thì, tắt Reranker nặng, giữ context gọn để chạy mượt trên máy 4–8GB RAM hoặc chỉ có CPU.",
        "warmup_embeddings": False,
        "warmup_reranker": False,
        "warmup_ollama": False,
        "enable_dense_retrieval": True,
        "fts_first_shortcut": True,
        "rerank_enabled": False,
        "rerank_max_candidates": 0,
        "top_k": 3,
        "max_context_tokens": 1200,
        "max_history_tokens": 280,
        "num_ctx": 2048,
        "num_predict": 1024,
        "max_reasoning_steps": 2,
        "enable_self_verify": False,
        "embed_batch_size": 8,
        "preferred_models": ["qwen2.5:1.5b", "qwen2.5:3b", "llama3.2:3b", "llama3.2:1b"],
    },
    "balanced": {
        "id": "balanced",
        "label": "Cân bằng (RAM 16GB / GPU 4GB)",
        "description": "Hybrid RAG kèm Cache ma trận Vector trong RAM, bỏ qua Rerank khi đã khớp rõ ràng và giữ sẵn model Ollama.",
        "warmup_embeddings": True,
        "warmup_reranker": False,
        "warmup_ollama": True,
        "enable_dense_retrieval": True,
        "fts_first_shortcut": False,
        "rerank_enabled": True,
        "rerank_max_candidates": 6,
        "top_k": 5,
        "max_context_tokens": 2200,
        "max_history_tokens": 550,
        "num_ctx": 4096,
        "num_predict": 2048,
        "max_reasoning_steps": 3,
        "enable_self_verify": True,
        "embed_batch_size": 24,
        "preferred_models": ["qwen2.5:3b", "qwen2.5:7b", "llama3.2:3b"],
    },
    "performance": {
        "id": "performance",
        "label": "Hiệu năng cao (RAM >= 24GB / GPU >= 8GB)",
        "description": "Kích hoạt đầy đủ Hybrid RAG, Cross-Encoder Rerank tối đa 12 ứng viên và vòng suy luận đa bước mở rộng.",
        "warmup_embeddings": True,
        "warmup_reranker": True,
        "warmup_ollama": True,
        "enable_dense_retrieval": True,
        "fts_first_shortcut": False,
        "rerank_enabled": True,
        "rerank_max_candidates": 12,
        "top_k": 6,
        "max_context_tokens": 2800,
        "max_history_tokens": 850,
        "num_ctx": 6144,
        "num_predict": 2560,
        "max_reasoning_steps": 4,
        "enable_self_verify": True,
        "embed_batch_size": 32,
        "preferred_models": ["qwen2.5:7b", "qwen2.5:14b", "llama3.1:8b"],
    },
}


def _read_windows_memory_gb() -> Tuple[float, float]:
    """Đọc tổng RAM và RAM khả dụng (GB) trên Windows qua GlobalMemoryStatusEx."""
    class _MemoryStatusEx(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    stat = _MemoryStatusEx()
    stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
        gb = 1024.0 ** 3
        return round(stat.ullTotalPhys / gb, 2), round(stat.ullAvailPhys / gb, 2)
    return 8.0, 4.0


def _read_unix_memory_gb() -> Tuple[float, float]:
    """Đọc RAM tổng và khả dụng (GB) trên Linux/macOS."""
    try:
        if os.path.exists("/proc/meminfo"):
            values: Dict[str, int] = {}
            with open("/proc/meminfo", "r", encoding="utf-8") as fh:
                for line in fh:
                    parts = line.split(":", 1)
                    if len(parts) == 2:
                        num_parts = parts[1].strip().split()
                        if num_parts and num_parts[0].isdigit():
                            values[parts[0].strip()] = int(num_parts[0])
            total_kb = values.get("MemTotal", 8 * 1024 * 1024)
            avail_kb = values.get("MemAvailable", total_kb // 2)
            return round(total_kb / (1024.0 ** 2), 2), round(avail_kb / (1024.0 ** 2), 2)
        out = subprocess.check_output(["sysctl", "-n", "hw.memsize"], timeout=1.5, text=True).strip()
        total_gb = round(int(out) / (1024.0 ** 3), 2)
        return total_gb, round(total_gb * 0.5, 2)
    except Exception:
        return 8.0, 4.0


def get_memory_gb() -> Tuple[float, float]:
    """Trả về cặp (total_ram_gb, available_ram_gb)."""
    try:
        if sys.platform.startswith("win"):
            return _read_windows_memory_gb()
        return _read_unix_memory_gb()
    except Exception:
        return 8.0, 4.0


@lru_cache(maxsize=1)
def _detect_nvidia_gpu() -> Tuple[Optional[str], int]:
    """Kiểm tra GPU NVIDIA và VRAM (MiB) một lần duy nhất khi khởi động."""
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            timeout=1.5,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        if not out:
            return None, 0
        first_line = out.splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        name = parts[0] if parts else None
        vram_mb = int(float(parts[1])) if len(parts) > 1 else 0
        return name, vram_mb
    except Exception:
        return None, 0


def detect_hardware_specs() -> Dict[str, Any]:
    """Thu thập thông số phần cứng hiện tại (CPU, RAM, GPU VRAM)."""
    cpu_count = os.cpu_count() or 4
    total_ram_gb, available_ram_gb = get_memory_gb()
    gpu_name, gpu_vram_mb = _detect_nvidia_gpu()
    return {
        "cpu_count": cpu_count,
        "total_ram_gb": total_ram_gb,
        "available_ram_gb": available_ram_gb,
        "gpu_name": gpu_name,
        "gpu_vram_mb": gpu_vram_mb,
        "has_dedicated_gpu": bool(gpu_name and gpu_vram_mb >= 2000),
    }


def recommend_profile_id(specs: Dict[str, Any]) -> str:
    """Đề xuất hồ sơ hiệu năng phù hợp với cấu hình máy."""
    total_ram = float(specs.get("total_ram_gb") or 8.0)
    cpu_count = int(specs.get("cpu_count") or 4)
    vram_mb = int(specs.get("gpu_vram_mb") or 0)

    if vram_mb >= 7500 or (total_ram >= 24.0 and vram_mb >= 3800):
        return "performance"
    if total_ram <= 9.0 or (vram_mb == 0 and total_ram < 12.0) or (cpu_count <= 4 and vram_mb == 0):
        return "eco"
    return "balanced"


def get_selected_profile_mode() -> str:
    """Lấy chế độ hồ sơ người dùng đã chọn ('auto', 'eco', 'balanced', 'performance')."""
    env_mode = (os.getenv("HARDWARE_PROFILE") or "").strip().lower()
    if env_mode in VALID_PROFILE_MODES and env_mode != "auto":
        return env_mode
    saved = (get_app_setting(HARDWARE_PROFILE_SETTING_KEY, "auto") or "auto").strip().lower()
    return saved if saved in VALID_PROFILE_MODES else "auto"


def set_selected_profile_mode(mode: str) -> Dict[str, Any]:
    """Lưu chế độ hồ sơ hiệu năng vào SQLite và trả về trạng thái mới."""
    clean = (mode or "auto").strip().lower()
    if clean not in VALID_PROFILE_MODES:
        raise ValueError(f"Hồ sơ không hợp lệ: {mode}. Chỉ chấp nhận {', '.join(VALID_PROFILE_MODES)}.")
    set_app_setting(HARDWARE_PROFILE_SETTING_KEY, clean)
    return get_hardware_profile_summary()


def get_active_profile_config(mode_override: Optional[str] = None) -> Dict[str, Any]:
    """Trả về tham số runtime đã tinh chỉnh theo phần cứng và lựa chọn hiện tại."""
    specs = detect_hardware_specs()
    recommended_id = recommend_profile_id(specs)
    selected_mode = (mode_override or get_selected_profile_mode()).strip().lower()
    if selected_mode not in VALID_PROFILE_MODES:
        selected_mode = "auto"

    active_id = recommended_id if selected_mode == "auto" else selected_mode
    base = dict(PROFILE_DEFINITIONS[active_id])
    cpu_count = int(specs.get("cpu_count") or 4)

    if active_id == "eco":
        base["cpu_threads_cap"] = max(2, cpu_count // 2)
    elif active_id == "balanced":
        base["cpu_threads_cap"] = max(4, cpu_count - 2) if cpu_count > 4 else cpu_count
    else:
        base["cpu_threads_cap"] = max(4, cpu_count)

    base["selected_mode"] = selected_mode
    base["recommended_id"] = recommended_id
    base["specs"] = specs
    return base


def get_recommended_keep_alive(profile: Optional[Dict[str, Any]] = None) -> str:
    """Thời gian giữ model Ollama trong RAM/VRAM theo cấu hình và lượng RAM trống thực tế."""
    cfg = profile or get_active_profile_config()
    active_id = str(cfg.get("id") or "balanced").lower()
    specs = cfg.get("specs") or {}
    if "available_ram_gb" in specs and specs["available_ram_gb"] is not None:
        avail_ram = float(specs["available_ram_gb"])
    else:
        avail_ram = get_memory_gb()[1]
    if active_id == "eco" or avail_ram < LOW_RAM_EVICT_THRESHOLD_GB:
        return "2m"
    if avail_ram >= ABUNDANT_RAM_THRESHOLD_GB:
        return "15m"
    return "5m"


def should_warmup_on_startup(profile: Optional[Dict[str, Any]] = None) -> Tuple[bool, bool, bool]:
    """Chỉ nạp sẵn model khi khởi động nếu RAM khả dụng thực tế đủ dồi dào."""
    cfg = profile or get_active_profile_config()
    avail_ram = float((cfg.get("specs") or {}).get("available_ram_gb") or 8.0)
    w_embed = bool(cfg.get("warmup_embeddings", False)) and avail_ram >= 7.0
    w_rerank = bool(cfg.get("warmup_reranker", False)) and avail_ram >= 9.0
    w_ollama = bool(cfg.get("warmup_ollama", False)) and avail_ram >= 6.0
    return w_embed, w_rerank, w_ollama


def trim_process_memory() -> None:
    """Thu gom rác Python và trả lại các trang bộ nhớ chưa dùng về hệ điều hành."""
    gc.collect()
    try:
        import torch
        if hasattr(torch, "cuda") and torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass
    if sys.platform.startswith("win"):
        try:
            k32 = ctypes.windll.kernel32
            ps = ctypes.windll.psapi
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            ps.EmptyWorkingSet.argtypes = [ctypes.c_void_p]
            ps.EmptyWorkingSet(k32.GetCurrentProcess())
        except Exception:
            pass


class MemoryCoordinator:
    """Điều phối vòng đời VRAM/RAM nhẹ giữa BGE-M3 Embedding, Reranker và Ollama trên máy 4GB VRAM / 16GB RAM."""

    def __init__(
        self,
        low_ram_threshold_gb: float = LOW_RAM_EVICT_THRESHOLD_GB,
        abundant_ram_threshold_gb: float = ABUNDANT_RAM_THRESHOLD_GB,
    ) -> None:
        self.low_ram_threshold_gb = float(low_ram_threshold_gb)
        self.abundant_ram_threshold_gb = float(abundant_ram_threshold_gb)
        self._lock = threading.Lock()
        self._auto_evict_count = 0
        self._last_eviction_reason: Optional[str] = None
        self._last_eviction_at: Optional[str] = None

    def get_ram_pressure(self, available_ram_gb: Optional[float] = None) -> str:
        avail = float(available_ram_gb) if available_ram_gb is not None else get_memory_gb()[1]
        if avail < self.low_ram_threshold_gb:
            return "low"
        if avail >= self.abundant_ram_threshold_gb:
            return "abundant"
        return "moderate"

    def is_low_ram(self, available_ram_gb: Optional[float] = None) -> bool:
        avail = float(available_ram_gb) if available_ram_gb is not None else get_memory_gb()[1]
        return avail < self.low_ram_threshold_gb

    def _record_eviction(self, reason: str) -> None:
        with self._lock:
            self._auto_evict_count += 1
            self._last_eviction_reason = reason
            self._last_eviction_at = datetime.now(timezone.utc).isoformat()

    def reset_stats(self) -> None:
        with self._lock:
            self._auto_evict_count = 0
            self._last_eviction_reason = None
            self._last_eviction_at = None

    def _probe_loaded_models(self) -> Tuple[bool, bool]:
        embedding_loaded = False
        reranker_loaded = False
        try:
            from app.services.embedding_service import is_embedding_model_loaded
            embedding_loaded = bool(is_embedding_model_loaded())
        except Exception:
            pass
        try:
            from app.services.reranker_service import is_reranker_loaded
            reranker_loaded = bool(is_reranker_loaded())
        except Exception:
            pass
        return embedding_loaded, reranker_loaded

    def after_embedding_batch(self, reason: str = "post_upload_indexing") -> Dict[str, Any]:
        """Chủ động giải phóng BGE-M3 ngay sau khi lập chỉ mục lô xong nếu RAM trống < 4.5 GB."""
        total_ram, avail_ram = get_memory_gb()
        pressure = self.get_ram_pressure(avail_ram)
        evicted_embedding = False

        if avail_ram < self.low_ram_threshold_gb:
            try:
                from app.services.embedding_service import unload_embedding_model
                evicted_embedding = bool(unload_embedding_model(trim_os=True))
            except Exception:
                logger.debug("MemoryCoordinator failed to unload embedding model", exc_info=True)
            if evicted_embedding:
                self._record_eviction(reason)
                logger.info(
                    "🧹 [MemoryCoordinator] RAM trống %.2f GB < %.1f GB sau %s -> giải phóng BGE-M3 để nhường RAM cho Ollama.",
                    avail_ram,
                    self.low_ram_threshold_gb,
                    reason,
                )

        return {
            "evicted_embedding": evicted_embedding,
            "available_ram_gb": avail_ram,
            "total_ram_gb": total_ram,
            "threshold_gb": self.low_ram_threshold_gb,
            "pressure": pressure,
            "reason": reason if evicted_embedding else "sufficient_ram",
        }

    def prepare_for_ollama_inference(self, reason: str = "pre_ollama_inference") -> Dict[str, Any]:
        """Trước khi gọi Ollama sinh câu trả lời, giải phóng BGE-M3/Reranker nếu RAM trống < 4.5 GB."""
        total_ram, avail_ram = get_memory_gb()
        pressure = self.get_ram_pressure(avail_ram)
        evicted_embedding = False
        evicted_reranker = False

        if avail_ram < self.low_ram_threshold_gb:
            try:
                from app.services.embedding_service import unload_embedding_model
                evicted_embedding = bool(unload_embedding_model(trim_os=False))
            except Exception:
                logger.debug("MemoryCoordinator failed to unload embedding model pre-Ollama", exc_info=True)
            try:
                from app.services.reranker_service import unload_reranker_model
                evicted_reranker = bool(unload_reranker_model(trim_os=False))
            except Exception:
                logger.debug("MemoryCoordinator failed to unload reranker model pre-Ollama", exc_info=True)

            if evicted_embedding or evicted_reranker:
                trim_process_memory()
                self._record_eviction(reason)
                logger.info(
                    "🧹 [MemoryCoordinator] RAM trống %.2f GB < %.1f GB trước suy luận Ollama (%s) -> giải phóng embed=%s, rerank=%s.",
                    avail_ram,
                    self.low_ram_threshold_gb,
                    reason,
                    evicted_embedding,
                    evicted_reranker,
                )

        return {
            "evicted_embedding": evicted_embedding,
            "evicted_reranker": evicted_reranker,
            "available_ram_gb": avail_ram,
            "total_ram_gb": total_ram,
            "threshold_gb": self.low_ram_threshold_gb,
            "pressure": pressure,
            "recommended_keep_alive": get_recommended_keep_alive(),
            "reason": reason if (evicted_embedding or evicted_reranker) else "sufficient_ram",
        }

    async def aprepare_for_ollama_inference(self, reason: str = "pre_ollama_inference") -> Dict[str, Any]:
        """Phiên bản bất đồng bộ chạy trên threadpool để không chặn asyncio event loop khi lấy Lock/GC/SQLite."""
        from starlette.concurrency import run_in_threadpool

        return await run_in_threadpool(self.prepare_for_ollama_inference, reason)

    def get_memory_status(self, profile: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Ảnh chụp trạng thái RAM/VRAM & điều phối model AI phục vụ /api/v1/status và UI Settings."""
        cfg = profile or get_active_profile_config()
        specs = cfg.get("specs") or {}
        if "total_ram_gb" in specs and "available_ram_gb" in specs:
            total_ram = float(specs["total_ram_gb"])
            avail_ram = float(specs["available_ram_gb"])
        else:
            total_ram, avail_ram = get_memory_gb()

        used_ram = round(max(0.0, total_ram - avail_ram), 2)
        used_percent = round((used_ram / total_ram) * 100.0, 1) if total_ram > 0 else 0.0
        embedding_loaded, reranker_loaded = self._probe_loaded_models()
        with self._lock:
            auto_evict_count = self._auto_evict_count
            last_eviction_reason = self._last_eviction_reason
            last_eviction_at = self._last_eviction_at

        return {
            "total_ram_gb": total_ram,
            "available_ram_gb": avail_ram,
            "used_ram_gb": used_ram,
            "used_percent": used_percent,
            "low_ram_threshold_gb": self.low_ram_threshold_gb,
            "abundant_ram_threshold_gb": self.abundant_ram_threshold_gb,
            "pressure": self.get_ram_pressure(avail_ram),
            "embedding_loaded": embedding_loaded,
            "reranker_loaded": reranker_loaded,
            "recommended_keep_alive": get_recommended_keep_alive(cfg),
            "gpu_name": specs.get("gpu_name"),
            "gpu_vram_mb": int(specs.get("gpu_vram_mb") or 0),
            "auto_evict_count": auto_evict_count,
            "last_eviction_reason": last_eviction_reason,
            "last_eviction_at": last_eviction_at,
        }


memory_coordinator = MemoryCoordinator()


def get_hardware_profile_summary() -> Dict[str, Any]:
    """Dữ liệu tóm tắt trả về qua /api/v1/status và API cấu hình hiệu năng."""
    active = get_active_profile_config()
    available_profiles: List[Dict[str, Any]] = [
        {
            "id": p["id"],
            "label": p["label"],
            "description": p["description"],
            "top_k": p["top_k"],
            "num_ctx": p["num_ctx"],
            "rerank_enabled": p["rerank_enabled"],
            "fts_first_shortcut": p["fts_first_shortcut"],
            "max_reasoning_steps": p["max_reasoning_steps"],
            "preferred_models": p["preferred_models"],
        }
        for p in PROFILE_DEFINITIONS.values()
    ]
    return {
        "active_id": active["id"],
        "active_label": active["label"],
        "selected_mode": active["selected_mode"],
        "recommended_id": active["recommended_id"],
        "specs": active["specs"],
        "memory_status": memory_coordinator.get_memory_status(active),
        "runtime": {
            "top_k": active["top_k"],
            "num_ctx": active["num_ctx"],
            "max_context_tokens": active["max_context_tokens"],
            "rerank_enabled": active["rerank_enabled"],
            "fts_first_shortcut": active["fts_first_shortcut"],
            "max_reasoning_steps": active["max_reasoning_steps"],
            "embed_batch_size": active["embed_batch_size"],
            "preferred_models": active["preferred_models"],
        },
        "profiles": available_profiles,
    }
