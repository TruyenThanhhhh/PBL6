"""Tests verifying Issue #42 modularization of llm_service, document_service, and retrieval_service."""
import importlib
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


class BackendServiceModularizationTestCase(unittest.TestCase):
    def test_subpackages_import_cleanly_and_facades_expose_all_exports(self):
        expected_modules = [
            "app.services.llm.common",
            "app.services.llm.cloud_byok",
            "app.services.llm.ollama_client",
            "app.services.llm.sanitizer",
            "app.services.llm.tabular_shortcuts",
            "app.services.llm.prompts",
            "app.services.llm.rag_generation",
            "app.services.llm_service",
            "app.services.document.common",
            "app.services.document.tabular",
            "app.services.document.pdf_ocr",
            "app.services.document.extractor",
            "app.services.document.indexing",
            "app.services.document_service",
            "app.services.retrieval.common",
            "app.services.retrieval.vector_cache",
            "app.services.retrieval.intent_lookup",
            "app.services.retrieval.chunk_processing",
            "app.services.retrieval.hybrid_search",
            "app.services.retrieval_service",
        ]
        for mod_name in expected_modules:
            mod = importlib.import_module(mod_name)
            self.assertIsNotNone(mod)

        import app.services.document_service as doc_facade
        import app.services.llm_service as llm_facade
        import app.services.retrieval_service as ret_facade

        for facade in (llm_facade, doc_facade, ret_facade):
            self.assertTrue(getattr(facade, "__all__", None))
            for symbol in facade.__all__:
                self.assertTrue(
                    hasattr(facade, symbol),
                    f"Facade {facade.__name__} missing exported symbol {symbol}",
                )

    def test_facade_monkeypatching_propagates_to_subpackages(self):
        import app.services.document.common as doc_common
        import app.services.document_service as doc_facade
        import app.services.llm.common as llm_common
        import app.services.retrieval.common as ret_common
        import app.services.retrieval.vector_cache as ret_vc
        import app.services.retrieval_service as ret_facade

        # Shared live cache object
        self.assertIs(ret_facade._VECTOR_CACHE, ret_vc._VECTOR_CACHE)

        # Patching facade attributes propagates into sub-package resolvers
        sentinel_embed = object()
        with patch.object(doc_facade, "embed_texts", sentinel_embed):
            self.assertIs(doc_common._get_embed_texts(), sentinel_embed)

        sentinel_rerank = object()
        with patch.object(ret_facade, "rerank_documents", sentinel_rerank):
            self.assertIs(ret_common._get_rerank_documents(), sentinel_rerank)

        sentinel_status = object()
        with patch("app.services.llm_service.check_ollama_status", sentinel_status):
            self.assertIs(
                llm_common._resolve_llm_attr("check_ollama_status", None),
                sentinel_status,
            )


if __name__ == "__main__":
    unittest.main()
