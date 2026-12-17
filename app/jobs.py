"""Antrean pekerjaan OCR: mendukung mode bebas per halaman maupun preset lintas halaman serentak."""
import asyncio
import gc
import logging
import re
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import pdf
from .config import Settings
from .parse import build_dual_result, build_result
from .presets import PresetSpec, get_preset
from .prompts import preset_batch_prompt
from .vision import Vision, VisionError

MAX_STORED_JOBS = 30
MAX_CONSECUTIVE_FAILURES = 3
log = logging.getLogger("uvicorn.error")

_PAGE_SEP = re.compile(
    r"^[ \t]*={3,}[ \t]*HALAMAN[ \t]+(\d+)(?:[ \t]*/[ \t]*\d+)?[ \t]*={3,}[ \t]*$",
    re.M | re.IGNORECASE,
)
_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_THINK_UNCLOSED = re.compile(r"<think>.*$", re.DOTALL | re.IGNORECASE)


def _clean_raw(text: str) -> str:
    """Hapus blok <think>...</think> (termasuk yang tidak tertutup) dan rapikan akhir baris."""
    if not text:
        return ""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _THINK_BLOCK.sub("", cleaned)
    cleaned = _THINK_UNCLOSED.sub("", cleaned)
    return cleaned.strip()


def split_pages(text: str) -> dict[int, str]:
    """Pecah keluaran native_pdf berdasarkan baris === HALAMAN n === (3 hingga 5+ tanda =)."""
    parts = _PAGE_SEP.split(text)  # [sebelum, n1, isi1, n2, isi2, ...]
    found: dict[int, str] = {}
    for i in range(1, len(parts) - 1, 2):
        n, body = int(parts[i]), parts[i + 1].strip()
        found[n] = f"{found[n]}\n{body}" if n in found else body
    if found and parts[0].strip():  # teks liar sebelum pemisah pertama jangan hilang
        first = min(found)
        found[first] = f"{parts[0].strip()}\n{found[first]}"
    return found


@dataclass
class Job:
    id: str
    filename: str
    model: str
    dir: Path
    mode: str = "image_pages"
    preset: str = "general"
    status: str = "queued"  # queued | running | done | error | cancelled
    page: int = 0
    total: int = 0
    error: str = ""
    detail: str = ""  # catatan sementara (mis. alasan percobaan ulang) untuk ditampilkan di klien
    warnings: list = field(default_factory=list)
    result: dict | None = None
    created: float = field(default_factory=time.time)
    finished: float = 0.0
    task: asyncio.Task | None = None

    def note(self, msg: str) -> None:
        self.detail = msg

    @property
    def pdf_path(self) -> Path:
        return self.dir / "source.pdf"

    def public(self) -> dict:
        d = {
            "job_id": self.id,
            "status": self.status,
            "filename": self.filename,
            "model": self.model,
            "process_mode": self.mode,
            "preset": self.preset,
            "page": self.page,
            "total": self.total,
            "elapsed_s": round((self.finished or time.time()) - self.created, 1),
            "warnings": self.warnings,
            "detail": self.detail if self.status in {"queued", "running"} else "",
        }
        if self.status == "error":
            d["error"] = self.error
        if self.status == "done":
            d["result"] = self.result
        return d


