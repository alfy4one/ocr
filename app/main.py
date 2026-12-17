"""API OCR PDF. Unggah PDF -> job -> polling hasil. Semua endpoint kecuali /health memakai Bearer token."""
import asyncio
import logging
import re
import secrets
import shutil
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from .config import PROCESS_MODES, settings
from .jobs import JobManager
from .presets import get_preset, list_presets
from .vision import Vision, VisionError

log = logging.getLogger("uvicorn.error")
VERSION = "1.1.0"
vision = Vision(settings)
jobs = JobManager(settings, vision)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate()
    if not settings.api_token:
        log.warning("API_TOKEN kosong: autentikasi MATI, siapa pun yang tahu URL Funnel bisa memakai worker.")
    settings.prepare_dirs()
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


def _archive_name(job_id: str, filename: str) -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", Path(filename).name).strip(" .") or "dokumen"
    if clean.lower().endswith(".pdf"):
        clean += ".pdf"
    return f"{time.strftime('%Y%m%d_%H%M%S')}_{job_id}_{clean}"


async def _save_body(request: Request, dest, limit: int) -> None:
    """Simpan body permintaan ke disk per potongan; tidak pernah menampung seluruh PDF di RAM."""
    size, first = 0, True
    with dest.open("wb") as f:
        async for chunk in request.stream():
            if first and chunk:
                if not chunk.startswith(b"%PDF-"):
                    raise HTTPException(415, "Berkas bukan PDF (tidak diawali %PDF-).")
                first = False
            size += len(chunk)
            if size > limit:
                raise HTTPException(413, f"Berkas melebihi batas {limit // 1024 // 1024} MB.")
            f.write(chunk)
    if size == 0:
        raise HTTPException(400, "Body kosong. Kirim isi PDF sebagai body mentah.")


@app.post("/v1/ocr", status_code=202, dependencies=[Depends(auth)])
async def submit(
    request: Request,
    filename: str = "dokumen.pdf",
    model: str = "",
    process_mode: str = "",
    preset: str = "",
):
    mode = process_mode.strip() or settings.default_process_mode
    if mode not in PROCESS_MODES:
        raise HTTPException(400, f"process_mode harus salah satu dari: {', '.join(PROCESS_MODES)}.")
    preset_id = preset.strip() or settings.default_preset
    spec = get_preset(preset_id)
    if not spec:
        raise HTTPException(400, f"Preset '{preset_id}' tidak dikenal.")
    if not spec.ready:
        raise HTTPException(400, f"Preset '{spec.label}' belum dikonfigurasi (segera hadir).")

    cl = request.headers.get("content-length", "")
    if cl.isdigit() and int(cl) > settings.max_upload_bytes:
        raise HTTPException(413, f"Berkas melebihi batas {settings.max_upload_bytes // 1024 // 1024} MB.")
    job = jobs.create(filename[:120], model.strip() or settings.router_model, mode, preset=preset_id)
    try:
        await _save_body(request, job.pdf_path, settings.max_upload_bytes)
        await asyncio.to_thread(shutil.copy2, job.pdf_path, settings.pdfs_dir / _archive_name(job.id, job.filename))
    except BaseException:
        jobs.delete(job.id)
        raise
    jobs.start(job)
    return {
        "job_id": job.id,
        "status": job.status,
        "model": job.model,
        "process_mode": job.mode,
        "preset": job.preset,
    }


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
