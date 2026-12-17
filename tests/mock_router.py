"""9Router palsu untuk uji tanpa homeserver: python tests/mock_router.py (port 20128)."""
import re

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
calls = {"n": 0}


@app.get("/v1/models")
async def models():
    return {"data": [{"id": "mock/vision-a"}, {"id": "mock/vision-b"}]}


@app.post("/v1/chat/completions")
async def chat(req: Request):
    calls["n"] += 1
    if calls["n"] == 1:  # gagal sementara pertama kali untuk menguji retry
        return JSONResponse({"error": {"message": "upstream busy"}}, status_code=429, headers={"Retry-After": "1"})
    body = await req.json()
    text = body["messages"][1]["content"][0]["text"]
    page = int(re.search(r"Halaman (\d+)", text).group(1))
    header = "| No | Nama | Nominal |"
    rows = [f"| {page * 2 - 1} | Budi | 1.500.000 |", f"| {page * 2} | | [TIDAK_TERBACA] |"]
    out = f"Laporan halaman {page}\n\n{header}\n" + "\n".join(rows) + "\n\nCatatan kaki."
    return {"choices": [{"message": {"content": out}, "finish_reason": "stop"}]}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=20128, log_level="warning")
