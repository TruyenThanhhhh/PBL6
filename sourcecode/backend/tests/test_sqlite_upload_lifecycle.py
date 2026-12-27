import sqlite3
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from app.api import workspaces
from app.services.document import extractor, indexing as documents


class OfficeValidationTests(unittest.TestCase):
    def archive(self, directory, entries):
        path = Path(directory) / "test.docx"
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in entries:
                archive.writestr(name, data)
        return path

    def test_limits_and_xml_declarations(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.archive(tmp, [("word/document.xml", b"<root>ok</root>")])
            extractor._validate_office_archive(path)
            with patch.object(extractor, "MAX_OFFICE_UNCOMPRESSED_BYTES", 5):
                with self.assertRaises(ValueError):
                    extractor._validate_office_archive(path)
            path = self.archive(tmp, [("a.xml", b"<a/>"), ("b.xml", b"<b/>")])
            with patch.object(extractor, "MAX_OFFICE_ENTRIES", 1):
                with self.assertRaises(ValueError):
                    extractor._validate_office_archive(path)
            xml = '<!DOCTYPE root [<!ENTITY x "expanded">]><root>&x;</root>'
            for name in ("word/document.xml", "word/other.dat"):
                path = self.archive(tmp, [(name, xml.encode("utf-16"))])
                with self.assertRaises(ValueError):
                    extractor._validate_office_archive(path)

    def test_portable_names(self):
        self.assertEqual(extractor._sanitize_upload_name(r"C:\fakepath\CON.docx"), "_CON.docx")
        self.assertEqual(extractor._sanitize_upload_name('a:b?c*<d>|.txt'), "a_b_c__d__.txt")
        self.assertLessEqual(len(extractor._sanitize_upload_name("ệ" * 200 + ".pdf").encode()), 180)

    def test_real_office_documents(self):
        from docx import Document
        from openpyxl import Workbook
        from pptx import Presentation

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            doc = Document()
            doc.add_paragraph("Example document")
            doc.save(root / "a.docx")
            slides = Presentation()
            slide = slides.slides.add_slide(slides.slide_layouts[1])
            slide.shapes.title.text = "Example slide"
            slides.save(root / "a.pptx")
            book = Workbook()
            book.active["A1"] = "Example spreadsheet"
            book.save(root / "a.xlsx")
            for ext in ("docx", "pptx", "xlsx"):
                with self.subTest(ext=ext):
                    self.assertTrue(extractor.extract_text_from_file(root / f"a.{ext}", ext))

    def test_opaque_media_and_zip64(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.archive(tmp, [
                ("word/document.xml", b"<root/>"),
                ("word/media/image.svg", b'<!DOCTYPE svg><svg/>'),
                ("word/embeddings/object.bin", b"<binary\x00data"),
            ])
            extractor._validate_office_archive(path)
            data = path.read_bytes()
            end = data.rfind(b"PK\x05\x06")
            _, _, _, count, total, size, offset, _ = struct.unpack_from("<4s4H2LH", data, end)
            record = struct.pack("<4sQ2H2L4Q", b"PK\x06\x06", 44, 45, 45, 0, 0, count, total, size, offset)
            locator = struct.pack("<4sLQL", b"PK\x06\x07", 0, end, 1)
            ordinary = struct.pack("<4s4H2LH", b"PK\x05\x06", 0, 0, 0xFFFF, 0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0)
            path.write_bytes(data[:end] + record + locator + ordinary)
            extractor._validate_office_archive(path)


class ConnectionLifecycleTests(unittest.TestCase):
    def test_endpoint_closes_connection_on_query_error(self):
        conn = sqlite3.connect(":memory:")
        with patch.object(workspaces, "get_db_connection", return_value=conn):
            with self.assertRaises(sqlite3.OperationalError):
                workspaces.list_notebooks("ws", {"id": "user"})
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_delete_invalidates_after_commit(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.executescript("""
            CREATE TABLE workspaces (id TEXT, owner_user_id TEXT);
            CREATE TABLE documents (workspace_id TEXT, file_path TEXT);
            CREATE TABLE chunks_fts (workspace_id TEXT);
            INSERT INTO workspaces VALUES ('ws', 'user');
        """)
        with patch.object(workspaces, "get_db_connection", return_value=conn), patch.object(
            workspaces, "invalidate_workspace_vector_cache"
        ) as invalidate:
            workspaces.delete_workspace("ws", {"id": "user"})
            invalidate.assert_called_once_with("ws")
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_index_failure_rolls_back_and_preserves_original_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "test.db"
            setup = sqlite3.connect(db)
            setup.executescript("""
                CREATE TABLE documents (
                    id TEXT, workspace_id TEXT, notebook_id TEXT, file_name TEXT, file_type TEXT,
                    file_size INTEGER, file_path TEXT, content_hash TEXT, total_pages INTEGER,
                    total_chunks INTEGER, status TEXT, version_group_id TEXT, version_number INTEGER,
                    is_latest INTEGER, superseded_by TEXT, effective_date TEXT
                );
            """)
            setup.close()
            events = []

            class Cursor:
                def __init__(self, cursor):
                    self.cursor = cursor

                def execute(self, *args):
                    return self.cursor.execute(*args)

                def executemany(self, *args):
                    raise sqlite3.IntegrityError("original failure")

            class Connection:
                def __init__(self):
                    self.conn = sqlite3.connect(db, timeout=0.1)
                    self.conn.row_factory = sqlite3.Row

                def execute(self, *args):
                    return self.conn.execute(*args)

                def cursor(self):
                    return Cursor(self.conn.cursor())

                def rollback(self):
                    events.append("rollback")
                    self.conn.rollback()

                def close(self):
                    events.append("close")
                    self.conn.close()

            with patch.object(documents, "get_db_connection", side_effect=Connection), patch.object(
                documents, "_get_upload_dir", return_value=Path(tmp)
            ), patch.object(documents, "_get_embed_texts", return_value=lambda *args: None):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "original failure"):
                    documents.process_and_index_document("ws", "test.txt", b"Some document text. " * 30)
            self.assertEqual(events[-2:], ["rollback", "close"])
            check = sqlite3.connect(db, timeout=0.1)
            try:
                check.execute("BEGIN IMMEDIATE")
                self.assertEqual(check.execute("SELECT COUNT(*) FROM documents").fetchone()[0], 0)
            finally:
                check.close()
            self.assertEqual(list(Path(tmp).glob("*.txt")), [])
