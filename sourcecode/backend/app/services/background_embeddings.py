"""Bounded, coalescing executor for background embedding jobs."""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor

logger = logging.getLogger(__name__)


class EmbeddingJobPool:
    def __init__(self, workers=2, capacity=128):
        self.workers = workers
        self.capacity = capacity
        self._lock = threading.Lock()
        self._executor = None
        self._jobs = {}
        self._closed = False

    def start(self):
        with self._lock:
            self._closed = False

    def submit(self, key, fn, *args, rerun=False):
        with self._lock:
            if self._closed:
                return False
            if key in self._jobs:
                job = self._jobs[key]
                job["fn"], job["args"] = fn, args
                job["dirty"] |= bool(rerun and job["running"])
                return True
            if len(self._jobs) >= self.capacity:
                logger.warning("Embedding queue full; skipped %s", key)
                return False
            if self._executor is None:
                self._executor = ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="embedding")
            self._jobs[key] = {"fn": fn, "args": args, "running": False, "dirty": False}
            self._executor.submit(self._run, key)
            return True

    def _run(self, key):
        while True:
            with self._lock:
                job = self._jobs[key]
                job["running"] = True
                job["dirty"] = False
                fn, args = job["fn"], job["args"]
            try:
                fn(*args)
            except Exception:
                logger.exception("Background embedding failed: %s", key)
            with self._lock:
                if not job["dirty"]:
                    del self._jobs[key]
                    return

    def shutdown(self):
        with self._lock:
            self._closed = True
            executor = self._executor
        if executor:
            executor.shutdown(wait=True)
        with self._lock:
            self._executor = None


embedding_jobs = EmbeddingJobPool()
