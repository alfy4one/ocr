"""9Router palsu untuk uji tanpa homeserver: python tests/mock_router.py (port 20128)."""
import json
import re

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
calls = {"n": 0}


def _extract_user_text(body: dict) -> str:
    content = body["messages"][1]["content"]
    if isinstance(content, str):
        return content
    return "\n".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")


def _page_table(page: int) -> str:
    header = "| No | Nama | Nominal |"
    sep = "| --- | --- | --- |"
    rows = [f"| {page * 2 - 1} | Budi | 1.500.000 |", f"| {page * 2} | | [TIDAK_TERBACA] |"]
    return f"Laporan halaman {page}\n\n{header}\n{sep}\n" + "\n".join(rows) + "\n\nCatatan kaki."


@app.get("/v1/models")
async def models():
    return {"data": [{"id": "mock/vision-a"}, {"id": "mock/vision-b"}]}


@app.post("/v1/chat/completions")
async def chat(req: Request):
    calls["n"] += 1
    if calls["n"] == 1:  # gagal sementara pertama kali untuk menguji retry
        return JSONResponse({"error": {"message": "upstream busy"}}, status_code=429, headers={"Retry-After": "1"})

    body = await req.json()
    text = _extract_user_text(body)

    if "jointstrip" in text and "mesin_mill" in text:
        out = json.dumps(
            {
                "jointstrip": [
                    {
                        "mesin": "K9",
                        "shift": "1",
                        "tanggal": "21/10/2026",
                        "asal_coil": "Krakatau Posco",
                        "no_coil_pisau": "5240025I04",
                        "tebal_pisau": "3,96",
                        "ampere": "245",
                        "speed": "490",
                        "jenis_bahan": "API 5L L245M PSL 2",
                        "posisi_strip": "TEMPEL",
                        "nama_operator": "",
                    }
                ],
                "mesin_mill": [
                    {
                        "tanggal": "21-Okt",
                        "shift": "1",
                        "pa": "",
                        "mesin": "K9",
                        "od_mm": "60,3",
                        "t_mm": "3,96",
                        "panjang_mm": "6000",
                        "customer": "STOCK",
                        "impeder_case_mm": "34",
                        "core_mm": "",
                        "holder_remove": "ME 3",
                        "id_work_coil_mm": "70",
                        "radius_pahat_luas": "35",
                        "tipe": "HITACHI",
                        "spec_material": "API 5L L245M PSL 2",
                        "jam_cek": "12.50",
                        "p_current_pct": "32",
                        "e_phase_voltase": "45",
                        "speed_mill": "11,2",
                        "hasil_uji_pipa": "OK",
                        "impeder_waterflow": "12,5",
                        "temperature_sigma": "1315",
                    }
                ],
                "notes": "Respons dummy mock_router",
            }
        )
    elif "=== HALAMAN N ===" in text:
        m = re.search(r"memiliki\s+(\d+)\s+halaman", text, re.IGNORECASE)
        total = int(m.group(1)) if m else 1
        out = "\n\n".join(f"=== HALAMAN {p} ===\n{_page_table(p)}" for p in range(1, total + 1))
    else:
        m = re.search(r"halaman\s+(\d+)", text, re.IGNORECASE)
        page = int(m.group(1)) if m else 1
        out = _page_table(page)

    return {"choices": [{"message": {"content": out}, "finish_reason": "stop"}]}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=20128, log_level="warning")
