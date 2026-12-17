"""Uji end-to-end: python tests/e2e.py <pdf> [base_url] [token] [preset] [process_mode]."""
import sys
import time

import httpx


def _print_tsv(rows: list[list[str]], limit: int = 10) -> None:
    for row in rows[:limit]:
        print(" <TAB> ".join(str(c) for c in row))
    if len(rows) > limit:
        print(f"... ({len(rows) - limit} baris lainnya)")


def main() -> None:
    if len(sys.argv) < 2:
        print("Pemakaian: python tests/e2e.py <pdf> [base_url] [token] [preset] [process_mode]")
        sys.exit(2)

    pdf = sys.argv[1]
    base = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8000"
    token = sys.argv[3] if len(sys.argv) > 3 else ""
    preset = sys.argv[4] if len(sys.argv) > 4 else ""
    process_mode = sys.argv[5] if len(sys.argv) > 5 else ""

    headers = {"Authorization": f"Bearer {token}"} if token else {}
    params = {"filename": pdf.replace("\\", "/").rsplit("/", 1)[-1]}
    if preset:
        params["preset"] = preset
    if process_mode:
        params["process_mode"] = process_mode

    with httpx.Client(base_url=base, headers=headers, timeout=30) as c:
        with open(pdf, "rb") as f:
            r = c.post("/v1/ocr", params=params, content=f.read(), headers={"Content-Type": "application/pdf"})
        r.raise_for_status()
        job = r.json()["job_id"]
        print("job_id:", job, "preset:", r.json().get("preset"), "mode:", r.json().get("process_mode"))
        while True:
            d = c.get(f"/v1/ocr/{job}").json()
            print(d["status"], d["page"], "/", d["total"], d.get("detail", ""))
            if d["status"] in {"done", "error", "cancelled"}:
                break
            time.sleep(1)

    print("warnings:", d.get("warnings", []), "| error:", d.get("error", ""))
    if d["status"] != "done":
        sys.exit(1)

    res = d["result"]
    print(
        "preset:", d.get("preset"),
        "pages:", res.get("page_count"),
        "failed:", res.get("failed_pages"),
        "elapsed:", d.get("elapsed_s"),
    )
    tables = res.get("tables")
    if isinstance(tables, dict):
        for name in ("jointstrip", "mesin_mill"):
            rows = tables.get(name) or []
            print(f"--- {name} ({len(rows)} baris) ---")
            _print_tsv(rows)
    else:
        rows = res.get("table_rows") or []
        print(f"has_header_row: {res.get('has_header_row')} | table_rows: {len(rows)}")
        _print_tsv(rows)
    print("----")
    print((res.get("full_text") or "")[:300])


if __name__ == "__main__":
    main()
