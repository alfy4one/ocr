"""Konfigurasi dari .env. Semua nilai bisa diubah tanpa menyentuh kode."""
import os
import tempfile
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
PROCESS_MODES = ("image_pages", "native_pdf")
load_dotenv(ROOT / ".env")


def _s(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _i(name: str, default: int) -> int:
    return int(_s(name, str(default)))


def _b(name: str, default: bool) -> bool:
    return _s(name, "true" if default else "false").lower() in {"1", "true", "yes", "ya", "on"}


class Settings:
    def __init__(self) -> None:
        self.api_token = _s("API_TOKEN")
        self.router_base_url = _s("ROUTER_BASE_URL", "http://100.76.249.5:20128/v1").rstrip("/")
        self.router_api_key = _s("ROUTER_API_KEY")
        self.router_model = _s("ROUTER_MODEL", "openrouter/nvidia/nemotron-3.5-super-vl:free")
        self.router_proxy = _s("ROUTER_PROXY") or None
        self.router_timeout_s = _i("ROUTER_TIMEOUT_S", 240)
        self.router_max_retries = _i("ROUTER_MAX_RETRIES", 5)
        self.router_max_tokens = _i("ROUTER_MAX_TOKENS", 8000)
        self.default_process_mode = _s("DEFAULT_PROCESS_MODE", "image_pages")
        self.default_preset = _s("DEFAULT_PRESET", "general")
        # shortcut: PDF utuh dimuat ke RAM sebagai base64 (+33%) lalu JSON; naikkan batas hanya jika RAM HP lega
        self.native_max_bytes = _i("NATIVE_MAX_MB", 20) * 1024 * 1024

        self.host = _s("HOST", "127.0.0.1")
        self.port = _i("PORT", 8000)
        work = Path(_s("WORK_DIR", "work"))
        self.work_dir = work if work.is_absolute() else ROOT / work

        self.dpi = max(200, min(300, _i("RENDER_DPI", 250)))
        self.grayscale = _b("GRAYSCALE", True)
        self.max_side_px = _i("MAX_SIDE_PX", 2600)
        self.max_image_kb = _i("MAX_IMAGE_KB", 1800)
        self.batch_image_kb = max(150, _i("BATCH_IMAGE_KB", 700))
        self.max_batch_pages = max(1, _i("MAX_BATCH_PAGES", 15))
        self.max_upload_bytes = _i("MAX_UPLOAD_MB", 100) * 1024 * 1024
        self.max_pages = _i("MAX_PAGES", 80)
        self.max_concurrent_jobs = max(1, _i("MAX_CONCURRENT_JOBS", 1))
        self.job_ttl_s = _i("JOB_TTL_MIN", 60) * 60

    @property
    def jobs_dir(self) -> Path:
        return self.work_dir / "jobs"

    @property
    def pdfs_dir(self) -> Path:
        return self.work_dir / "pdfs"

    @property
    def docs_dir(self) -> Path:
        return self.work_dir / "docs"

    @property
    def tmp_dir(self) -> Path:
        return self.work_dir / "tmp"

    @property
    def db_path(self) -> Path:
        return self.work_dir / "files.db"

    def validate(self) -> None:
        if self.api_token and len(self.api_token) < 16:
            raise RuntimeError("API_TOKEN di .env terlalu pendek (minimal 16 karakter). Kosongkan untuk mematikan autentikasi.")
        if self.default_process_mode not in PROCESS_MODES:
            raise RuntimeError(f"DEFAULT_PROCESS_MODE harus salah satu dari {PROCESS_MODES}.")
        if not self.router_api_key:
            raise RuntimeError("ROUTER_API_KEY di .env kosong.")

    def prepare_dirs(self) -> None:
        """Siapkan folder kerja permanen/sementara dan arahkan file sementara Python ke disk, bukan /tmp."""
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.pdfs_dir.mkdir(parents=True, exist_ok=True)
        (self.docs_dir / "excel").mkdir(parents=True, exist_ok=True)
        (self.docs_dir / "word").mkdir(parents=True, exist_ok=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        tempfile.tempdir = str(self.tmp_dir)
        os.environ["TMPDIR"] = str(self.tmp_dir)


settings = Settings()
