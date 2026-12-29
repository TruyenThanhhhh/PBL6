import os
from pathlib import Path

# Thư mục gốc dự án
BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"
if ENV_FILE.exists():
    for env_line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        env_line = env_line.strip()
        if not env_line or env_line.startswith("#") or "=" not in env_line:
            continue
        env_key, env_value = env_line.split("=", 1)
        os.environ.setdefault(env_key.strip(), env_value.strip().strip('"').strip("'"))
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
DATABASE_PATH = DATA_DIR / "knowledge.db"

# Cấu hình AI & LLM
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
DEFAULT_LLM_MODEL = os.getenv("DEFAULT_LLM_MODEL", "qwen2.5:7b")
OLLAMA_TIMEOUT = float(os.getenv("OLLAMA_TIMEOUT", "300.0"))
OLLAMA_MAX_CONCURRENCY = max(1, int(os.getenv("OLLAMA_MAX_CONCURRENCY", "1")))
VISION_MODEL = os.getenv("VISION_MODEL", "qwen3-vl:2b-instruct")
VISION_MODEL_FALLBACK = os.getenv("VISION_MODEL_FALLBACK", "qwen2.5vl:3b")

# Rate Limiting cho Auth endpoints (chống brute-force)
AUTH_RATE_LIMIT_MAX_REQUESTS = max(1, int(os.getenv("AUTH_RATE_LIMIT_MAX_REQUESTS", "10")))
AUTH_RATE_LIMIT_WINDOW_SECONDS = max(1, int(os.getenv("AUTH_RATE_LIMIT_WINDOW_SECONDS", "60")))

# Cấu hình RAG & Chunking
CHUNK_SIZE = 1100      # ký tự mỗi chunk (tăng để giữ ngữ cảnh liên kết tốt hơn)
CHUNK_OVERLAP = 200    # độ gối đầu giữa các chunk
TOP_K_RETRIEVAL = int(os.getenv("TOP_K_RETRIEVAL", "4"))    # số chunk tối ưu đưa vào LLM trên CPU

# Hybrid retrieval: lấy rộng rồi fuse bằng RRF, sau đó rerank.
RETRIEVAL_CANDIDATE_MULTIPLIER = int(os.getenv("RETRIEVAL_CANDIDATE_MULTIPLIER", "4"))
RRF_K = int(os.getenv("RRF_K", "60"))
RERANK_ENABLED = os.getenv("RERANK_ENABLED", "true").lower() == "true"
RERANK_MODEL = os.getenv("RERANK_MODEL", "jinaai/jina-reranker-v2-base-multilingual")
RERANK_MAX_CANDIDATES = int(os.getenv("RERANK_MAX_CANDIDATES", "12"))
RERANK_BATCH_SIZE = int(os.getenv("RERANK_BATCH_SIZE", "8"))
FASTEMBED_CACHE_DIR = Path(
    os.getenv("FASTEMBED_CACHE_DIR")
    or os.getenv("FASTEMBED_CACHE_PATH")
    or str(DATA_DIR / "model_cache" / "fastembed")
)

# Search, embedding and network fallback
ENABLE_DENSE_RETRIEVAL = os.getenv("ENABLE_DENSE_RETRIEVAL", "true").lower() == "true"
SIMILARITY_CUTOFF = float(os.getenv("SIMILARITY_CUTOFF", "0.28"))
# Hỗ trợ: 'sentence_transformers' (PyTorch CPU mặc định), 'onnx' (ONNX Runtime nếu cài onnxruntime+optimum), hoặc 'fastembed'
EMBEDDING_BACKEND = os.getenv("EMBEDDING_BACKEND", "sentence_transformers")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3")
EMBEDDING_ONNX_FILE = os.getenv("EMBEDDING_ONNX_FILE", "")
EMBEDDING_BATCH_SIZE = int(os.getenv("EMBEDDING_BATCH_SIZE", "16"))
WEB_SEARCH_ENABLED = os.getenv("WEB_SEARCH_ENABLED", "true").lower() == "true"
DUCKDUCKGO_API_URL = os.getenv("DUCKDUCKGO_API_URL", "https://api.duckduckgo.com/")
WEB_SEARCH_TIMEOUT = float(os.getenv("WEB_SEARCH_TIMEOUT", "5"))
UPLOAD_MAX_BYTES = int(os.getenv("UPLOAD_MAX_BYTES", str(25 * 1024 * 1024)))

# Authentication and Google OpenID Connect
from urllib.parse import urlsplit

FRONTEND_BASE_URL = os.getenv("FRONTEND_BASE_URL", "http://localhost:5174").rstrip("/")
_frontend_url = urlsplit(FRONTEND_BASE_URL)
if (
    _frontend_url.scheme not in {"http", "https"} or not _frontend_url.hostname
    or _frontend_url.username is not None or _frontend_url.password is not None
    or _frontend_url.path or _frontend_url.query or _frontend_url.fragment
):
    raise ValueError("FRONTEND_BASE_URL must be an absolute HTTP(S) origin")
TRUSTED_HOSTS = [
    host.strip() for host in os.getenv("TRUSTED_HOSTS", "localhost,127.0.0.1").split(",") if host.strip()
]
APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
DEFAULT_APP_SECRET_KEY = "dev-only-change-this-secret-before-deploying"
APP_SECRET_KEY = os.getenv("APP_SECRET_KEY", DEFAULT_APP_SECRET_KEY)

_DEFAULT_CORS_ORIGINS = [
    "http://localhost:5174",
    "http://127.0.0.1:5174",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]
if FRONTEND_BASE_URL not in _DEFAULT_CORS_ORIGINS:
    _DEFAULT_CORS_ORIGINS.insert(0, FRONTEND_BASE_URL)

_RAW_CORS_ORIGINS = os.getenv("CORS_ALLOWED_ORIGINS")
if _RAW_CORS_ORIGINS is not None:
    _PARSED_CORS_ORIGINS = [
        origin.strip()
        for origin in _RAW_CORS_ORIGINS.split(",")
        if origin.strip() and origin.strip() != "*"
    ]
    if not _PARSED_CORS_ORIGINS:
        import logging as _logging

        _logging.getLogger(__name__).warning(
            "⚠️ CORS_ALLOWED_ORIGINS rỗng hoặc chứa '*' không hợp lệ khi bật allow_credentials=True; "
            "tự động quay về danh sách localhost mặc định."
        )
        CORS_ALLOWED_ORIGINS = list(_DEFAULT_CORS_ORIGINS)
    else:
        CORS_ALLOWED_ORIGINS = _PARSED_CORS_ORIGINS
else:
    CORS_ALLOWED_ORIGINS = list(_DEFAULT_CORS_ORIGINS)
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
GOOGLE_REDIRECT_URI = os.getenv(
    "GOOGLE_REDIRECT_URI", "http://localhost:8000/api/v1/auth/google/callback"
)
SESSION_HTTPS_ONLY = os.getenv("SESSION_HTTPS_ONLY", "false").lower() == "true"

# Phân quyền quản trị hệ thống (hardware-profile, free-memory)
SYSTEM_ADMIN_EMAILS = {
    email.strip().lower()
    for email in os.getenv("SYSTEM_ADMIN_EMAILS", "").split(",")
    if email.strip()
}
SYSTEM_LOCAL_ONLY_MODE = os.getenv("SYSTEM_LOCAL_ONLY_MODE", "false").lower() == "true"

