"""Unit tests for Issue #45: Reusing chunk vector embeddings via chunk_hash on document v1 -> v2 updates."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import app.database as db_mod  # noqa: E402
import app.services.document.indexing as indexing_mod  # noqa: E402
import app.services.document_service as doc_mod  # noqa: E402


def _make_deterministic_embedder():
    calls = []

    def _embed(texts, **_kwargs):
        calls.append(list(texts))
        out = []
        for t in texts:
            seed = sum(ord(ch) for ch in t) % 997
            out.append([float((seed + i) % 100) / 100.0 for i in range(8)])
        return out

    return _embed, calls


class ChunkEmbeddingReuseTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmp_dir.name)
        self.orig_db_path = db_mod.DATABASE_PATH
        self.orig_data_dir = db_mod.DATA_DIR
        self.orig_db_upload = db_mod.UPLOAD_DIR
        self.orig_doc_upload = doc_mod.UPLOAD_DIR

        db_mod.DATA_DIR = tmp_path / "data"
        db_mod.UPLOAD_DIR = db_mod.DATA_DIR / "uploads"
        db_mod.DATABASE_PATH = db_mod.DATA_DIR / "test_chunk_reuse.db"
        doc_mod.UPLOAD_DIR = db_mod.UPLOAD_DIR
        db_mod.init_db()

    def tearDown(self):
        db_mod.DATABASE_PATH = self.orig_db_path
        db_mod.DATA_DIR = self.orig_data_dir
        db_mod.UPLOAD_DIR = self.orig_db_upload
        doc_mod.UPLOAD_DIR = self.orig_doc_upload
        self.tmp_dir.cleanup()

    def test_v2_version_update_reuses_unchanged_chunk_vectors_and_reduces_embed_calls(self):
        embed_fn, embed_calls = _make_deterministic_embedder()

        v1_pages = [
            {
                "page": i,
                "text": (
                    f"Mục {i}: Quy định kỹ thuật chuẩn phần {i}.\n"
                    f"Nội dung chi tiết phiên bản gốc của mục số {i} trong hệ thống."
                ),
            }
            for i in range(1, 11)
        ]
        # v2: giữ nguyên 8 trang, trang 2 chỉ đổi CRLF/khoảng trắng (hash sau chuẩn hóa vẫn trùng),
        # trang 5 sửa dòng nội dung phía sau tiêu đề -> 9/10 trang + cả outline đều tái sử dụng được!
        v2_pages = [dict(p) for p in v1_pages]
        v2_pages[1]["text"] = (
            "  Mục 2: Quy định kỹ thuật chuẩn phần 2.\r\n"
            "Nội dung chi tiết   phiên bản gốc của mục số 2 trong hệ thống.  "
        )
        v2_pages[4]["text"] = (
            "Mục 5: Quy định kỹ thuật chuẩn phần 5.\n"
            "Nội dung CẬP NHẬT v2: Thay đổi định mức và quy trình kiểm duyệt mới."
        )

        with patch("app.services.document_service.embed_texts", side_effect=embed_fn), \
             patch("app.services.document_service.extract_text_from_file", return_value=v1_pages):
            v1 = doc_mod.process_and_index_document(
                "default",
                "quy_che.txt",
                b"v1-raw-bytes-content",
            )

        # 10 trang + 1 chunk cây mục lục tài liệu (Document Outline) = 11 chunks
        self.assertEqual(v1["total_chunks"], 11)
        self.assertEqual(v1["reused_chunks"], 0)
        self.assertEqual(v1["embedded_chunks"], 11)
        self.assertTrue(v1["dense_indexed"])
        self.assertEqual(len(embed_calls), 1)
        self.assertEqual(len(embed_calls[0]), 11)

        embed_calls.clear()
        with patch("app.services.document_service.embed_texts", side_effect=embed_fn), \
             patch("app.services.document_service.extract_text_from_file", return_value=v2_pages):
            v2 = doc_mod.process_and_index_document(
                "default",
                "quy_che.txt",
                b"v2-raw-bytes-content",
                replace_document_id=v1["document_id"],
            )

        # Chỉ đúng 1/11 chunk thay đổi phải gọi embed_texts (giảm >90% số chunk cần embed)
        self.assertEqual(v2["version_number"], 2)
        self.assertEqual(v2["version_group_id"], v1["version_group_id"])
        self.assertEqual(v2["total_chunks"], 11)
        self.assertEqual(v2["reused_chunks"], 10)
        self.assertEqual(v2["embedded_chunks"], 1)
        self.assertTrue(v2["dense_indexed"])
        self.assertFalse(v2["vector_pending"])
        self.assertEqual(len(embed_calls), 1)
        self.assertEqual(len(embed_calls[0]), 1)
        self.assertIn("CẬP NHẬT v2", embed_calls[0][0])

        # Xác nhận toàn bộ 11 chunks của v2 đều có vector và 10 chunk trùng hash khớp từng byte với v1
        conn = db_mod.get_db_connection()
        try:
            v1_vecs = {
                row["chunk_hash"]: row["vector"]
                for row in conn.execute(
                    """
                    SELECT dc.chunk_hash, ce.vector
                    FROM document_chunks dc
                    JOIN chunk_embeddings ce ON ce.chunk_id = dc.id
                    WHERE dc.document_id = ?
                    """,
                    (v1["document_id"],),
                ).fetchall()
            }
            v2_rows = conn.execute(
                """
                SELECT dc.chunk_index, dc.chunk_hash, ce.model, ce.dimensions, ce.vector
                FROM document_chunks dc
                JOIN chunk_embeddings ce ON ce.chunk_id = dc.id
                WHERE dc.document_id = ?
                ORDER BY dc.chunk_index ASC
                """,
                (v2["document_id"],),
            ).fetchall()
            self.assertEqual(len(v2_rows), 11)
            reused_byte_matches = 0
            for row in v2_rows:
                self.assertEqual(row["model"], indexing_mod.EMBEDDING_MODEL)
                self.assertEqual(row["dimensions"], 8)
                if row["chunk_hash"] in v1_vecs:
                    self.assertEqual(row["vector"], v1_vecs[row["chunk_hash"]])
                    reused_byte_matches += 1
            self.assertEqual(reused_byte_matches, 10)
        finally:
            conn.close()

    def test_workspace_isolation_and_embedding_model_guard(self):
        embed_fn, embed_calls = _make_deterministic_embedder()
        # 2 trang (< 3 trang nên không tạo outline chunk chứa tên file)
        pages = [
            {"page": i, "text": f"Kiến thức nền tảng mục {i} dùng chung cho kiểm thử tái sử dụng vector."}
            for i in range(1, 3)
        ]

        conn = db_mod.get_db_connection()
        try:
            conn.execute("INSERT INTO workspaces (id, name) VALUES ('ws_other', 'Other WS')")
            conn.commit()
        finally:
            conn.close()

        with patch("app.services.document_service.embed_texts", side_effect=embed_fn), \
             patch("app.services.document_service.extract_text_from_file", return_value=pages):
            doc_a = doc_mod.process_and_index_document("default", "doc_a.txt", b"doc-a-bytes")
            self.assertEqual(len(embed_calls[-1]), 2)

            # 1. Tài liệu khác trong CÙNG workspace có nội dung chunk trùng -> tái sử dụng 100%, 0 lần gọi embed_texts
            embed_calls.clear()
            doc_b = doc_mod.process_and_index_document("default", "doc_b.txt", b"doc-b-different-file-bytes")
            self.assertEqual(doc_b["reused_chunks"], 2)
            self.assertEqual(doc_b["embedded_chunks"], 0)
            self.assertTrue(doc_b["dense_indexed"])
            self.assertEqual(embed_calls, [])

            # 2. Workspace KHÁC không được tái sử dụng chéo workspace
            embed_calls.clear()
            doc_other_ws = doc_mod.process_and_index_document("ws_other", "doc_c.txt", b"doc-c-bytes")
            self.assertEqual(doc_other_ws["reused_chunks"], 0)
            self.assertEqual(doc_other_ws["embedded_chunks"], 2)
            self.assertEqual(len(embed_calls), 1)
            self.assertEqual(len(embed_calls[0]), 2)

            # 3. Nếu vector cũ thuộc model khác -> KHÔNG tái sử dụng mà phải embed lại bằng EMBEDDING_MODEL hiện hành
            conn_m = db_mod.get_db_connection()
            try:
                conn_m.execute(
                    "UPDATE chunk_embeddings SET model = 'legacy-incompatible-model' WHERE chunk_id IN "
                    "(SELECT id FROM document_chunks WHERE workspace_id = 'default')"
                )
                conn_m.commit()
            finally:
                conn_m.close()

            embed_calls.clear()
            doc_model_change = doc_mod.process_and_index_document(
                "default",
                "doc_a_v2.txt",
                b"doc-a-v2-bytes",
                replace_document_id=doc_a["document_id"],
            )
            self.assertEqual(doc_model_change["reused_chunks"], 0)
            self.assertEqual(doc_model_change["embedded_chunks"], 2)
            self.assertEqual(len(embed_calls), 1)
            self.assertEqual(len(embed_calls[0]), 2)

    def test_v2_with_small_diff_runs_synchronously_for_non_mock_embedder(self):
        # Dùng hàm Python thuần (không phải MagicMock) để kiểm chứng nhánh production run_sync_embed
        embed_fn, embed_calls = _make_deterministic_embedder()
        self.assertFalse(indexing_mod._is_mocked_callable(embed_fn))

        v1_pages = [
            {
                "page": i,
                "text": f"Chương {i}: Tiêu đề chương {i}.\nNội dung tài liệu dài có nhiều phân đoạn độc lập #{i}.",
            }
            for i in range(1, 9)
        ]
        v2_pages = [dict(p) for p in v1_pages]
        v2_pages[0]["text"] = "Chương 1: Tiêu đề chương 1.\nBổ sung quy định mở đầu v2."
        v2_pages[7]["text"] = "Chương 8: Tiêu đề chương 8.\nBổ sung phụ lục cuối v2."

        # Tải v1 bằng _index_chunk_vectors_in_batches (mô phỏng luồng nền đã hoàn tất)
        with patch.object(indexing_mod, "_get_embed_texts", return_value=embed_fn), \
             patch("app.services.document_service.extract_text_from_file", return_value=v1_pages), \
             patch.object(indexing_mod, "_schedule_background_chunk_embeddings", side_effect=lambda ch: (indexing_mod._index_chunk_vectors_in_batches(ch), True)[1]):
            v1 = doc_mod.process_and_index_document("default", "manual.txt", b"manual-v1")

        # 8 trang + 1 chunk outline = 9 chunks
        self.assertEqual(v1["total_chunks"], 9)
        self.assertEqual(sum(len(c) for c in embed_calls), 9)

        # Tải v2: 7/9 chunk tái sử dụng, chỉ 2 chunk mới (<= 4) -> hoàn tất đồng bộ ngay không cần chờ nền!
        embed_calls.clear()
        with patch.object(indexing_mod, "_get_embed_texts", return_value=embed_fn), \
             patch("app.services.document_service.extract_text_from_file", return_value=v2_pages), \
             patch.object(indexing_mod, "_schedule_background_chunk_embeddings") as mock_bg:
            v2 = doc_mod.process_and_index_document(
                "default",
                "manual.txt",
                b"manual-v2",
                auto_version=True,
            )

        self.assertEqual(v2["version_number"], 2)
        self.assertEqual(v2["reused_chunks"], 7)
        self.assertEqual(v2["embedded_chunks"], 2)
        self.assertTrue(v2["dense_indexed"])
        self.assertFalse(v2["vector_pending"])
        mock_bg.assert_not_called()
        self.assertEqual(len(embed_calls), 1)
        self.assertEqual(len(embed_calls[0]), 2)

    def test_rebuild_document_from_source_reuses_unchanged_chunks(self):
        embed_fn, embed_calls = _make_deterministic_embedder()
        v1_pages = [
            {
                "page": i,
                "text": f"Phần {i}: Tiêu đề phần {i}.\nDữ liệu huấn luyện mô hình ngôn ngữ nội bộ số {i}.",
            }
            for i in range(1, 6)
        ]
        rebuilt_pages = [dict(p) for p in v1_pages]
        rebuilt_pages[2]["text"] = "Phần 3: Tiêu đề phần 3.\nNội dung mới sau khi cải thiện bộ trích xuất."

        with patch("app.services.document_service.embed_texts", side_effect=embed_fn), \
             patch("app.services.document_service.extract_text_from_file", return_value=v1_pages):
            doc = doc_mod.process_and_index_document("default", "rebuild_me.txt", b"raw-source")

        embed_calls.clear()
        with patch("app.services.document_service.embed_texts", side_effect=embed_fn), \
             patch("app.services.document_service.extract_text_from_file", return_value=rebuilt_pages):
            res = doc_mod.rebuild_document_from_source(doc["document_id"], sync_vectors=True)

        # 5 trang + 1 outline = 6 chunks; tái sử dụng 5/6 chunks, chỉ gọi embed_texts cho 1 chunk thay đổi
        self.assertTrue(res["rebuilt"])
        self.assertEqual(res["total_chunks"], 6)
        self.assertEqual(res["reused_chunks"], 5)
        self.assertEqual(res["dense_indexed"], 6)
        self.assertFalse(res["vector_pending"])
        self.assertEqual(len(embed_calls), 1)
        self.assertEqual(len(embed_calls[0]), 1)
        self.assertIn("cải thiện bộ trích xuất", embed_calls[0][0])


if __name__ == "__main__":
    unittest.main()
