from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import tempfile
from typing import Any, Dict, List, Optional, Union
from app.config import DATABASE_PATH, DATA_DIR, UPLOAD_DIR


def get_db_connection() -> sqlite3.Connection:
    """Mở kết nối SQLite nhẹ cho mỗi request (không gọi PRAGMA journal_mode=WAL lặp lại để tránh khóa ghi)."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DATABASE_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def _ensure_columns(cursor: sqlite3.Cursor, table_name: str, columns: Dict[str, str]) -> None:
    """Bổ sung các cột mới vào bảng hiện có để tương thích ngược với dữ liệu cũ."""
    existing = {
        row["name"]
        for row in cursor.execute(f"PRAGMA table_info({table_name})").fetchall()
    }
    for col_name, col_def in columns.items():
        if col_name not in existing:
            cursor.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}")


def init_db() -> None:
    conn = get_db_connection()
    # Chỉ thiết lập chế độ WAL 1 lần duy nhất lúc khởi tạo DB (WAL được lưu bền vững trong file .db)
    conn.execute("PRAGMA journal_mode = WAL")
    cursor = conn.cursor()

    # =========================================================================
    # 0. BẢNG THEO DÕI PHIÊN BẢN SCHEMA (SCHEMA MIGRATIONS - TƯƠNG THÍCH PR #56)
    # =========================================================================
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS schema_migrations (
        version TEXT PRIMARY KEY,
        applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # =========================================================================
    # 1. PHÂN HỆ NGƯỜI DÙNG & KHÔNG GIAN LÀM VIỆC (USERS, WORKSPACES, NOTEBOOKS)
    # =========================================================================
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        email TEXT NOT NULL UNIQUE COLLATE NOCASE,
        first_name TEXT DEFAULT '',
        last_name TEXT DEFAULT '',
        name TEXT NOT NULL,
        phone TEXT DEFAULT '',
        organization TEXT DEFAULT '',
        role_title TEXT DEFAULT '',
        avatar_url TEXT DEFAULT '',
        password_hash TEXT,
        token_version INTEGER NOT NULL DEFAULT 0,
        is_admin INTEGER NOT NULL DEFAULT 0,
        google_sub TEXT UNIQUE,
        last_login_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    _ensure_columns(cursor, "users", {
        "first_name": "TEXT DEFAULT ''",
        "last_name": "TEXT DEFAULT ''",
        "phone": "TEXT DEFAULT ''",
        "organization": "TEXT DEFAULT ''",
        "role_title": "TEXT DEFAULT ''",
        "avatar_url": "TEXT DEFAULT ''",
        "last_login_at": "TIMESTAMP",
        "updated_at": "TIMESTAMP",
        "token_version": "INTEGER NOT NULL DEFAULT 0",
        "is_admin": "INTEGER NOT NULL DEFAULT 0",
    })
    # Legacy Google links may have retained an unverified local password.
    # This migration is idempotent once the password has been removed.
    cursor.execute("""
        UPDATE users SET password_hash = NULL, token_version = token_version + 1,
            updated_at = CURRENT_TIMESTAMP
        WHERE google_sub IS NOT NULL AND google_sub != '' AND password_hash IS NOT NULL
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS workspaces (
        id TEXT PRIMARY KEY,
        owner_user_id TEXT REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        description TEXT DEFAULT '',
        category TEXT DEFAULT 'Chung',
        icon TEXT DEFAULT 'folder',
        auto_metadata INTEGER DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    _ensure_columns(cursor, "workspaces", {
        "owner_user_id": "TEXT REFERENCES users(id) ON DELETE CASCADE",
        "category": "TEXT DEFAULT 'Chung'",
        "icon": "TEXT DEFAULT 'folder'",
        "auto_metadata": "INTEGER DEFAULT 1",
        "updated_at": "TIMESTAMP",
    })

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS workspace_embeddings (
        workspace_id TEXT PRIMARY KEY,
        model TEXT NOT NULL,
        dimensions INTEGER NOT NULL,
        source_text TEXT NOT NULL,
        vector BLOB NOT NULL,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
    );
    """)

    # Tạo workspace mặc định nếu chưa có
    cursor.execute("SELECT id FROM workspaces WHERE id = 'default'")
    if not cursor.fetchone():
        cursor.execute("""
        INSERT INTO workspaces (id, name, description, category, icon)
        VALUES ('default', 'Workspace Mặc Định', 'Không gian làm việc chung lưu trữ tài liệu cá nhân', 'Chung', 'folder')
        """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS notebooks (
        id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        name TEXT NOT NULL,
        description TEXT DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
    );
    """)

    # =========================================================================
    # 2. PHÂN HỆ TÀI LIỆU & KHO TRI THỨC RAG (DOCUMENTS, CHUNKS, FTS5, VECTORS)
    # =========================================================================
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS documents (
        id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        notebook_id TEXT REFERENCES notebooks(id) ON DELETE SET NULL,
        file_name TEXT NOT NULL,
        file_type TEXT NOT NULL,
        file_size INTEGER NOT NULL,
        file_path TEXT NOT NULL,
        content_hash TEXT,
        total_pages INTEGER DEFAULT 1,
        total_chunks INTEGER DEFAULT 0,
        status TEXT NOT NULL,
        error_message TEXT,
        version_group_id TEXT,
        version_number INTEGER DEFAULT 1,
        is_latest INTEGER DEFAULT 1,
        superseded_by TEXT,
        effective_date TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
    );
    """)

    _ensure_columns(cursor, "documents", {
        "notebook_id": "TEXT REFERENCES notebooks(id) ON DELETE SET NULL",
        "content_hash": "TEXT",
        "total_pages": "INTEGER DEFAULT 1",
        "error_message": "TEXT",
        "version_group_id": "TEXT",
        "version_number": "INTEGER DEFAULT 1",
        "is_latest": "INTEGER DEFAULT 1",
        "superseded_by": "TEXT",
        "effective_date": "TEXT",
    })

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS document_chunks (
        id TEXT PRIMARY KEY,
        document_id TEXT NOT NULL,
        workspace_id TEXT NOT NULL,
        chunk_index INTEGER NOT NULL,
        page_number INTEGER DEFAULT 1,
        token_count INTEGER DEFAULT 0,
        content TEXT NOT NULL,
        chunk_hash TEXT NOT NULL DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
    );
    """)

    _ensure_columns(cursor, "document_chunks", {
        "token_count": "INTEGER DEFAULT 0",
        "chunk_hash": "TEXT NOT NULL DEFAULT ''",
    })

    # Bảng ảo FTS5 (Full-Text Search) cho tìm kiếm từ khóa siêu nhanh (BM25)
    cursor.execute("""
    CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
        chunk_id UNINDEXED,
        document_id UNINDEXED,
        workspace_id UNINDEXED,
        content
    );
    """)

    # Bảng lưu vector embeddings BGE-M3
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS chunk_embeddings (
        chunk_id TEXT PRIMARY KEY,
        model TEXT NOT NULL,
        dimensions INTEGER NOT NULL,
        vector BLOB NOT NULL,
        FOREIGN KEY (chunk_id) REFERENCES document_chunks(id) ON DELETE CASCADE
    );
    """)

    # =========================================================================
    # 3. PHÂN HỆ HỘI THOẠI RAG, TRÍCH DẪN & WEB CACHE (CHAT & CITATIONS)
    # =========================================================================
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS chat_sessions (
        id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        notebook_id TEXT REFERENCES notebooks(id) ON DELETE SET NULL,
        title TEXT NOT NULL,
        mode TEXT DEFAULT 'auto',
        model_name TEXT DEFAULT 'qwen2.5:3b',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
    );
    """)

    _ensure_columns(cursor, "chat_sessions", {
        "notebook_id": "TEXT REFERENCES notebooks(id) ON DELETE SET NULL",
        "mode": "TEXT DEFAULT 'auto'",
        "model_name": "TEXT DEFAULT 'qwen2.5:3b'",
        "updated_at": "TIMESTAMP",
    })

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS chat_messages (
        id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL,
        sender TEXT NOT NULL,
        content TEXT NOT NULL,
        mode_used TEXT,
        citations_json TEXT,
        action_json TEXT,
        latency_seconds REAL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE
    );
    """)

    _ensure_columns(cursor, "chat_messages", {
        "mode_used": "TEXT",
        "action_json": "TEXT",
        "latency_seconds": "REAL",
        "model_used": "TEXT",
    })

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS web_search_cache (
        query_hash TEXT PRIMARY KEY,
        query TEXT NOT NULL,
        results_json TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        expires_at TIMESTAMP NOT NULL
    );
    """)

    # =========================================================================
    # 4. PHÂN HỆ HỌC TẬP, GHI CHÚ & NGHIÊN CỨU (STUDY & RESEARCH ARTIFACTS)
    # =========================================================================
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS notes (
        id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        notebook_id TEXT REFERENCES notebooks(id) ON DELETE SET NULL,
        document_id TEXT REFERENCES documents(id) ON DELETE SET NULL,
        title TEXT NOT NULL,
        content TEXT NOT NULL,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS study_artifacts (
        id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        document_id TEXT REFERENCES documents(id) ON DELETE CASCADE,
        artifact_type TEXT NOT NULL,
        title TEXT NOT NULL,
        data_json TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS research_projects (
        id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        notebook_id TEXT REFERENCES notebooks(id) ON DELETE SET NULL,
        title TEXT NOT NULL,
        question TEXT NOT NULL,
        status TEXT DEFAULT 'draft',
        selected_doc_ids TEXT,
        report_markdown TEXT DEFAULT '',
        mode TEXT DEFAULT 'local',
        allow_web INTEGER DEFAULT 0,
        step INTEGER DEFAULT 0,
        citations_json TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
    );
    """)

    _ensure_columns(cursor, "research_projects", {
        "mode": "TEXT DEFAULT 'local'",
        "allow_web": "INTEGER DEFAULT 0",
        "step": "INTEGER DEFAULT 0",
        "citations_json": "TEXT",
    })

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS user_activities (
        id TEXT PRIMARY KEY,
        workspace_id TEXT NOT NULL,
        activity_type TEXT NOT NULL,
        message TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # =========================================================================
    # 5. CHỈ MỤC TĂNG TỐC TRUY VẤN (INDEXES)
    # =========================================================================
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_workspaces_owner ON workspaces(owner_user_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_notebooks_workspace ON notebooks(workspace_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_docs_workspace ON documents(workspace_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_docs_notebook ON documents(notebook_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_docs_hash ON documents(workspace_id, content_hash);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_docs_version_group ON documents(workspace_id, version_group_id, version_number);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_docs_latest ON documents(workspace_id, is_latest);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_chunks_doc ON document_chunks(document_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_chunks_doc_idx ON document_chunks(document_id, chunk_index);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_chunks_workspace ON document_chunks(workspace_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_chunks_workspace_hash ON document_chunks(workspace_id, chunk_hash);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_sessions_workspace ON chat_sessions(workspace_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_messages_session ON chat_messages(session_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_messages_session_created ON chat_messages(session_id, created_at);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_notes_workspace ON notes(workspace_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_artifacts_workspace ON study_artifacts(workspace_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_research_workspace ON research_projects(workspace_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_activities_workspace ON user_activities(workspace_id);")

    # =========================================================================
    # 6. GHI NHẬN CÁC PHIÊN BẢN MIGRATION ĐÃ ÁP DỤNG
    # =========================================================================
    _record_schema_migrations(cursor)

    conn.commit()
    conn.close()


SCHEMA_MIGRATIONS: List[str] = [
    "2026.12.25_wal_composite_indexes_chunk_hash",
    "2026.12.27_composite_indexes_chunks_messages",
]


def _record_schema_migrations(cursor: sqlite3.Cursor) -> None:
    """Đảm bảo các phiên bản schema hiện hành được ghi nhận idempotent trong `schema_migrations`."""
    for version in SCHEMA_MIGRATIONS:
        cursor.execute(
            "INSERT OR IGNORE INTO schema_migrations (version) VALUES (?)",
            (version,),
        )


def get_schema_version() -> Optional[str]:
    """Trả về mã phiên bản schema mới nhất đã áp dụng trong `schema_migrations`."""
    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT version FROM schema_migrations ORDER BY applied_at DESC, rowid DESC LIMIT 1"
        ).fetchone()
        return str(row["version"]) if row and row["version"] is not None else None
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def list_applied_migrations() -> List[Dict[str, Any]]:
    """Liệt kê toàn bộ lịch sử migration đã áp dụng trên cơ sở dữ liệu."""
    conn = get_db_connection()
    try:
        rows = conn.execute(
            "SELECT version, applied_at FROM schema_migrations ORDER BY applied_at ASC, rowid ASC"
        ).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def backup_database_safe(
    dest_path: Optional[Union[str, Path]] = None,
    pages_per_step: int = 250,
) -> Path:
    """
    Sao lưu an toàn cơ sở dữ liệu `knowledge.db` bằng SQLite Online Backup API (`sqlite3.Connection.backup()`).
    Hoạt động an toàn ngay cả khi DB đang bật chế độ WAL và có nhiều lệnh sao lưu đồng thời.
    """
    if dest_path is None:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        target = DATA_DIR / "backups" / f"knowledge_backup_{timestamp}.db"
    else:
        target = Path(dest_path)

    target.parent.mkdir(parents=True, exist_ok=True)
    fd, raw_tmp = tempfile.mkstemp(
        dir=str(target.parent),
        prefix=f".{target.stem}_",
        suffix=".tmp",
    )
    os.close(fd)
    tmp_path = Path(raw_tmp)

    src_conn: Optional[sqlite3.Connection] = None
    dst_conn: Optional[sqlite3.Connection] = None
    try:
        src_conn = get_db_connection()
        dst_conn = sqlite3.connect(tmp_path, timeout=30)
        src_conn.backup(dst_conn, pages=max(1, int(pages_per_step)))
        dst_conn.commit()
    except Exception:
        if dst_conn is not None:
            dst_conn.close()
            dst_conn = None
        if src_conn is not None:
            src_conn.close()
            src_conn = None
        tmp_path.unlink(missing_ok=True)
        raise
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()

    os.replace(tmp_path, target)
    return target


def backup_database(
    destination: Optional[Union[str, Path]] = None,
    pages_per_step: int = 250,
) -> Path:
    """Alias tương thích gọi `backup_database_safe()`."""
    return backup_database_safe(dest_path=destination, pages_per_step=pages_per_step)


def get_app_setting(key: str, default: Optional[str] = None) -> Optional[str]:
    """Đọc cấu hình hệ thống lưu trong SQLite."""
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default
    except sqlite3.Error:
        return default
    finally:
        conn.close()


def set_app_setting(key: str, value: str) -> None:
    """Lưu cấu hình hệ thống vào SQLite."""
    conn = get_db_connection()
    try:
        conn.execute(
            """
            INSERT INTO app_settings (key, value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = CURRENT_TIMESTAMP
            """,
            (key, value),
        )
        conn.commit()
    finally:
        conn.close()
