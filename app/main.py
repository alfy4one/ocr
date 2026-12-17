"""API OCR PDF & arsip permanen dokumen (PDF, Excel, Word). Semua endpoint kecuali /health memakai Bearer token."""
import asyncio
import logging
import secrets
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from .archive import FileArchive, UnsupportedFileError, media_type_for, validate_file
from .config import PROCESS_MODES, settings
from .jobs import JobManager
from .presets import get_preset, list_presets
from .vision import Vision, VisionError

log = logging.getLogger("uvicorn.error")
VERSION = "1.2.0"
vision = Vision(settings)
jobs = JobManager(settings, vision)
archive = FileArchive(settings.work_dir, settings.db_path)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate()
    if not settings.api_token:
        log.warning("API_TOKEN kosong: autentikasi MATI, siapa pun yang tahu URL Funnel bisa memakai worker.")
    settings.prepare_dirs()
    archive.init()
    jobs.wipe_leftovers()
    await vision.start()
    yield
    await vision.close()


app = FastAPI(title="OCR PDF Worker", version=VERSION, lifespan=lifespan)
# Token ada di header Authorization (bukan cookie), jadi origin "*" aman dan mencakup
# Google Apps Script (*.googleusercontent.com) serta file HTML lokal (origin "null").
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["Content-Disposition"],
    max_age=600,
)


def auth(authorization: str = Header(default="")) -> None:
    if not settings.api_token:
        return  # autentikasi dimatikan (API_TOKEN kosong)
    scheme, _, token = authorization.partition(" ")
    ok = scheme.lower() == "bearer" and secrets.compare_digest(token.encode(), settings.api_token.encode())
    if not ok:
        raise HTTPException(401, "Token tidak valid.", headers={"WWW-Authenticate": "Bearer"})


@app.get("/health")
async def health():
    return {
        "ok": True,
        "version": VERSION,
        "router_ok": await vision.ping(),
        "default_model": settings.router_model,
        "default_preset": settings.default_preset,
        "active_jobs": jobs.active(),
        "stored_files": archive.count(),
    }


@app.get("/v1/models", dependencies=[Depends(auth)])
async def models():
    try:
        return {"default": settings.router_model, "models": await vision.list_models()}
    except VisionError as e:
        raise HTTPException(502, str(e))


@app.get("/v1/presets", dependencies=[Depends(auth)])
async def presets():
    return {"default": settings.default_preset, "presets": list_presets()}


@app.get("/v1/files", dependencies=[Depends(auth)])
async def list_files(file_type: str = "", q: str = "", limit: int = 200):
    return await asyncio.to_thread(archive.list_files, file_type.strip().lower(), q, limit)


@app.get("/v1/files/{file_id}/download", dependencies=[Depends(auth)])
async def download_file(file_id: int):
    found = await asyncio.to_thread(archive.get_file, file_id)
    if not found:
        raise HTTPException(404, "Berkas tidak ditemukan di arsip.")
    abs_path, meta = found
    return FileResponse(
        path=abs_path,
        media_type=media_type_for(meta["filename"]),
        filename=meta["filename"],
    )


async def _stream_to_tmp(request: Request, dest: Path, limit: int) -> int:
    """Simpan body mentah ke disk per potongan; tidak menampung seluruh berkas di RAM."""
    size = 0
    with dest.open("wb") as f:
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise HTTPException(413, f"Berkas melebihi batas {limit // 1024 // 1024} MB.")
            f.write(chunk)
    if size == 0:
        raise HTTPException(400, "Body kosong. Kirim isi berkas sebagai body mentah.")
    return size


def _check_content_length(request: Request) -> None:
    cl = request.headers.get("content-length", "")
    if cl.isdigit() and int(cl) > settings.max_upload_bytes:
        raise HTTPException(413, f"Berkas melebihi batas {settings.max_upload_bytes // 1024 // 1024} MB.")


