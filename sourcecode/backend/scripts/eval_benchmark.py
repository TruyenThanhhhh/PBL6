"""Automated 20-case AI Evaluation Benchmark CLI for Personal AI Knowledge Platform (PBL6).

Usage:
    cd sourcecode/backend
    python scripts/eval_benchmark.py [--model auto]
"""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

from app.services import ai_router, intent_service  # noqa: E402

DEFAULT_WS_ID = "a7c59340-db90-4c34-8fd5-6b6fe6ecd5ff"
DOC_HDT = "a53832cb-8f3a-4256-96f8-b0158a811d3c"
DOC_N3 = "a990cd7f-489f-4d69-9157-c1c0f9ba802f"
DOC_TOAN9 = "e5b5987b-334a-49d3-9c26-f685a9c38679"


def _has_any(text: str, needles: list[str]) -> bool:
    low = (text or "").lower()
    return any(n.lower() in low for n in needles)


def _has_all(text: str, needles: list[str]) -> bool:
    low = (text or "").lower()
    return all(n.lower() in low for n in needles)


INTENT_CASES = [
    ("I1_QUIZ", "Tạo cho tôi 5 câu hỏi trắc nghiệm về hằng đẳng thức đáng nhớ", "create_quiz"),
    ("I2_INFO_GUARD", "Bài kiểm tra trắc nghiệm trong tài liệu nói về nội dung gì?", "rag_qa"),
    ("I3_EXPORT_PREV", "Xuất câu trả lời vừa rồi ra file PDF giúp tôi", "export_previous"),
    ("I4_FLASHCARDS", "Làm flashcard ôn 10 từ vựng Bài 1 Mimikara N3", "create_flashcards"),
    ("I5_MATH_QA", "Giải phương trình bậc 2 x^2 - 5x + 6 = 0", "deep_reasoning"),
    ("I6_COMPOSE_DOCX", "Viết bảng tổng hợp công thức Toán 9 ra file Word docx", "compose_document"),
]

RAG_CASES = [
    {
        "id": "Q1_HDT7",
        "query": "hằng đẳng thức số 7 là gì",
        "sdoc": DOC_HDT,
        "dlist": None,
        "history": [],
        "check": lambda ans, cits: _has_any(ans, ["a³ - b³", "a^3 - b^3"]) and _has_any(ans, ["(a - b)", "(a-b)"]),
    },
    {
        "id": "Q2_CH9",
        "query": "Nội dung chương 9: Hai đường thẳng cắt nhau thỏa mãn điều kiện K",
        "sdoc": DOC_TOAN9,
        "dlist": None,
        "history": [],
        "check": lambda ans, cits: _has_any(ans, ["điều kiện k", "giao điểm", "bước 1"]) and "không chứa thông tin" not in ans.lower(),
    },
    {
        "id": "Q3_CJK",
        "query": "後半 là gì",
        "sdoc": DOC_N3,
        "dlist": None,
        "history": [],
        "check": lambda ans, cits: "こうはん" in ans and "phần cuối" in ans.lower() and not _has_any(ans, ["是指", "对应的", "在提供"]),
    },
    {
        "id": "Q4_N3_BAI3",
        "query": "Liệt kê 5 từ đầu tiên của Bài 3 kèm phiên âm và nghĩa",
        "sdoc": DOC_N3,
        "dlist": None,
        "history": [],
        "check": lambda ans, cits: _has_all(ans, ["飾り", "遊び", "集まり", "教え", "踊り"]) and "12 bài học" not in ans.lower(),
    },
    {
        "id": "Q5_OOS_FERMAT",
        "query": "Trong tài liệu Toán 9 có chứng minh định lý Fermat lớn không?",
        "sdoc": DOC_TOAN9,
        "dlist": None,
        "history": [],
        "check": lambda ans, cits: _has_any(ans, ["không chứa", "không có", "không đề cập", "không tìm thấy"]),
    },
    {
        "id": "Q6_TRICK_INTEGRAL",
        "query": "Tài liệu Hằng đẳng thức đáng nhớ có dạy về tích phân và đạo hàm không?",
        "sdoc": DOC_HDT,
        "dlist": None,
        "history": [],
        "check": lambda ans, cits: _has_any(ans, ["không dạy", "không chứa", "không đề cập", "không có"]),
    },
    {
        "id": "Q7A_ISOLATION",
        "query": "後半 là gì",
        "sdoc": None,
        "dlist": None,
        "history": [
            {"role": "user", "content": "nội dung chương 9"},
            {"role": "assistant", "content": "Chương 9 nói về hai đường thẳng cắt nhau thỏa mãn điều kiện K."},
        ],
        "check": lambda ans, cits: "こうはん" in ans and "phần cuối" in ans.lower() and "chương 9" not in ans.lower(),
    },
    {
        "id": "Q7B_FOLLOWUP",
        "query": "Giải thích rõ hơn bước 3 của chương này",
        "sdoc": DOC_TOAN9,
        "dlist": None,
        "history": [
            {"role": "user", "content": "nội dung chương 9"},
            {"role": "assistant", "content": "Chương 9: Hai đường thẳng cắt nhau thỏa mãn điều kiện K gồm 3 bước giải."},
        ],
        "check": lambda ans, cits: _has_any(ans, ["điều kiện k", "thay", "tìm m", "đối chiếu"]),
    },
    {
        "id": "Q8_MULTI_DOC_3TICKED",
        "query": "Trong kho tài liệu hiện tại có những tài liệu nào và mỗi tài liệu nói về chủ đề chính gì?",
        "sdoc": None,
        "dlist": [DOC_HDT, DOC_N3, DOC_TOAN9],
        "history": [],
        "check": lambda ans, cits: (
            all(c.get("source_type") != "web" for c in cits)
            and _has_any(ans, ["hằng đẳng thức", "hang-dang-thuc"])
            and _has_any(ans, ["mimikara", "từ vựng"])
            and _has_any(ans, ["toán 9", "toan 9"])
        ),
    },
]

