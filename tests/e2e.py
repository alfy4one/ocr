"""Uji end-to-end: python tests/e2e.py <pdf> [base_url] [token]  (server dan router harus sudah berjalan)."""
import sys
import time

import httpx

pdf, base, token = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8000", sys.argv[3]
h = {"Authorization": f"Bearer {token}"}
with httpx.Client(base_url=base, headers=h, timeout=30) as c:
    with open(pdf, "rb") as f:
        r = c.post("/v1/ocr", params={"filename": "test.pdf"}, content=f.read(), headers={"Content-Type": "application/pdf"})
    r.raise_for_status()
    job = r.json()["job_id"]
    while True:
        d = c.get(f"/v1/ocr/{job}").json()
        print(d["status"], d["page"], "/", d["total"])
        if d["status"] in {"done", "error"}:
            break
        time.sleep(1)
    print("warnings:", d["warnings"], "| error:", d.get("error"))
    res = d["result"]
    print("has_table:", res["has_table"], "failed:", res["failed_pages"], "elapsed:", d["elapsed_s"])
    print(res["table_tsv"].replace("\t", " <TAB> "))
    print("----")
    print(res["full_text"][:300])