@app.post("/v1/files", dependencies=[Depends(auth)])
async def upload_file(request: Request, filename: str = "dokumen"):
    """Simpan PDF, Excel, atau Word secara permanen tanpa menjalankan OCR."""
    _check_content_length(request)
    tmp_path = settings.tmp_dir / f"up_{uuid.uuid4().hex[:12]}.tmp"
    try:
        await _stream_to_tmp(request, tmp_path, settings.max_upload_bytes)
        try:
            file_type, clean = await asyncio.to_thread(validate_file, tmp_path, filename)
        except UnsupportedFileError as e:
            raise HTTPException(415, str(e))
        meta, saved = await asyncio.to_thread(archive.save_if_new, tmp_path, clean, file_type)
        dup = not saved
        return {
            "status": "duplicate" if dup else "saved",
            "saved": saved,
            "duplicate": dup,
            "processed": False,
            "file_type": file_type,
            "message": "Sudah ada file dengan nama dan ukuran sama (tidak disimpan ulang)." if dup else "File tersimpan permanen.",
            "file": meta,
        }
    finally:
        tmp_path.unlink(missing_ok=True)


@app.post("/v1/ocr", status_code=202, dependencies=[Depends(auth)])
async def submit(
    request: Request,
    filename: str = "dokumen.pdf",
    model: str = "",
    process_mode: str = "",
    preset: str = "",
):
    _check_content_length(request)
    tmp_path = settings.tmp_dir / f"ocr_{uuid.uuid4().hex[:12]}.tmp"
    job = None
    try:
        await _stream_to_tmp(request, tmp_path, settings.max_upload_bytes)
        try:
            file_type, clean = await asyncio.to_thread(validate_file, tmp_path, filename)
        except UnsupportedFileError as e:
            raise HTTPException(415, str(e))

        # Excel dan Word langsung disimpan permanen tanpa diproses OCR.
        if file_type in {"excel", "word"}:
            meta, saved = await asyncio.to_thread(archive.save_if_new, tmp_path, clean, file_type)
            dup = not saved
            return JSONResponse(
                status_code=200,
                content={
                    "status": "duplicate" if dup else "saved",
                    "saved": saved,
                    "duplicate": dup,
                    "processed": False,
                    "file_type": file_type,
                    "message": "Sudah ada file dengan nama dan ukuran sama (tidak disimpan ulang)." if dup else "File tersimpan permanen tanpa OCR.",
                    "file": meta,
                },
            )

        mode = process_mode.strip() or settings.default_process_mode
        if mode not in PROCESS_MODES:
            raise HTTPException(400, f"process_mode harus salah satu dari: {', '.join(PROCESS_MODES)}.")
        preset_id = preset.strip() or settings.default_preset
        spec = get_preset(preset_id)
        if not spec:
            raise HTTPException(400, f"Preset '{preset_id}' tidak dikenal.")
        if not spec.ready:
            raise HTTPException(400, f"Preset '{spec.label}' belum dikonfigurasi (segera hadir).")

        job = jobs.create(clean[:120], model.strip() or settings.router_model, mode, preset=preset_id)
        meta, saved = await asyncio.to_thread(archive.save_if_new, tmp_path, clean, "pdf", job.id)
        await asyncio.to_thread(shutil.move, str(tmp_path), str(job.pdf_path))
        jobs.start(job)
        dup = not saved
        return {
            "job_id": job.id,
            "status": job.status,
            "model": job.model,
            "process_mode": job.mode,
            "preset": job.preset,
            "saved": saved,
            "duplicate": dup,
            "file_type": "pdf",
            "archive_message": "Sudah ada (nama & ukuran sama), tidak diduplikasi." if dup else "Tersimpan permanen.",
            "file": meta,
        }
    except BaseException:
        if job is not None:
            jobs.delete(job.id)
        raise
    finally:
        tmp_path.unlink(missing_ok=True)


@app.get("/v1/ocr/{job_id}", dependencies=[Depends(auth)])
async def status(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job tidak ditemukan (sudah kedaluwarsa atau server dimulai ulang).")
    return job.public()


@app.delete("/v1/ocr/{job_id}", dependencies=[Depends(auth)])
async def cancel(job_id: str):
    if not jobs.delete(job_id):
        raise HTTPException(404, "Job tidak ditemukan.")
    return {"deleted": True}