REASONING_CASES = [
    {
        "id": "R1_FRUSTUM_DEEP",
        "query": "Cho hình nón cụt có bán kính 2 đáy lần lượt là 15cm và 10cm, chiều cao 24cm. Tính đường sinh, diện tích xung quanh, diện tích toàn phần và thể tích của hình nón cụt đó.",
        "doc": DOC_TOAN9,
        "check": lambda ans: _has_any(ans, ["24,5", "24.5"]) and _has_any(ans, ["1.925", "1925"]) and _has_any(ans, ["2.946", "2946"]) and _has_any(ans, ["11.938", "11938"]),
    },
    {
        "id": "R2_ALGEBRA_GENERAL",
        "query": "Cho x - y = 5 và xy = 6. Áp dụng hằng đẳng thức đáng nhớ trong tài liệu, hãy tính giá trị biểu thức B = x³ - y³ + (x - y)²",
        "doc": DOC_HDT,
        "check": lambda ans: "240" in ans and "226" not in ans,
    },
    {
        "id": "R3_CYLINDER_DEEP",
        "query": "Một hình trụ có bán kính đáy R = 7cm và chiều cao h = 10cm. Dựa vào công thức trong tài liệu Toán 9, tính chu vi đáy, diện tích xung quanh và thể tích hình trụ đó.",
        "doc": DOC_TOAN9,
        "check": lambda ans: _has_any(ans, ["43,98", "43.98"]) and _has_any(ans, ["439,82", "439.82"]) and _has_any(ans, ["1.539,38", "1539.38", "1539,38"]),
    },
    {
        "id": "R4_COMPARE_SOLIDS",
        "query": "So sánh thể tích hình nón cụt (R=15cm, r=10cm, h=24cm) với hình trụ có bán kính đáy 12cm và chiều cao 24cm. Hình nào có thể tích lớn hơn và lớn hơn bao nhiêu phần trăm?",
        "doc": DOC_TOAN9,
        "check": lambda ans: _has_any(ans, ["11.938", "11938"]) and _has_any(ans, ["10.857", "10857"]) and _has_any(ans, ["9,95", "9.95"]),
    },
    {
        "id": "R5_EXCEL_COUNT_COMPARE",
        "query": "Trong file từ vựng Mimikara N3, Bài 1 và Bài 2 bài nào có nhiều từ vựng hơn và chênh lệch bao nhiêu từ?",
        "doc": DOC_N3,
        "check": lambda ans: "136" in ans and "116" in ans and "20" in ans and "760" not in ans,
    },
]


