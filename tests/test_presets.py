"""Uji registry preset (2 tabel), alias lama, dan alur batch/native JobManager."""
import asyncio
import json
from pathlib import Path
from unittest.mock import patch

import httpx

from app.config import Settings
from app.jobs import JobManager, split_pages
from app.presets import get_preset, list_presets
from app.prompts import JOINT_HEADERS, MILL_HEADERS
from app.vision import Vision


def test_preset_registry_and_legacy_alias():
    p_dual = get_preset("joint_strip_mesin_mill")
    assert p_dual is not None and p_dual.ready is True and p_dual.dual_table is True
    assert p_dual.columns == JOINT_HEADERS and len(p_dual.columns) == 11
    assert p_dual.mill_columns == MILL_HEADERS and len(p_dual.mill_columns) == 22
    assert p_dual.mill_columns[17] == "E PHASE(%)VOLTASE"

    assert get_preset("sambung_strip_k1_k9") is p_dual
    assert get_preset("slitter").ready is False
    assert get_preset("general").ready is True and get_preset("general").dual_table is False
    assert get_preset("tidak_ada") is None

    listed = list_presets()
    assert [p["id"] for p in listed] == ["joint_strip_mesin_mill", "slitter", "general"]
    assert all("spindo" not in p["label"].lower() and "dept. tubing" not in p["label"].lower() for p in listed)


def _sample_dual_json() -> dict:
    return {
        "jointstrip": [
            {
                "mesin": "Mill 509",
                "shift": "I",
                "tanggal": "21-10-2026",
                "asal_coil": "Krakatau Posco",
                "no_coil_pisau": "5240025 I 04",
                "tebal_pisau": "3.96",
                "ampere": "245",
                "speed": "490",
                "jenis_bahan": "",
                "posisi_strip": "--",
                "nama_operator": "Wiwit",
            }
        ],
        "mesin_mill": [
            {
                "tanggal": "21-10-2026",
                "shift": "I",
                "pa": "Wiwit",
                "mesin": "509",
                "od_mm": "60.3",
                "t_mm": "3.96",
                "panjang_mm": "6000",
                "customer": "STOCK",
                "impeder_case_mm": "IMP 34",
                "core_mm": "ME 3",
                "holder_remove": "",
                "id_work_coil_mm": "70/35",
                "radius_pahat_luas": "35",
                "tipe": "HITACHI",
                "spec_material": "API 5L L245M PSL 2",
                "jam_cek": "12:50",
                "p_current_pct": "32%",
                "e_phase_voltase": "45%",
                "speed_mill": "11.2",
                "hasil_uji_pipa": "",
                "impeder_waterflow": "12.5 L/mnt",
                "temperature_sigma": "1315",
            }
        ],
        "notes": "ok",
    }


def _make_job_manager(tmp_path: Path, handler) -> JobManager:
    s = Settings()
    s.work_dir = tmp_path / "work"
    s.router_base_url = "http://router.test/v1"
    s.router_api_key = "test-key"
    s.prepare_dirs()
    v = Vision(s)
    v.client = httpx.AsyncClient(base_url=s.router_base_url, transport=httpx.MockTransport(handler))
    return JobManager(s, v)


def test_batch_multipage_dual_preset_job_and_alias(tmp_path: Path):
    captured = []

    def handler(req: httpx.Request):
        captured.append(json.loads(req.content.decode()))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(_sample_dual_json())}, "finish_reason": "stop"}]},
        )

    jm = _make_job_manager(tmp_path, handler)

    async def run_test():
        job = jm.create("509.pdf", "mock/model", "image_pages", preset="sambung_strip_k1_k9")
        job.pdf_path.write_bytes(b"%PDF-1.4 fake")
        with patch("app.pdf.page_count", return_value=5), patch("app.pdf.render_page", return_value=b"fakejpeg"):
            await jm._run(job)
        return job

    job = asyncio.run(run_test())
    assert job.status == "done"
    assert job.preset == "joint_strip_mesin_mill"
    assert len(captured) == 1
    assert captured[0]["stream"] is False
    imgs = [p for p in captured[0]["messages"][1]["content"] if p.get("type") == "image_url"]
    assert len(imgs) == 5

    res = job.result
    assert res["has_header_row"] is False
    assert set(res["tables"].keys()) == {"jointstrip", "mesin_mill"}
    jr = res["tables"]["jointstrip"][0]
    mr = res["tables"]["mesin_mill"][0]
    assert len(jr) == 11 and len(mr) == 22
    assert jr[0] == "K9" and jr[4] == "5240025I04" and jr[5] == "3,96"
    assert jr[8] == "API 5L L245M PSL 2" and jr[9] == "TEMPEL" and jr[10] == ""
    assert mr[0] == "21-Okt" and mr[2] == "" and mr[8:12] == ["IMP 34", "", "ME 3", "70"]
    assert mr[15] == "12.50" and mr[19] == "OK" and mr[20] == "12,5"


def test_native_pdf_dual_preset_strips_think_and_uses_image_url(tmp_path: Path):
    captured = []

    def handler(req: httpx.Request):
        captured.append(json.loads(req.content.decode()))
        content = "<think>cek halaman</think>\n" + json.dumps(_sample_dual_json())
        return httpx.Response(200, json={"choices": [{"message": {"content": content}, "finish_reason": "stop"}]})

    jm = _make_job_manager(tmp_path, handler)

    async def run_test():
        job = jm.create("509.pdf", "mock/model", "native_pdf", preset="joint_strip_mesin_mill")
        job.pdf_path.write_bytes(b"%PDF-1.4 fake")
        with patch("app.pdf.page_count", return_value=2):
            await jm._run(job)
        return job

    job = asyncio.run(run_test())
    assert job.status == "done"
    pdf_part = captured[0]["messages"][1]["content"][1]
    assert pdf_part["type"] == "image_url"
    assert pdf_part["image_url"]["url"].startswith("data:application/pdf;base64,")
    assert len(job.result["tables"]["jointstrip"]) == 1
    assert len(job.result["tables"]["mesin_mill"]) == 1


def test_split_pages_accepts_3_and_5_equals():
    text = "=== HALAMAN 1 ===\nbaris 1\n===== HALAMAN 2 =====\nbaris 2"
    assert split_pages(text) == {1: "baris 1", 2: "baris 2"}