class JobManager:
    def __init__(self, s: Settings, vision: Vision) -> None:
        self.s = s
        self.vision = vision
        self.jobs: dict[str, Job] = {}
        self.sem = asyncio.Semaphore(s.max_concurrent_jobs)

    def active(self) -> int:
        return sum(1 for j in self.jobs.values() if j.status in {"queued", "running"})

    def wipe_leftovers(self) -> None:
        if not self.s.jobs_dir.exists():
            return
        for d in self.s.jobs_dir.iterdir():
            shutil.rmtree(d, ignore_errors=True)

    def create(self, filename: str, model: str, mode: str, preset: str = "general") -> Job:
        self._prune()
        job = Job(id=uuid.uuid4().hex[:12], filename=filename, model=model, dir=Path(), mode=mode, preset=preset)
        job.dir = self.s.jobs_dir / job.id
        job.dir.mkdir(parents=True)
        self.jobs[job.id] = job
        return job

    def start(self, job: Job) -> None:
        job.task = asyncio.create_task(self._run(job))

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    def delete(self, job_id: str) -> bool:
        job = self.jobs.pop(job_id, None)
        if not job:
            return False
        if job.task and not job.task.done():
            job.task.cancel()
        shutil.rmtree(job.dir, ignore_errors=True)
        return True

    def _prune(self) -> None:
        now = time.time()
        finished = sorted((j for j in self.jobs.values() if j.finished), key=lambda j: j.finished)
        for j in finished:
            if now - j.finished > self.s.job_ttl_s or len(self.jobs) >= MAX_STORED_JOBS:
                self.jobs.pop(j.id, None)

    async def _run(self, job: Job) -> None:
        try:
            async with self.sem:
                job.status = "running"
                await self._process(job)
        except asyncio.CancelledError:
            job.status = "cancelled"
            raise
        except (pdf.PdfError, VisionError, ValueError) as e:
            job.status, job.error = "error", str(e)
        except Exception as e:  # kegagalan tak terduga tetap dilaporkan ke klien
            job.status, job.error = "error", f"Kesalahan internal: {type(e).__name__}: {e}"
        finally:
            job.finished = time.time()
            log.info(
                "job %s selesai: status=%s mode=%s preset=%s halaman=%s/%s %.0f dtk%s",
                job.id,
                job.status,
                job.mode,
                job.preset,
                job.page,
                job.total,
                job.finished - job.created,
                f" | {job.error}" if job.error else "",
            )
            shutil.rmtree(job.dir, ignore_errors=True)  # PDF sumber dan sisa gambar
            gc.collect()

    async def _process(self, job: Job) -> None:
        total = await pdf.page_count(job.pdf_path)
        if total > self.s.max_pages:
            raise pdf.PdfError(f"PDF {total} halaman melebihi batas MAX_PAGES={self.s.max_pages}.")
        job.total = total

        spec = get_preset(job.preset)
        if not spec or not spec.ready:
            raise ValueError(f"Preset '{job.preset}' belum tersedia.")
        job.preset = spec.id

        if spec.id != "general":
            await self._run_preset(job, total, spec)
            return

        if job.mode == "native_pdf":
            result = await self._native_pdf(job, total)
        else:
            result = await self._image_pages(job, total)

        result["preset"] = "general"
        job.result = result
        job.status = "done"

    async def _run_preset(self, job: Job, total: int, spec: PresetSpec) -> None:
        """Jalankan preset terstruktur: seluruh halaman dikirim serentak agar konteks lintas formulir utuh."""
        user_txt = preset_batch_prompt(spec.id, total)
        if job.mode == "native_pdf":
            job.page = total
            job.note("Mengirim PDF utuh untuk ekstraksi terstruktur…")
            raw, finish = await self.vision.native_pdf(
                job.pdf_path,
                job.model,
                total,
                note=job.note,
                system_prompt=spec.system_prompt,
                user_text=user_txt,
            )
        else:
            if total > self.s.max_batch_pages:
                raise pdf.PdfError(
                    f"PDF {total} halaman melebihi batas MAX_BATCH_PAGES={self.s.max_batch_pages} "
                    "untuk pengiriman serentak."
                )
            jpegs: list[bytes] = []
            try:
                for n in range(1, total + 1):
                    job.page = n
                    job.note(f"Menyiapkan gambar halaman {n} dari {total}…")
                    jpegs.append(await pdf.render_page(job.pdf_path, n, job.dir, self.s, max_kb=self.s.batch_image_kb))
                job.note(f"Mengirim {total} halaman serentak ke model AI…")
                raw, finish = await self.vision.ocr_image_batch(
                    jpegs,
                    job.model,
                    system_prompt=spec.system_prompt,
                    user_text=user_txt,
                    note=job.note,
                )
            finally:
                jpegs.clear()
                gc.collect()

        if finish == "length":
            job.warnings.append("Keluaran model terpotong batas token (ROUTER_MAX_TOKENS).")

        cleaned = _clean_raw(raw)
        if not spec.dual_table:
            raise ValueError(f"Handler preset '{spec.id}' belum dikonfigurasi.")

        result, parse_warnings = build_dual_result(cleaned, total)
        job.warnings.extend(parse_warnings)
        result["preset"] = spec.id
        result.setdefault("pages", [])
        job.result = result
        job.status = "done"

    async def _image_pages(self, job: Job, total: int) -> dict:
        """image_pages: render satu halaman, kirim gambar, hapus gambar, lanjut ke halaman berikut."""
        pages: list[dict] = []
        page_texts: list[str] = []
        failed_pages: list[int] = []
        failures_in_row = 0

        for n in range(1, total + 1):
            job.page = n
            try:
                jpeg = await pdf.render_page(job.pdf_path, n, job.dir, self.s)
                raw, finish = await self.vision.ocr_page(jpeg, job.model, n, total, note=job.note)
                del jpeg
                text = _clean_raw(raw)
                pages.append({"page": n, "status": "ok", "text": text})
                page_texts.append(text)
                failures_in_row = 0
                if finish == "length":
                    job.warnings.append(f"Halaman {n}: keluaran terpotong batas token (ROUTER_MAX_TOKENS).")
            except (pdf.PdfError, VisionError) as e:
                failures_in_row += 1
                pages.append({"page": n, "status": "error", "text": "", "error": str(e)})
                page_texts.append("")
                failed_pages.append(n)
                job.warnings.append(f"Halaman {n} gagal: {e}")
                if failures_in_row >= MAX_CONSECUTIVE_FAILURES:
                    raise VisionError(f"Dihentikan: {failures_in_row} halaman berturut-turut gagal. Terakhir: {e}")
            gc.collect()

        result = build_result(page_texts, failed_pages)
        result["page_count"] = total
        result["pages"] = pages
        return result

    async def _native_pdf(self, job: Job, total: int) -> dict:
        """native_pdf: satu permintaan untuk seluruh PDF, lalu dipecah per halaman dari baris pemisah."""
        raw, finish = await self.vision.native_pdf(job.pdf_path, job.model, total, note=job.note)
        if finish == "length":
            job.warnings.append("Keluaran terpotong batas token: naikkan ROUTER_MAX_TOKENS atau pakai image_pages.")
        text = _clean_raw(raw)
        found = split_pages(text)
        if not found:
            job.warnings.append(
                "Pemisah halaman tidak ditemukan di keluaran model; seluruh teks ditampilkan sebagai satu blok."
            )
            result = build_result([text], [])
            result["page_count"] = total
            result["pages"] = [{"page": 1, "status": "ok", "text": text}]
            return result

        pages: list[dict] = []
        page_texts: list[str] = []
        failed_pages: list[int] = []
        for n in range(1, total + 1):
            body = found.pop(n, None)
            if body is None:
                pages.append({"page": n, "status": "error", "text": "", "error": "halaman tidak ada di keluaran model"})
                page_texts.append("")
                failed_pages.append(n)
                job.warnings.append(f"Halaman {n} tidak ada di keluaran model.")
                continue
            pages.append({"page": n, "status": "ok", "text": body})
            page_texts.append(body)
        if found:
            job.warnings.append(f"Nomor halaman di luar rentang diabaikan: {sorted(found)}.")

        result = build_result(page_texts, failed_pages)
        result["page_count"] = total
        result["pages"] = pages
        return result