async def run_benchmark(model_id: str, workspace_id: str) -> dict:
    report = {"model": model_id, "intents": [], "rag": [], "reasoning": []}

    print(f"=== 1. INTENT CLASSIFICATION (6 CASES) ===", flush=True)
    for cid, q, exp in INTENT_CASES:
        got = intent_service.classify_chat_intent(q).kind
        ok = got == exp
        report["intents"].append({"id": cid, "ok": ok, "expected": exp, "got": got})
        print(f"  [{'PASS' if ok else 'FAIL'}] {cid}: exp={exp} got={got}", flush=True)

    print(f"\n=== 2. AI TRUY VẤN RAG (9 CASES · model={model_id}) ===", flush=True)
    for c in RAG_CASES:
        t0 = time.perf_counter()
        res = await ai_router.answer_query(
            workspace_id=workspace_id,
            query=c["query"],
            model=model_id,
            history=c["history"],
            selected_document_id=c["sdoc"],
            document_ids=c["dlist"],
            mode="local_only",
            reasoning_mode="auto",
        )
        dt = round(time.perf_counter() - t0, 2)
        ans = (res.get("answer") or "").split("---GỢI Ý TIẾP THEO---")[0].strip()
        cits = res.get("citations") or []
        ok = bool(c["check"](ans, cits))
        report["rag"].append({"id": c["id"], "ok": ok, "elapsed": dt, "model": res.get("model_used"), "cits": len(cits)})
        print(f"  [{'PASS' if ok else 'FAIL'}] {c['id']} ({dt}s | {res.get('model_used')} | cits={len(cits)})", flush=True)

    print(f"\n=== 3. AI SUY LUẬN & PYTHON SANDBOX (5 CASES · model={model_id}) ===", flush=True)
    for c in REASONING_CASES:
        t0 = time.perf_counter()
        tokens, done_p, meta = [], {}, {}
        async for raw in ai_router.stream_query(
            workspace_id=workspace_id,
            query=c["query"],
            model=model_id,
            history=[],
            selected_document_id=c["doc"],
            mode="local_only",
            reasoning_mode="deep",
        ):
            if not raw.startswith("data: "):
                continue
            try:
                ev = json.loads(raw[6:].strip())
            except Exception:
                continue
            if "delta" in ev:
                tokens.append(ev["delta"])
            if "model_used" in ev or "citations" in ev:
                meta.update(ev)
            if ev.get("done"):
                done_p = ev
        dt = round(time.perf_counter() - t0, 2)
        ans = (done_p.get("answer") or "".join(tokens)).split("---GỢI Ý TIẾP THEO---")[0].strip()
        ok = bool(c["check"](ans))
        report["reasoning"].append({"id": c["id"], "ok": ok, "elapsed": dt, "model": meta.get("model_used"), "cits": len(meta.get("citations") or [])})
        print(f"  [{'PASS' if ok else 'FAIL'}] {c['id']} ({dt}s | {meta.get('model_used')} | cits={len(meta.get('citations') or [])})", flush=True)

    ip = sum(x["ok"] for x in report["intents"])
    rp = sum(x["ok"] for x in report["rag"])
    sp = sum(x["ok"] for x in report["reasoning"])
    tot = ip + rp + sp
    avg_rag = round(sum(x["elapsed"] for x in report["rag"]) / len(report["rag"]), 2)
    avg_reas = round(sum(x["elapsed"] for x in report["reasoning"]) / len(report["reasoning"]), 2)
    print(f"\n=== SUMMARY: TOTAL {tot}/20 ({tot/20*100:.1f}%) | Intent {ip}/6 | RAG {rp}/9 (avg {avg_rag}s) | Reasoning {sp}/5 (avg {avg_reas}s) ===", flush=True)
    return report


