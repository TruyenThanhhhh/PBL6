from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional
from app.config import DATABASE_PATH, DATA_DIR, UPLOAD_DIR


def get_db_connection() -> sqlite3.Connection:
    """Mở kết nối SQLite nhẹ cho mỗi request (không gọi PRAGMA journal_mode=WAL lặp lại để tránh khóa ghi)."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DATABASE_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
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
    conn.execute("PRAGMA synchronous = NORMAL")
    cursor = conn.cursor()

    # =========================================================================
    # 0. BẢNG THEO DÕI PHIÊN BẢN SCHEMA (SCHEMA MIGRATIONS)
    # =========================================================================
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS schema_migrations (
        version INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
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
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
    );
    """)

    _ensure_columns(cursor, "document_chunks", {
        "token_count": "INTEGER DEFAULT 0",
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
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_chunks_workspace ON document_chunks(workspace_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_sessions_workspace ON chat_sessions(workspace_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_messages_session ON chat_messages(session_id);")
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


SCHEMA_MIGRATIONS: List[tuple[int, str]] = [
    (1, "001_initial_core_schema"),
    (2, "002_document_versioning_and_chat_metadata"),
    (3, "003_sqlite_wal_lifecycle_and_migrations"),
]


def _record_schema_migrations(cursor: sqlite3.Cursor) -> None:
    """Đảm bảo các phiên bản schema hiện hành được ghi nhận idempotent trong `schema_migrations`."""
    applied = {
        int(row["version"])
        for row in cursor.execute("SELECT version FROM schema_migrations").fetchall()
    }
    for version, name in SCHEMA_MIGRATIONS:
        if version not in applied:
            cursor.execute(
                "INSERT INTO schema_migrations (version, name) VALUES (?, ?)",
                (version, name),
            )


def get_schema_version() -> int:
    """Trả về số phiên bản schema mới nhất đã áp dụng trong `schema_migrations`."""
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
        return int(row["v"]) if row and row["v"] is not None else 0
    except sqlite3.Error:
        return 0
    finally:
        conn.close()


def list_applied_migrations() -> List[Dict[str, Any]]:
    """Liệt kê toàn bộ lịch sử migration đã áp dụng trên cơ sở dữ liệu."""
    conn = get_db_connection()
    try:
        rows = conn.execute(
            "SELECT version, name, applied_at FROM schema_migrations ORDER BY version ASC"
        ).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def backup_database(
    destination: Optional[Path] = None,
    pages_per_step: int = 250,
) -> Path:
    """
    Sao lưu an toàn cơ sở dữ liệu `knowledge.db` bằng SQLite Online Backup API (`sqlite3.Connection.backup()`).
    Hoạt động an toàn ngay cả khi DB đang bật chế độ WAL và có request đọc/ghi song song.
    """
    if destination is None:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        dest_path = DATA_DIR / "backups" / f"knowledge_backup_{timestamp}.db"
    else:
        dest_path = Path(destination)

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(dest_path.suffix + ".tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    src_conn = get_db_connection()
    dst_conn = sqlite3.connect(tmp_path, timeout=30)
    try:
        src_conn.backup(dst_conn, pages=max(1, int(pages_per_step)))
        dst_conn.commit()
    except Exception:
        dst_conn.close()
        src_conn.close()
        tmp_path.unlink(missing_ok=True)
        raise
    else:
        dst_conn.close()
        src_conn.close()

    tmp_path.replace(dest_path)
    return dest_path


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
