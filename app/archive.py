"""Arsip permanen PDF, Excel, dan Word berbasis disk + indeks SQLite (anti-duplikat nama + ukuran)."""
import contextlib
import re
import shutil
import sqlite3
import time
import uuid
import zipfile
from pathlib import Path

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
ZIP_MAGIC = b"PK\x03\x04"

EXT_TYPE = {
    ".pdf": "pdf",
    ".xlsx": "excel",
    ".xlsm": "excel",
    ".xls": "excel",
    ".docx": "word",
    ".doc": "word",
}
MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
    ".xls": "application/vnd.ms-excel",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
}
_PREFIX_RE = re.compile(r"^\d{8}_\d{6}_[0-9a-f]{8,16}_(.+)$")


class UnsupportedFileError(ValueError):
    """Berkas bukan PDF, Excel, atau Word yang valid."""


def safe_filename(filename: str, default_ext: str = "") -> str:
    raw = (filename or "").replace("\\", "/")
    base = Path(raw).name
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", base).strip(" .") or "dokumen"
    if default_ext and not clean.lower().endswith(default_ext.lower()):
        clean = clean + default_ext
    if len(clean) > 120:
        ext = Path(clean).suffix
        clean = clean[: 120 - len(ext)].rstrip(" .") + ext
    return clean


def _normalize_for_dedupe(name: str) -> str:
    low = safe_filename(name).lower()
    # Tangani arsip lama yang sempat bernama .pdf.pdf agar tetap terdeteksi sebagai duplikat.
    while low.endswith(".pdf.pdf"):
        low = low[:-4]
    return low


def _display_from_archived(name: str) -> str:
    m = _PREFIX_RE.match(name)
    out = m.group(1) if m else name
    while out.lower().endswith(".pdf.pdf"):
        out = out[:-4]
    return out


def _detect_zip_office(path: Path, expected_type: str) -> bool:
    prefix = "xl/" if expected_type == "excel" else "word/"
    try:
        with zipfile.ZipFile(path, "r") as zf:
            return any(n.startswith(prefix) for n in zf.namelist())
    except zipfile.BadZipFile:
        return False


def validate_file(path: Path, filename: str) -> tuple[str, str]:
    """Validasi ekstensi + signature biner. Kembalikan (file_type, clean_filename)."""
    clean = safe_filename(filename)
    ext = Path(clean).suffix.lower()
    file_type = EXT_TYPE.get(ext)
    if not file_type:
        raise UnsupportedFileError(
            "Format belum didukung. Kirim file PDF, Excel (.xlsx/.xlsm/.xls), atau Word (.docx/.doc)."
        )

    with path.open("rb") as f:
        head = f.read(8)

    if file_type == "pdf":
        if not head.startswith(b"%PDF-"):
            raise UnsupportedFileError("Berkas bukan PDF valid (header tidak diawali %PDF-).")
    elif ext in {".xlsx", ".xlsm", ".docx"}:
        if not head.startswith(ZIP_MAGIC) or not _detect_zip_office(path, file_type):
            raise UnsupportedFileError(f"Berkas {ext} tidak valid atau bukan dokumen {file_type.capitalize()} asli.")
    elif ext in {".xls", ".doc"}:
        if not head.startswith(OLE_MAGIC):
            raise UnsupportedFileError(f"Berkas {ext} tidak valid atau bukan dokumen {file_type.capitalize()} asli.")
    return file_type, clean


def media_type_for(filename: str) -> str:
    return MEDIA_TYPES.get(Path(filename).suffix.lower(), "application/octet-stream")


