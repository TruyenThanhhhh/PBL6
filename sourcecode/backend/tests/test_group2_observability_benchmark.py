import unittest
from fastapi.testclient import TestClient

from app.main import app
from app.observability import (
    get_observability_snapshot,
    record_turn_metrics,
    reset_observability_history,
)
from app.services.query_cache_service import QueryAnswerCache


class Group2ObservabilityAndBenchmarkTests(unittest.TestCase):
    def setUp(self):
        reset_observability_history()

    def tearDown(self):
        reset_observability_history()

    def test_observability_snapshot_computes_avg_p50_p95_and_cache_rate(self):
        record_turn_metrics(
            stage_metrics={"retrieval_ms": 10.0, "rerank_ms": 5.0, "sandbox_ms": 0.0, "llm_ms": 100.0},
            total_ms=115.0,
            cache_hit=False,
        )
        record_turn_metrics(
            stage_metrics={"retrieval_ms": 20.0, "rerank_ms": 15.0, "sandbox_ms": 30.0, "llm_ms": 200.0},
            total_ms=265.0,
            cache_hit=False,
        )
        record_turn_metrics(
            stage_metrics={"retrieval_ms": 0.0, "rerank_ms": 0.0, "sandbox_ms": 0.0, "llm_ms": 0.0},
            total_ms=2.0,
            cache_hit=True,
        )

        snap = get_observability_snapshot()
        self.assertEqual(snap["total_turns"], 3)
        self.assertEqual(snap["recent_sample_size"], 3)
        self.assertEqual(snap["turn_cache_hits"], 1)
        self.assertAlmostEqual(snap["turn_cache_hit_rate_pct"], 33.3, places=1)
        self.assertEqual(snap["latency"]["retrieval_ms"]["avg_ms"], 10.0)
        self.assertEqual(snap["latency"]["retrieval_ms"]["p50_ms"], 10.0)
        self.assertEqual(snap["latency"]["retrieval_ms"]["p95_ms"], 20.0)
        self.assertEqual(snap["latency"]["total_ms"]["p95_ms"], 265.0)

    def test_query_cache_tracks_hits_misses_and_hit_rate(self):
        cache = QueryAnswerCache(max_entries=16, ttl_seconds=60.0)
        key = cache.build_key(
            user_id="u1",
            workspace_id="ws1",
            selected_document_id=None,
            document_ids=None,
            mode="local",
            model="qwen2.5:3b",
            reasoning_mode="auto",
            query="xin chao",
        )
        self.assertIsNone(cache.get(key))
        cache.set(key, {"answer": "Chào bạn!"})
        self.assertIsNotNone(cache.get(key))
        self.assertIsNotNone(cache.get(key))

        stats = cache.stats()
        self.assertEqual(stats["hits"], 2)
        self.assertEqual(stats["misses"], 1)
        self.assertAlmostEqual(stats["hit_rate_pct"], 66.7, places=1)

    def test_status_endpoint_exposes_observability_payload(self):
        client = TestClient(app, base_url="http://localhost")
        resp = client.get("/api/v1/status")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn("observability", body)
        obs = body["observability"]
        self.assertIn("total_turns", obs)
        self.assertIn("latency", obs)
        self.assertIn("query_cache", obs)
        self.assertIn("hit_rate_pct", obs["query_cache"])

    def test_offline_golden_benchmark_passes_100_percent(self):
        from scripts.eval_benchmark import run_offline_golden_benchmark

        report = run_offline_golden_benchmark()
        summary = report["summary"]
        self.assertEqual(summary["passed"], summary["total"])
        self.assertEqual(summary["pass_rate_pct"], 100.0)
        self.assertGreaterEqual(summary["total"], 15)


if __name__ == "__main__":
    unittest.main()
