"""Klien 9Router (OpenAI-compatible) dengan percobaan ulang bertahap."""
import asyncio
import base64
import json
import logging
import random
import time
from pathlib import Path

import httpx

from .config import Settings
from .prompts import page_prompt, whole_pdf_prompt

RETRY_STATUS = {429, 500, 502, 503, 504}
log = logging.getLogger("uvicorn.error")  # tampil di tmux bersama log uvicorn

GENERAL_SYSTEM = (
    "Kamu adalah mesin OCR dokumen presisi tinggi. "
    "Salin seluruh teks, angka, dan tabel persis seperti tertulis pada dokumen "
    "(termasuk tulisan tangan) tanpa mengarang atau menebak nilai yang tidak terbaca."
)


class VisionError(Exception):
    pass


def _api_message(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error")
        if isinstance(err, dict):
            err = err.get("message")
        if err:
            return str(err)[:300]
    except Exception:
        pass
    return resp.text.strip()[:300] or "(tanpa isi)"


class Vision:
    def __init__(self, s: Settings) -> None:
        self.s = s
        self.client: httpx.AsyncClient | None = None

    async def start(self) -> None:
        self.client = httpx.AsyncClient(
            base_url=self.s.router_base_url,
            headers={"Authorization": f"Bearer {self.s.router_api_key}"},
            timeout=httpx.Timeout(connect=10, read=self.s.router_timeout_s, write=60, pool=15),
            limits=httpx.Limits(max_connections=4),
            proxy=self.s.router_proxy,
        )

    async def close(self) -> None:
        if self.client:
            await self.client.aclose()

    async def ping(self) -> bool:
        try:
            r = await self.client.get("/models", timeout=4)
            return r.status_code < 500
        except Exception:
            return False

    async def list_models(self) -> list[str]:
        try:
            r = await self.client.get("/models", timeout=15)
        except httpx.HTTPError as e:
            raise VisionError(f"9Router tidak terjangkau ({type(e).__name__}). Periksa Tailscale dan ROUTER_BASE_URL.")
        if r.status_code != 200:
            raise VisionError(f"9Router membalas HTTP {r.status_code} saat mengambil model: {_api_message(r)}")
        return sorted(m["id"] for m in r.json().get("data", []) if "id" in m)

    async def ocr_page(self, jpeg: bytes, model: str, page: int, total: int, note=None) -> tuple[str, str]:
        """Kembalikan (teks, finish_reason). Gagal permanen -> VisionError."""
        b64 = base64.b64encode(jpeg).decode()
        payload = {
            "model": model,
            "temperature": 0,
            "stream": False,
            "max_tokens": self.s.router_max_tokens,
            "messages": [
                {"role": "system", "content": GENERAL_SYSTEM},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": page_prompt(page, total)},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    ],
                },
            ],
        }
        del b64
        return await self._complete(payload, note)

    async def ocr_image_batch(
        self,
        jpegs: list[bytes],
        model: str,
        system_prompt: str,
        user_text: str,
        note=None,
    ) -> tuple[str, str]:
        """Kirim seluruh gambar halaman PDF serentak dalam satu permintaan untuk konteks lintas halaman."""
        user_content: list[dict] = [{"type": "text", "text": user_text}]
        for idx, jpeg in enumerate(jpegs, start=1):
            b64 = base64.b64encode(jpeg).decode()
            user_content.append({"type": "text", "text": f"[Halaman {idx} dari {len(jpegs)}]"})
            user_content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
        payload = {
            "model": model,
            "temperature": 0,
            "stream": False,
            "max_tokens": self.s.router_max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
        }
        try:
            return await self._complete(payload, note)
        finally:
            user_content.clear()

    async def native_pdf(
        self,
        pdf_path: Path,
        model: str,
        total: int,
        note=None,
        system_prompt: str | None = None,
        user_text: str | None = None,
    ) -> tuple[str, str]:
        """Mode native_pdf: kirim seluruh PDF dari disk dalam satu permintaan. Kembalikan (teks, finish_reason)."""
        size = pdf_path.stat().st_size
        if size > self.s.native_max_bytes:
            raise VisionError(
                f"PDF {size / 1048576:.1f} MB melebihi NATIVE_MAX_MB={self.s.native_max_bytes // 1048576} untuk mode native_pdf. "
                "Gunakan mode image_pages atau naikkan NATIVE_MAX_MB."
            )
        b64 = await asyncio.to_thread(lambda: base64.b64encode(pdf_path.read_bytes()).decode())
        sys_msg = system_prompt if system_prompt is not None else GENERAL_SYSTEM
        usr_msg = user_text if user_text is not None else (
            f"PDF ini memiliki {total} halaman.\n\n{whole_pdf_prompt()}"
        )
        payload = {
            "model": model,
            "temperature": 0,
            "stream": False,
            "max_tokens": self.s.router_max_tokens,
            "messages": [
                {"role": "system", "content": sys_msg},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": usr_msg},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:application/pdf;base64,{b64}"},
                        },
                    ],
                },
            ],
        }
        del b64
        return await self._complete(payload, note)

    def _read_ok(self, r: httpx.Response, seconds: float) -> tuple[str, str]:
        """Baca balasan HTTP 200 (mendukung JSON biasa maupun SSE chat.completion.chunk)."""
        raw_text = r.text.strip()
        is_sse = "text/event-stream" in r.headers.get("content-type", "").lower() or raw_text.startswith("data:")
        if is_sse:
            parts: list[str] = []
            reasoning_parts: list[str] = []
            finish = ""
            model_name = ""
            for line in raw_text.splitlines():
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                chunk_str = line[5:].strip()
                if not chunk_str or chunk_str == "[DONE]":
                    continue
                try:
                    chunk = json.loads(chunk_str)
                except ValueError:
                    continue
                if chunk.get("error"):
                    err = chunk["error"]
                    msg = err.get("message") if isinstance(err, dict) else str(err)
                    raise VisionError(f"9Router mengirim error di SSE: {str(msg)[:300]}")
                if not model_name and chunk.get("model"):
                    model_name = str(chunk["model"])
                choices = chunk.get("choices") or []
                if choices:
                    ch0 = choices[0]
                    delta = ch0.get("delta") or {}
                    d_content = delta.get("content")
                    if isinstance(d_content, list):
                        parts.append("".join(p.get("text", "") for p in d_content if isinstance(p, dict)))
                    elif isinstance(d_content, str):
                        parts.append(d_content)
                    d_reason = delta.get("reasoning_content") or delta.get("reasoning")
                    if isinstance(d_reason, str):
                        reasoning_parts.append(d_reason)
                    if ch0.get("finish_reason"):
                        finish = str(ch0["finish_reason"])
            content = "".join(parts)
            reasoning = "".join(reasoning_parts)
            log.info(
                "9Router SSE OK %.0f dtk | model=%s | finish=%s | isi=%d huruf | thinking=%d huruf",
                seconds, model_name or "-", finish or "-", len(content), len(reasoning),
            )
            if content.strip():
                return content, finish
            raise VisionError(
                f"9Router mengirim SSE kosong (finish_reason={finish or '-'}, thinking={len(reasoning)} huruf)."
            )

        try:
            body = r.json()
            choice = body["choices"][0]
            msg = choice.get("message") or {}
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise VisionError(f"9Router membalas HTTP 200 tetapi bukan chat.completion yang valid: {r.text[:200]!r}")

        content = msg.get("content")
        if isinstance(content, list):
            content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        reasoning = msg.get("reasoning_content") or msg.get("reasoning") or ""
        finish = choice.get("finish_reason") or ""
        usage = body.get("usage") or {}
        log.info(
            "9Router OK %.0f dtk | finish=%s | isi=%d huruf | thinking=%d huruf | token masuk=%s keluar=%s",
            seconds, finish or "-", len(content or ""), len(reasoning), usage.get("prompt_tokens"), usage.get("completion_tokens"),
        )
        if content and content.strip():
            return content, finish
        cause = {
            "length": "token habis sebelum jawaban muncul (thinking ikut memakan jatah). Naikkan ROUTER_MAX_TOKENS.",
            "content_filter": "jawaban diblokir filter keamanan model.",
        }.get(finish, "model tidak menulis jawaban (hanya thinking atau kosong).")
        peek = f" Cuplikan thinking: {reasoning[:160]!r}." if reasoning else ""
        raise VisionError(
            f"9Router membalas HTTP 200 tetapi isi jawaban kosong (finish_reason={finish or '-'}, "
            f"token keluar={usage.get('completion_tokens')}, thinking={len(reasoning)} huruf): {cause}{peek}"
        )

    async def _complete(self, payload: dict, note=None) -> tuple[str, str]:
        """Kirim payload chat/completions ke 9Router. Hanya kegagalan transport, 429, dan 5xx yang diulang."""
        attempts = self.s.router_max_retries + 1
        last = "tidak diketahui"
        for attempt in range(attempts):
            retry_after = None
            started = time.monotonic()
            try:
                r = await self.client.post("/chat/completions", json=payload)
                if r.status_code == 200:
                    return self._read_ok(r, time.monotonic() - started)
                if r.status_code in RETRY_STATUS:
                    last = f"HTTP {r.status_code}: {_api_message(r)}"
                    ra = r.headers.get("retry-after", "").strip()
                    retry_after = min(float(ra), 60) if ra.replace(".", "", 1).isdigit() else None
                else:
                    hint = {
                        401: " (ROUTER_API_KEY salah)",
                        403: " (akses ditolak)",
                        404: " (model atau endpoint tidak ada; cek nama model)",
                    }.get(r.status_code, "")
                    raise VisionError(f"9Router menolak permintaan HTTP {r.status_code}{hint}: {_api_message(r)}")
            except (httpx.ConnectError, httpx.ConnectTimeout):
                last = "9Router tidak terjangkau; periksa Tailscale aktif dan IP/port router"
            except httpx.TimeoutException:
                last = f"9Router tidak membalas dalam {self.s.router_timeout_s} detik"
            except httpx.HTTPError as e:
                last = f"gangguan jaringan ({type(e).__name__})"
            if attempt < attempts - 1:
                msg = f"percobaan {attempt + 1}/{attempts} gagal ({time.monotonic() - started:.0f} dtk): {last}; mengulang"
                log.warning("9Router %s", msg)
                if note:
                    note(msg)
                delay = retry_after or min(2 * 2**attempt, 30) + random.uniform(0, 1)
                await asyncio.sleep(delay)
        raise VisionError(f"Gagal setelah {attempts} percobaan: {last}")
