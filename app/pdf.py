"""Render halaman PDF satu per satu lewat poppler (pdftoppm), lalu siapkan JPEG untuk model vision."""
import asyncio
import io
import re
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

from .config import Settings


class PdfError(Exception):
    pass


async def _run(*cmd: str, timeout: int = 180) -> str:
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
    except FileNotFoundError:
        raise PdfError(f"Perintah '{cmd[0]}' tidak ditemukan. Jalankan: pkg install poppler")
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise PdfError(f"'{cmd[0]}' melebihi {timeout} detik")
    if proc.returncode != 0:
        raise PdfError(err.decode(errors="replace").strip()[:300] or f"'{cmd[0]}' gagal")
    return out.decode(errors="replace")


async def page_count(pdf: Path) -> int:
    info = await _run("pdfinfo", str(pdf), timeout=30)
    m = re.search(r"^Pages:\s+(\d+)", info, re.M)
    if not m:
        raise PdfError("Jumlah halaman tidak terbaca; berkas mungkin bukan PDF valid.")
    return int(m.group(1))


def _prepare(png: Path, s: Settings, max_kb: int | None = None) -> bytes:
    """Kontras otomatis, penajaman ringan, batas sisi terpanjang, lalu JPEG dengan batas ukuran."""
    limit_kb = max_kb if max_kb is not None else s.max_image_kb
    with Image.open(png) as im:
        img = ImageOps.autocontrast(im.convert("L" if s.grayscale else "RGB"), cutoff=0.5)
    if max(img.size) > s.max_side_px:
        img.thumbnail((s.max_side_px, s.max_side_px), Image.LANCZOS)
    img = img.filter(ImageFilter.UnsharpMask(radius=1.0, percent=50, threshold=3))

    quality, scale = 88, 1.0
    while True:
        cur = img if scale == 1.0 else img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
        buf = io.BytesIO()
        cur.save(buf, "JPEG", quality=quality, optimize=True)
        if buf.tell() <= limit_kb * 1024 or (quality <= 70 and scale <= 0.6):
            return buf.getvalue()
        if quality > 70:
            quality -= 6
        else:
            scale *= 0.85


async def render_page(pdf: Path, page: int, out_dir: Path, s: Settings, max_kb: int | None = None) -> bytes:
    """Render satu halaman ke PNG di disk, ubah ke JPEG di memori, hapus PNG segera."""
    base = out_dir / f"p{page}"
    png = base.with_suffix(".png")
    cmd = ["pdftoppm", "-f", str(page), "-l", str(page), "-r", str(s.dpi), "-png", "-singlefile"]
    if s.grayscale:
        cmd.append("-gray")
    try:
        await _run(*cmd, str(pdf), str(base))
        return await asyncio.to_thread(_prepare, png, s, max_kb)
    finally:
        png.unlink(missing_ok=True)