def run_offline_golden_benchmark() -> dict:
    """Chạy bộ benchmark định lượng khép kín (không cần Ollama/DB cục bộ có sẵn)."""
    import math
    import sqlite3
    import tempfile
    from unittest.mock import patch

    from app import database
    from app.services import document_diff_service, reasoning_service, retrieval_service

    def _p95(vals: list[float]) -> float:
        if not vals:
            return 0.0
        s = sorted(vals)
        idx = min(len(s) - 1, max(0, math.ceil(0.95 * len(s)) - 1))
        return round(s[idx], 2)

    report: dict = {
        "mode": "offline_golden",
        "intents": [],
        "retrieval": [],
        "sandbox": [],
        "version_diff": [],
        "summary": {},
    }

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        db_path = Path(tmpdir) / "golden_eval.db"
        with (
            patch.object(database, "DATABASE_PATH", db_path),
            patch("app.config.ENABLE_DENSE_RETRIEVAL", False),
            patch("app.config.RERANK_ENABLED", False),
        ):
            database.init_db()
            conn = database.get_db_connection()
            ws_id = "ws-golden-eval"
            try:
                conn.execute(
                    "INSERT INTO workspaces (id, name, description, owner_user_id) VALUES (?, ?, ?, NULL)",
                    (ws_id, "Golden Eval Workspace", "Offline benchmark"),
                )

                golden_docs = [
                    (
                        "doc-hdt",
                        "hang-dang-thuc-dang-nho.pdf",
                        [
                            (1, "Hằng đẳng thức số 1 (Bình phương của một tổng): (a + b)^2 = a^2 + 2ab + b^2."),
                            (2, "Hằng đẳng thức số 7 (Hiệu hai lập phương): a^3 - b^3 = (a - b)(a^2 + ab + b^2)."),
                        ],
                    ),
                    (
                        "doc-n3",
                        "mimikara-n3-vocab.xlsx",
                        [
                            (1, "Bài 3 | 後半 (こうはん): phần cuối, nửa sau | 飾り (かざり): đồ trang trí | 遊び (あそび): trò chơi."),
                            (2, "Bài 4 | 集まり (あつまり): cuộc tụ họp | 教え (おしえ): lời dạy | 踊り (おどり): điệu nhảy."),
                        ],
                    ),
                    (
                        "doc-law-v1",
                        "thong-tu-gia-v1.pdf",
                        [
                            (1, "Điều 1. Phạm vi điều chỉnh: Quy định mức trần giá dịch vụ là 100.000 VNĐ/lượt áp dụng từ năm 2024."),
                        ],
                    ),
                    (
                        "doc-law-v2",
                        "thong-tu-gia-v2.pdf",
                        [
                            (1, "Điều 1. Phạm vi điều chỉnh: Quy định mức trần giá dịch vụ là 120.000 VNĐ/lượt áp dụng từ năm 2026."),
                        ],
                    ),
                ]
                for doc_id, fname, pages in golden_docs:
                    ftype = Path(fname).suffix.lstrip(".") or "pdf"
                    conn.execute(
                        "INSERT INTO documents (id, workspace_id, file_name, file_type, file_path, file_size, status, total_pages, total_chunks) "
                        "VALUES (?, ?, ?, ?, ?, ?, 'indexed', ?, ?)",
                        (doc_id, ws_id, fname, ftype, f"/tmp/{fname}", 1024, len(pages), len(pages)),
                    )
                    for idx, (pnum, text) in enumerate(pages):
                        conn.execute(
                            "INSERT INTO document_chunks (id, document_id, workspace_id, chunk_index, page_number, content) "
                            "VALUES (?, ?, ?, ?, ?, ?)",
                            (f"{doc_id}-c{idx}", doc_id, ws_id, idx, pnum, text),
                        )
                conn.commit()
            finally:
                conn.close()

            # 1. Intent Classification
            for cid, q, exp in INTENT_CASES:
                got = intent_service.classify_chat_intent(q).kind
                report["intents"].append({"id": cid, "ok": got == exp, "expected": exp, "got": got})

            # 2. Retrieval Recall@4 & Out-of-Scope Abstention
            retrieval_cases = [
                ("RET_HDT7", "hằng đẳng thức số 7 hiệu hai lập phương", "doc-hdt", "a^3 - b^3", True),
                ("RET_HDT1", "bình phương của một tổng", "doc-hdt", "(a + b)^2", True),
                ("RET_CJK_N3", "後半 nghĩa là gì", "doc-n3", "こうはん", True),
                ("RET_LAW_2026", "mức trần giá dịch vụ năm 2026", "doc-law-v2", "120.000", True),
                ("RET_OOS_FERMAT", "định lý Fermat lớn chứng minh", None, "", False),
            ]
            ret_latencies: list[float] = []
            for cid, q, sdoc, expected_needle, should_hit in retrieval_cases:
                t0 = time.perf_counter()
                hits = retrieval_service.search_relevant_chunks(ws_id, q, top_k=4, document_id=sdoc)
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                ret_latencies.append(elapsed_ms)
                joined = " ".join(str(h.get("content") or "") for h in hits)
                if should_hit:
                    ok = bool(hits) and (expected_needle.lower() in joined.lower())
                else:
                    ok = len(hits) == 0
                report["retrieval"].append({"id": cid, "ok": ok, "hits": len(hits), "elapsed_ms": elapsed_ms})

            # 3. Python Sandbox Math Verification
            sandbox_cases = [
                (
                    "SB_ALGEBRA",
                    {"hieu_x_y": 5, "xy": 6},
                    [
                        "x3_tru_y3 = hieu_x_y ** 3 + 3 * xy * hieu_x_y",
                        "B = x3_tru_y3 + hieu_x_y ** 2",
                    ],
                    "240",
                ),
                (
                    "SB_CYLINDER",
                    {"R": 7, "h": 10},
                    ["V = round(pi * (R ** 2) * h, 2)"],
                    "1539.38",
                ),
                (
                    "SB_FRUSTUM",
                    {"R": 15, "r": 10, "h": 24},
                    ["V = round((1 / 3) * pi * h * (R**2 + R * r + r**2), 2)"],
                    "11938.05",
                ),
            ]
            sb_latencies: list[float] = []
            for cid, vars_dict, exprs, expected_val in sandbox_cases:
                t0 = time.perf_counter()
                res = asyncio.run(reasoning_service.evaluate_python_sandbox_async(vars_dict, exprs))
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                sb_latencies.append(elapsed_ms)
                final_val = str(res.get("final_result") if res.get("final_result") is not None else "")
                ok = bool(res.get("ok")) and (expected_val in final_val)
                report["sandbox"].append({"id": cid, "ok": ok, "got": final_val[:80], "elapsed_ms": elapsed_ms})

            # 4. Version Diff Detection
            diff_res = document_diff_service.compute_document_diff(
                ws_id, old_document_id="doc-law-v1", new_document_id="doc-law-v2"
            )
            diff_blob = json.dumps(diff_res, ensure_ascii=False)
            diff_ok = bool(diff_res) and ("120.000" in diff_blob) and ("100.000" in diff_blob)
            report["version_diff"].append({"id": "DIFF_LAW_V1_V2", "ok": diff_ok})

    all_items = report["intents"] + report["retrieval"] + report["sandbox"] + report["version_diff"]
    passed = sum(1 for item in all_items if item["ok"])
    total = len(all_items)
    report["summary"] = {
        "passed": passed,
        "total": total,
        "pass_rate_pct": round((passed / total) * 100.0, 1) if total else 0.0,
        "intent_passed": sum(1 for x in report["intents"] if x["ok"]),
        "intent_total": len(report["intents"]),
        "retrieval_passed": sum(1 for x in report["retrieval"] if x["ok"]),
        "retrieval_total": len(report["retrieval"]),
        "sandbox_passed": sum(1 for x in report["sandbox"] if x["ok"]),
        "sandbox_total": len(report["sandbox"]),
        "version_diff_passed": sum(1 for x in report["version_diff"] if x["ok"]),
        "version_diff_total": len(report["version_diff"]),
        "retrieval_p95_ms": _p95(ret_latencies),
        "sandbox_p95_ms": _p95(sb_latencies),
    }
    print(
        f"=== OFFLINE GOLDEN BENCHMARK: {passed}/{total} ({report['summary']['pass_rate_pct']}%) | "
        f"Intent {report['summary']['intent_passed']}/{report['summary']['intent_total']} | "
        f"Retrieval {report['summary']['retrieval_passed']}/{report['summary']['retrieval_total']} (P95 {report['summary']['retrieval_p95_ms']}ms) | "
        f"Sandbox {report['summary']['sandbox_passed']}/{report['summary']['sandbox_total']} (P95 {report['summary']['sandbox_p95_ms']}ms) | "
        f"VersionDiff {report['summary']['version_diff_passed']}/{report['summary']['version_diff_total']} ===",
        flush=True,
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run automated AI evaluation benchmark.")
    parser.add_argument("--model", default="auto", help="Model ID (auto, qwen2.5:3b, gemma3:4b, qwen2.5:7b)")
    parser.add_argument("--workspace", default=DEFAULT_WS_ID, help="Workspace ID")
    parser.add_argument(
        "--offline-golden",
        action="store_true",
        help="Run self-contained offline golden benchmark without requiring Ollama or local DB fixtures.",
    )
    parser.add_argument("--json-out", default="", help="Optional path to save JSON benchmark report.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if pass rate < 100%%.")
    args = parser.parse_args()
    if args.offline_golden:
        result = run_offline_golden_benchmark()
    else:
        result = asyncio.run(run_benchmark(args.model, args.workspace))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.strict and args.offline_golden and result["summary"]["passed"] < result["summary"]["total"]:
        sys.exit(1)