class FileArchive:
    """Indeks SQLite permanen + penyimpanan disk permanen tanpa fitur hapus otomatis."""

    def __init__(self, work_dir: Path, db_path: Path) -> None:
        self.work_dir = work_dir.resolve()
        self.db_path = db_path
        self.pdfs_dir = self.work_dir / "pdfs"
        self.docs_dir = self.work_dir / "docs"

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _target_dir(self, file_type: str) -> Path:
        if file_type == "pdf":
            return self.pdfs_dir
        return self.docs_dir / file_type

    def init(self) -> None:
        self.pdfs_dir.mkdir(parents=True, exist_ok=True)
        (self.docs_dir / "excel").mkdir(parents=True, exist_ok=True)
        (self.docs_dir / "word").mkdir(parents=True, exist_ok=True)
        with contextlib.closing(self._connect()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    orig_name TEXT NOT NULL,
                    norm_name TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    file_type TEXT NOT NULL,
                    stored_path TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(norm_name, size_bytes)
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_files_type ON files(file_type)")
        self.backfill_existing()

    def backfill_existing(self) -> int:
        """Daftarkan file lama di work/pdfs & work/docs ke SQLite agar ikut terlindungi anti-duplikat."""
        added = 0
        scan = [("pdf", self.pdfs_dir), ("excel", self.docs_dir / "excel"), ("word", self.docs_dir / "word")]
        with contextlib.closing(self._connect()) as conn, conn:
            for ftype, folder in scan:
                if not folder.exists():
                    continue
                for p in sorted(folder.iterdir()):
                    if not p.is_file():
                        continue
                    orig = _display_from_archived(p.name)
                    norm = _normalize_for_dedupe(orig)
                    size = p.stat().st_size
                    rel = p.resolve().relative_to(self.work_dir).as_posix()
                    ts = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(p.stat().st_mtime))
                    cur = conn.execute(
                        """
                        INSERT OR IGNORE INTO files (orig_name, norm_name, size_bytes, file_type, stored_path, created_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (orig, norm, size, ftype, rel, ts),
                    )
                    added += cur.rowcount
        return added

    @staticmethod
    def _row_dict(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "filename": row["orig_name"],
            "size_bytes": row["size_bytes"],
            "file_type": row["file_type"],
            "created_at": row["created_at"],
        }

    def save_if_new(self, src_path: Path, filename: str, file_type: str, tag: str = "") -> tuple[dict, bool]:
        """Simpan file secara permanen jika (nama, ukuran) belum ada. Kembalikan (meta, saved_baru)."""
        # shortcut: dedupe pakai (nama_file, ukuran_byte); ganti ke SHA-256 jika nama beda tapi isi sama perlu ditolak.
        clean = safe_filename(filename)
        norm = _normalize_for_dedupe(clean)
        size = src_path.stat().st_size
        token = tag or uuid.uuid4().hex[:12]
        dest_dir = self._target_dir(file_type)
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_name = f"{time.strftime('%Y%m%d_%H%M%S')}_{token}_{clean}"
        dest_path = dest_dir / dest_name
        rel_path = dest_path.resolve().relative_to(self.work_dir).as_posix()
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%S")

        with contextlib.closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT id, orig_name, size_bytes, file_type, stored_path, created_at FROM files WHERE norm_name = ? AND size_bytes = ?",
                (norm, size),
            ).fetchone()
            if existing:
                stored_abs = (self.work_dir / existing["stored_path"]).resolve()
                if stored_abs.exists():
                    conn.rollback()
                    return self._row_dict(existing), False
                shutil.copy2(src_path, dest_path)
                conn.execute(
                    "UPDATE files SET orig_name = ?, stored_path = ?, file_type = ?, created_at = ? WHERE id = ?",
                    (clean, rel_path, file_type, now_iso, existing["id"]),
                )
                row = conn.execute(
                    "SELECT id, orig_name, size_bytes, file_type, created_at FROM files WHERE id = ?",
                    (existing["id"],),
                ).fetchone()
                conn.commit()
                return self._row_dict(row), True

            shutil.copy2(src_path, dest_path)
            try:
                cur = conn.execute(
                    """
                    INSERT INTO files (orig_name, norm_name, size_bytes, file_type, stored_path, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (clean, norm, size, file_type, rel_path, now_iso),
                )
                row = conn.execute(
                    "SELECT id, orig_name, size_bytes, file_type, created_at FROM files WHERE id = ?",
                    (cur.lastrowid,),
                ).fetchone()
                conn.commit()
                return self._row_dict(row), True
            except BaseException:
                conn.rollback()
                dest_path.unlink(missing_ok=True)
                raise

    def list_files(self, file_type: str = "", q: str = "", limit: int = 200) -> dict:
        limit = max(1, min(500, int(limit)))
        where, params = [], []
        if file_type in {"pdf", "excel", "word"}:
            where.append("file_type = ?")
            params.append(file_type)
        if q.strip():
            where.append("norm_name LIKE ?")
            params.append(f"%{q.strip().lower()}%")
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        with contextlib.closing(self._connect()) as conn:
            rows = conn.execute(
                f"SELECT id, orig_name, size_bytes, file_type, created_at FROM files {clause} ORDER BY id DESC LIMIT ?",
                (*params, limit),
            ).fetchall()
            counts_raw = conn.execute(
                "SELECT file_type, COUNT(*) AS cnt FROM files GROUP BY file_type"
            ).fetchall()
        counts = {"total": 0, "pdf": 0, "excel": 0, "word": 0}
        for r in counts_raw:
            counts[r["file_type"]] = r["cnt"]
            counts["total"] += r["cnt"]
        return {"files": [self._row_dict(r) for r in rows], "counts": counts}

    def count(self) -> int:
        with contextlib.closing(self._connect()) as conn:
            return int(conn.execute("SELECT COUNT(*) FROM files").fetchone()[0])

    def get_file(self, file_id: int) -> tuple[Path, dict] | None:
        with contextlib.closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT id, orig_name, size_bytes, file_type, stored_path, created_at FROM files WHERE id = ?",
                (file_id,),
            ).fetchone()
        if not row:
            return None
        abs_path = (self.work_dir / row["stored_path"]).resolve()
        if not abs_path.is_relative_to(self.work_dir) or not abs_path.exists():
            return None
        return abs_path, self._row_dict(row)


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        arc = FileArchive(root, root / "files.db")
        arc.init()

        legacy = root / "pdfs" / "20261215_120000_07ebf71c108e_laporan.pdf.pdf"
        legacy.write_bytes(b"%PDF-1.4\nlegacy-data")
        assert arc.backfill_existing() == 1

        same_pdf = root / "laporan.pdf"
        same_pdf.write_bytes(b"%PDF-1.4\nlegacy-data")
        ftype, cname = validate_file(same_pdf, "LAPORAN.pdf")
        assert ftype == "pdf"
        meta1, saved1 = arc.save_if_new(same_pdf, cname, ftype)
        assert not saved1, "Harus terdeteksi duplikat dari backfill .pdf.pdf"

        diff_pdf = root / "laporan2.pdf"
        diff_pdf.write_bytes(b"%PDF-1.4\nlonger-legacy-data")
        meta2, saved2 = arc.save_if_new(diff_pdf, "laporan.pdf", "pdf")
        assert saved2 and meta2["id"] != meta1["id"]

        xlsx = root / "data.xlsx"
        with zipfile.ZipFile(xlsx, "w") as zf:
            zf.writestr("xl/workbook.xml", "<workbook/>")
        ft_x, cn_x = validate_file(xlsx, "../../Rekap Harian.xlsx")
        assert ft_x == "excel" and cn_x == "Rekap Harian.xlsx"
        _, sx1 = arc.save_if_new(xlsx, cn_x, ft_x)
        _, sx2 = arc.save_if_new(xlsx, "rekap harian.xlsx", ft_x)
        assert sx1 and not sx2

        docx = root / "note.docx"
        with zipfile.ZipFile(docx, "w") as zf:
            zf.writestr("word/document.xml", "<document/>")
        ft_w, cn_w = validate_file(docx, "Catatan.docx")
        assert ft_w == "word"
        _, sw1 = arc.save_if_new(docx, cn_w, ft_w)
        assert sw1

        try:
            validate_file(docx, "palsu.xlsx")
            raise AssertionError("Harus gagal validasi")
        except UnsupportedFileError:
            pass

        stored_file = arc.get_file(meta2["id"])[0]
        stored_file.unlink()
        _, restored = arc.save_if_new(diff_pdf, "laporan.pdf", "pdf")
        assert restored and arc.get_file(meta2["id"])[0].exists()

        xls = root / "lama.xls"
        xls.write_bytes(OLE_MAGIC + b"\x00" * 16)
        assert validate_file(xls, "lama.xls")[0] == "excel"

        res = arc.list_files()
        assert res["counts"] == {"total": 4, "pdf": 2, "excel": 1, "word": 1}, res["counts"]
        print("OK archive self-check passed:", res["counts"])
