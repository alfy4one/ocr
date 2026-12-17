import asyncio
import json
from pathlib import Path
from unittest.mock import patch

import httpx

from app.config import Settings
from app.jobs import JobManager
from app.presets import (
    SAMBUNG_STRIP_COLUMNS,
    normalize_mesin,
    normalize_no_coil_pisau,
    normalize_shift,
    normalize_tanggal,
    normalize_tebal_pisau,
    parse_sambung_strip,
)
from app.vision import Vision


def test_normalizers_follow_dept_tubing_rules():
    assert normalize_mesin("MILL 509") == "K9"
    assert normalize_mesin("Mill 501") == "K1"
    assert normalize_shift("I") == "1"
    assert normalize_shift("II") == "2"
    assert normalize_shift("III") == "3"
    assert normalize_tanggal("21-10-2026") == "21/10/26"
    assert normalize_tanggal("5/3/2026") == "05/03/26"
    # Rule 1a: tanpa spasi, KECUALI huruf E diberi 1 spasi
    assert normalize_no_coil_pisau("5240025 I 04") == "5240025I04"
    assert normalize_no_coil_pisau("5240025-I04") == "5240025I04"
    assert normalize_no_coil_pisau("201283E16") == "201283E 16"
    assert normalize_no_coil_pisau("201283 E 16") == "201283E 16"
    assert normalize_no_coil_pisau("201283-E-16") == "201283E 16"
    # Rule 1c: koma desimal
    assert normalize_tebal_pisau("3.96") == "3,96"
    assert normalize_tebal_pisau("3.96 mm") == "3,96"


def test_parse_sambung_strip_enforces_11_columns_and_defaults():
    sample_json = json.dumps({
        "rows": [
            {
                "mesin": "MILL 509",
                "shift": "I",
                "tanggal": "21-10-2026",
                "asal_coil": "Krakatau Posco",
                "no_coil_pisau": "5240025 I 04",
                "tebal_pisau": "3.96",
                "ampere": "245",
                "speed": "490",
                "jenis_bahan": "API 5L L245M PSL 2",
                "posisi_strip": "--",
                "nama_operator": "Wiwit",
            },
            {
                "mesin": "509",
                "shift": "I",
                "tanggal": "21-10-2026",
                "asal_coil": "Krakatau, P.",
                "no_coil_pisau": "201283E16",
                "tebal_pisau": "3.93",
                "ampere": "",
                "speed": "-",
                "jenis_bahan": "API 5L L245M PSL 2",
                "posisi_strip": "",
                "nama_operator": "Budi",
            },
        ]
    })
    wrapped = f"```json\n{sample_json}\n```"
    rows, warnings, _ = parse_sambung_strip(wrapped)
    assert warnings == []
    assert rows[0] == SAMBUNG_STRIP_COLUMNS
    assert rows[1] == [
        "K9", "1", "21/10/26", "Krakatau Posco", "5240025I04",
        "3,96", "245", "490", "API 5L L245M PSL 2", "TEMPEL", ""
    ]
    assert rows[2] == [
        "K9", "1", "21/10/26", "Krakatau, P.", "201283E 16",
        "3,93", "", "", "API 5L L245M PSL 2", "TEMPEL", ""
    ]


def test_batch_multipage_preset_job(tmp_path: Path):
    captured_payloads = []

    def handler(req: httpx.Request):
        body = json.loads(req.content.decode())
        captured_payloads.append(body)
        resp_json = {
            "rows": [
                {
                    "mesin": "Mill 509",
                    "shift": "I",
                    "tanggal": "21-10-2026",
                    "asal_coil": "Krakatau Posco",
                    "no_coil_pisau": "5240025I04",
                    "tebal_pisau": "3.96",
                    "ampere": "245",
                    "speed": "490",
                    "jenis_bahan": "API 5L L245M PSL 2",
                    "posisi_strip": "TEMPEL",
                    "nama_operator": "",
                }
            ]
        }
        return httpx.Response(200, json={
            "choices": [{"message": {"content": json.dumps(resp_json)}, "finish_reason": "stop"}]
        })

    s = Settings()
    s.work_dir = tmp_path / "work"
    s.router_base_url = "http://router.test/v1"
    s.router_api_key = "test-key"
    s.prepare_dirs()

    v = Vision(s)
    v.client = httpx.AsyncClient(base_url=s.router_base_url, transport=httpx.MockTransport(handler))
    jm = JobManager(s, v)

    async def run_test():
        job = jm.create("509.pdf", "mock/model", "image_pages", preset="sambung_strip_k1_k9")
        job.pdf_path.write_bytes(b"%PDF-1.4 fake")
        with patch("app.pdf.page_count", return_value=5), patch("app.pdf.render_page", return_value=b"fakejpeg"):
            await jm._run(job)
        return job

    job = asyncio.run(run_test())
    assert job.status == "done"
    assert len(captured_payloads) == 1  # Seluruh 5 halaman dikirim serentak dalam 1 request!
    imgs = [p for p in captured_payloads[0]["messages"][1]["content"] if p.get("type") == "image_url"]
    assert len(imgs) == 5
    assert job.result["has_header_row"] is True
    assert len(job.result["table_rows"]) == 2
    assert job.result["table_rows"][1][4] == "5240025I04"
