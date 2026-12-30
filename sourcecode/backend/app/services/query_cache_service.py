"""Bộ nhớ đệm truy vấn & câu trả lời ngắn hạn (TTL + LRU + tự vô hiệu hóa theo workspace_data_version)."""
import copy
import re
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple


def _normalize_cache_query(query: str) -> str:
    return re.sub(r"\s+", " ", (query or "").strip().lower())


class QueryAnswerCache:
    """
    LRU + TTL cache theo khóa:
    (user_id, workspace_id, selected_document_id, sorted_doc_ids, mode, model, reasoning_mode, normalized_query, ws_version)
    Tự động vô hiệu hóa tức thì khi tài liệu trong workspace thay đổi (bump_workspace_version).
    """

    def __init__(self, max_entries: int = 128, ttl_seconds: float = 300.0):
        self._max_entries = max(16, int(max_entries))
        self._ttl_seconds = max(5.0, float(ttl_seconds))
        self._lock = threading.Lock()
        self._entries: "OrderedDict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]]" = OrderedDict()
        self._workspace_versions: Dict[str, int] = {}
        self._global_version: int = 0
        self._hits: int = 0
        self._misses: int = 0

    def get_workspace_version(self, workspace_id: str) -> int:
        with self._lock:
            return self._workspace_versions.get(workspace_id, 0)

    def bump_workspace_version(self, workspace_id: Optional[str] = None) -> int:
        """Tăng phiên bản dữ liệu của workspace (hoặc tăng global_version + xóa toàn bộ nếu workspace_id is None)."""
        with self._lock:
            if workspace_id is None:
                self._entries.clear()
                self._global_version += 1
                for ws_id in list(self._workspace_versions.keys()):
                    self._workspace_versions[ws_id] = self._workspace_versions.get(ws_id, 0) + 1
                return self._global_version
            new_ver = self._workspace_versions.get(workspace_id, 0) + 1
            self._workspace_versions[workspace_id] = new_ver
            # Chủ động dọn các bản ghi cũ của workspace để giải phóng RAM ngay lập tức
            stale_keys = [k for k in self._entries if len(k) > 1 and k[1] == workspace_id]
            for k in stale_keys:
                self._entries.pop(k, None)
            return new_ver

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._workspace_versions.clear()
            self._global_version += 1
            self._hits = 0
            self._misses = 0

    def build_key(
        self,
        *,
        user_id: Optional[str],
        workspace_id: str,
        selected_document_id: Optional[str],
        document_ids: Optional[List[str]],
        mode: str,
        model: str,
        reasoning_mode: str,
        query: str,
        top_k: int = 8,
    ) -> Tuple[Any, ...]:
        doc_tuple = tuple(sorted({str(d) for d in (document_ids or []) if d}))
        norm_q = _normalize_cache_query(query)
        with self._lock:
            global_ver = self._global_version
            ws_ver = self._workspace_versions.get(workspace_id, 0)
        return (
            (user_id or "").strip(),
            workspace_id,
            (selected_document_id or "").strip(),
            doc_tuple,
            (mode or "auto").strip().lower(),
            (model or "").strip(),
            (reasoning_mode or "auto").strip().lower(),
            norm_q,
            int(top_k),
            global_ver,
            ws_ver,
        )

    def get(self, key: Tuple[Any, ...]) -> Optional[Dict[str, Any]]:
        now = time.monotonic()
        with self._lock:
            item = self._entries.get(key)
            if item is None:
                self._misses += 1
                return None
            expires_at, payload = item
            if now >= expires_at:
                self._entries.pop(key, None)
                self._misses += 1
                return None
            self._entries.move_to_end(key)
            self._hits += 1
            return copy.deepcopy(payload)

    def set(self, key: Tuple[Any, ...], payload: Dict[str, Any]) -> None:
        if not payload or not str(payload.get("answer") or "").strip():
            return
        now = time.monotonic()
        expires_at = now + self._ttl_seconds
        snapshot = copy.deepcopy(payload)
        with self._lock:
            # Không ghi đè nếu phiên bản toàn cục hoặc workspace vừa thay đổi trong lúc LLM đang sinh câu trả lời
            ws_id = key[1]
            key_global_ver = key[-2]
            key_ws_ver = key[-1]
            if self._global_version != key_global_ver or self._workspace_versions.get(ws_id, 0) != key_ws_ver:
                return
            self._entries[key] = (expires_at, snapshot)
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def stats(self) -> Dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            expired = [k for k, (exp, _) in self._entries.items() if now >= exp]
            for k in expired:
                self._entries.pop(k, None)
            total_lookups = self._hits + self._misses
            hit_rate = round((self._hits / total_lookups) * 100.0, 1) if total_lookups > 0 else 0.0
            return {
                "entries": len(self._entries),
                "max_entries": self._max_entries,
                "ttl_seconds": self._ttl_seconds,
                "hits": self._hits,
                "misses": self._misses,
                "hit_rate_pct": hit_rate,
            }


query_answer_cache = QueryAnswerCache()
