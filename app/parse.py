"""Parser & normalizer hasil OCR (mode bebas maupun preset Joint Strip & Mesin MILL)."""
import json
import re
from .prompts import JOINT_HEADERS, MILL_HEADERS

_SEP_CELL = re.compile(r"^:?-{2,}:?$")
_DITTO_TOKENS = {'"', "''", "“", "”", "〃", "sda", "sda.", "idem"}
_EMPTY_TOKENS = {"", "-", "--", "—", "null", "none", "n/a"}

BULAN_ID = {
    1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr",
    5: "Mei", 6: "Jun", 7: "Jul", 8: "Agu",
    9: "Sep", 10: "Okt", 11: "Nov", 12: "Des",
}
_BULAN_REV = {v.lower(): k for k, v in BULAN_ID.items()}
_BULAN_REV.update({"agt": 8, "aug": 8, "may": 5, "oct": 10, "dec": 12})

_ME_RE = re.compile(r"\bME(?:\s*[-]?\s*\d+)?\b", re.IGNORECASE)
_X_EXPR_RE = re.compile(r"\d+(?:[.,]\d+)?(?:\s*[xX×*]\s*\d+(?:[.,]\d+)?)+")
_IMP_RE = re.compile(r"\bIMP\b\.?\s*", re.IGNORECASE)


def clean_cell(text: str) -> str:
    return re.sub(r"[\t\r\n]+", " ", str(text or "")).strip()


def _split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [clean_cell(c) for c in s.split("|")]


def _is_separator(cells: list[str]) -> bool:
    return bool(cells) and all(_SEP_CELL.match(c.replace(" ", "")) for c in cells if c != "")


def parse_markdown_tables(text: str) -> list[list[list[str]]]:
    tables: list[list[list[str]]] = []
    cur: list[list[str]] = []
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if "|" in line and line.count("|") >= 2:
            cells = _split_row(line)
            if _is_separator(cells):
                continue
            cur.append(cells)
        else:
            if len(cur) >= 2:
                tables.append(cur)
            cur = []
    if len(cur) >= 2:
        tables.append(cur)
    return tables


def combine_page_tables(page_tables: list[list[list[list[str]]]]) -> tuple[list[list[str]], bool]:
    flat: list[list[list[str]]] = [t for pt in page_tables for t in pt if t]
    if not flat:
        return [], False
    max_cols = max(len(r) for t in flat for r in t)
    first_header = [c.lower() for c in flat[0][0]]
    combined: list[list[str]] = []
    for t_idx, t in enumerate(flat):
        for r_idx, row in enumerate(t):
            padded = row + [""] * (max_cols - len(row))
            if t_idx > 0 and r_idx == 0 and [c.lower() for c in padded[: len(first_header)]] == first_header:
                continue
            combined.append(padded)
    has_header = len(combined) >= 2
    return combined, has_header


def build_result(page_texts: list[str], failed_pages: list[int]) -> dict:
    page_tables = [parse_markdown_tables(t) for t in page_texts]
    rows, has_header = combine_page_tables(page_tables)
    joined_parts = []
    for idx, t in enumerate(page_texts, start=1):
        if len(page_texts) > 1:
            joined_parts.append(f"=== HALAMAN {idx} ===\n{t.strip()}")
        else:
            joined_parts.append(t.strip())
    return {
        "table_rows": rows,
        "has_header_row": has_header,
        "full_text": "\n\n".join(p for p in joined_parts if p),
        "page_count": len(page_texts),
        "failed_pages": failed_pages,
    }


# ---------------------------------------------------------------------------
# Normalizer & Cross-Validator untuk Preset Joint Strip & Mesin MILL
# ---------------------------------------------------------------------------

def norm_machine(val: str) -> str:
    s = clean_cell(val).upper()
    if not s:
        return ""
    m500 = re.search(r"\b50([1-9])\b", s)
    if m500:
        return f"K{m500.group(1)}"
    mk = re.fullmatch(r"(?:MILL\s*[-_]?\s*K?|M|K)?\s*[-_]?\s*0?([1-9])", s)
    if mk:
        return f"K{mk.group(1)}"
    return s


def norm_shift(val: str) -> str:
    s = clean_cell(val).upper()
    if not s:
        return ""
    s = re.sub(r"^(?:SHIFT|SHF|S)\s*[-_:]?\s*", "", s)
    roman = {"I": "1", "II": "2", "III": "3"}
    return roman.get(s, s)


def norm_date(val: str) -> str:
    s = clean_cell(val)
    if not s:
        return ""
    m = re.search(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})", s)
    if not m:
        return s
    d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
    if len(y) == 2:
        y = "20" + y
    return f"{d:02d}/{mo:02d}/{y}"


def norm_date_mill(val: str) -> str:
    """Format dd-mmm Indonesia khusus mesin_mill (contoh: 31-Okt)."""
    s = clean_cell(val)
    if not s:
        return ""
    m_iso = re.search(r"(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})", s)
    if m_iso:
        mo, d = int(m_iso.group(2)), int(m_iso.group(3))
        if 1 <= d <= 31 and 1 <= mo <= 12:
            return f"{d:02d}-{BULAN_ID[mo]}"
    m = re.search(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})", s)
    if m:
        d, mo = int(m.group(1)), int(m.group(2))
        if 1 <= d <= 31 and 1 <= mo <= 12:
            return f"{d:02d}-{BULAN_ID[mo]}"
    m_txt = re.search(r"(\d{1,2})[\s/\-.]+([A-Za-z]{3,})", s)
    if m_txt:
        d, mon = int(m_txt.group(1)), m_txt.group(2)[:3].lower()
        if 1 <= d <= 31 and mon in _BULAN_REV:
            return f"{d:02d}-{BULAN_ID[_BULAN_REV[mon]]}"
    return s


def norm_coil_pisau(val: str) -> str:
    """Gabung no coil + pisau tanpa spasi/strip, KECUALI huruf E wajib 1 spasi (201283E 16)."""
    s = re.sub(r"\s+", " ", clean_cell(val)).upper()
    if s.lower() in _EMPTY_TOKENS:
        return ""
    m = re.match(r"^([A-Z0-9]+?)[\s\-]*([A-Z])[\s\-]*(\d{1,3})$", s)
    if m:
        coil, letter, variant = m.group(1), m.group(2), m.group(3)
        return f"{coil}E {variant}" if letter == "E" else f"{coil}{letter}{variant}"
    compact = re.sub(r"[\s\-]+", "", s)
    return re.sub(r"E(\d+)$", r"E \1", compact)


def norm_decimal(val: str) -> str:
    """Seragamkan desimal ke koma (,) dan buang satuan umum."""
    s = clean_cell(val)
    if s.lower() in _EMPTY_TOKENS:
        return ""
    s_num = re.sub(r"(?<=\d)\.(?=\d)", ",", s)
    m = re.fullmatch(r"([+-]?\d+(?:,\d+)?)\s*(?:MM|M/MIN|L/MNT|L/MIN|LPM|%|°C)?", s_num, re.IGNORECASE)
    return m.group(1) if m else s_num


def norm_number_only(val: str) -> str:
    """Ambil angka pertama saja (mis. '70/35' -> '70', '12.5 L/mnt' -> '12,5')."""
    s = clean_cell(val)
    if s.lower() in _EMPTY_TOKENS:
        return ""
    m = re.search(r"[+-]?\d+(?:[.,]\d+)?", s)
    return m.group(0).replace(".", ",") if m else s


def norm_time(val: str) -> str:
    """Format jam HH.MM (titik, bukan titik dua)."""
    s = clean_cell(val)
    if s.lower() in _EMPTY_TOKENS:
        return ""
    m = re.fullmatch(r"(\d{1,2})[:.](\d{1,2})", s)
    if m:
        hh, mm = int(m.group(1)), int(m.group(2))
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return f"{hh:02d}.{mm:02d}"
    return s


def norm_dimension(val: str, keep_imp: bool = False) -> str:
    """Format dimensi 2/3 sisi ('275 x 125 x 250'); buang Ø, mm, dan IMP kecuali keep_imp=True."""
    s = clean_cell(val)
    if not s:
        return ""
    has_imp = bool(_IMP_RE.search(s))
    s_clean = re.sub(r"[Øø⌀]", "", s)
    s_clean = re.sub(r"(?i)(?:(?<=\d)|\b)\s*mm\b", "", s_clean)
    s_clean = _IMP_RE.sub("", s_clean)
    s_clean = re.sub(r"\s*[xX×*]\s*", " x ", s_clean)
    s_clean = re.sub(r"\s+", " ", s_clean).strip(" ;,/()-")
    if keep_imp and has_imp and s_clean:
        return f"IMP {s_clean}"
    return s_clean


def split_case_core_holder(case_raw: str, core_raw: str, holder_raw: str = "") -> tuple[str, str, str]:
    """Pisahkan CASE, CORE, HOLDER REMOVE dengan aturan IMP/ME/X."""
    case_s, core_s, holder_s = clean_cell(case_raw), clean_cell(core_raw), clean_cell(holder_raw)

    if ";" in case_s:
        left, right = case_s.split(";", 1)
        if _ME_RE.search(right):
            case_s = left.strip()
            holder_s = f"{holder_s} {right}".strip() if holder_s else right.strip()

    if core_s and _ME_RE.search(core_s):
        holder_s = f"{holder_s} {core_s}".strip() if holder_s else core_s
        core_s = ""

    holder_has_me = bool(_ME_RE.search(holder_s))
    holder_x = _X_EXPR_RE.findall(holder_s)
    if holder_has_me and holder_x:
        holder_out = norm_dimension(holder_x[0], keep_imp=False)
    elif holder_has_me:
        holder_out = re.sub(r"\s+", " ", holder_s).strip().upper()
    else:
        holder_out = norm_dimension(holder_s, keep_imp=False) if holder_s else ""

    keep_imp = bool(_ME_RE.search(holder_out)) and not bool(_X_EXPR_RE.search(case_s))
    case_out = norm_dimension(case_s, keep_imp=keep_imp)
    core_out = norm_dimension(core_s, keep_imp=False) if core_s else ""
    return case_out, core_out, holder_out


def _is_ditto(val: str) -> bool:
    return clean_cell(val).lower() in _DITTO_TOKENS


def _extract_json_object(raw_text: str) -> dict:
    txt = re.sub(r"<think>.*?</think>", "", raw_text or "", flags=re.S).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", txt, re.DOTALL | re.IGNORECASE)
    if fence:
        txt = fence.group(1)
    else:
        start = txt.find("{")
        end = txt.rfind("}")
        if start != -1 and end > start:
            txt = txt[start : end + 1]
    for candidate in (txt, re.sub(r':\s*"""', ': "\\""', txt)):
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


_JOINT_KEYS = [
    ("mesin", ["mesin", "machine", "line"]),
    ("shift", ["shift"]),
    ("tanggal", ["tanggal", "date", "tgl"]),
    ("asal_coil", ["asal_coil", "asal coil", "supplier", "asal"]),
    ("no_coil_pisau", ["no_coil_pisau", "no-coil - pisau", "no_coil", "coil"]),
    ("tebal_pisau", ["tebal_pisau", "tebal pisau", "tebal", "thickness"]),
    ("ampere", ["ampere", "amp"]),
    ("speed", ["speed", "kecepatan"]),
    ("jenis_bahan", ["jenis_bahan", "jenis bahan", "material", "spec"]),
    ("posisi_strip", ["posisi_strip", "posisi strip", "posisi"]),
    ("nama_operator", ["nama_operator", "nama operator", "operator"]),
]

_MILL_KEYS = [
    ("tanggal", ["tanggal", "date", "tgl"]),
    ("shift", ["shift"]),
    ("pa", ["pa"]),
    ("mesin", ["mesin", "machine", "line"]),
    ("od_mm", ["od_mm", "ø 1(mm)", "od", "diameter"]),
    ("t_mm", ["t_mm", "t(mm)", "t (mm)", "tebal", "tebal (mm)", "thickness", "thickness (mm)", "thickness_mm"]),
    ("panjang_mm", ["panjang_mm", "panjang(mm)", "panjang", "length"]),
    ("customer", ["customer", "pelanggan"]),
    ("impeder_case_mm", ["impeder_case_mm", "impeder case (mm)", "impeder_case"]),
    ("core_mm", ["core_mm", "core (mm)", "core"]),
    ("holder_remove", ["holder_remove", "holder remove"]),
    ("id_work_coil_mm", ["id_work_coil_mm", "id work coil (mm)", "id work coil", "id_work_coil", "work_coil", "work coil", "work_coil_mm", "id_coil"]),
    ("radius_pahat_luas", ["radius_pahat_luas", "radius pahat luas", "radius_pahat_luar"]),
    ("tipe", ["tipe", "type"]),
    ("spec_material", ["spec_material", "spec material", "material", "jenis_bahan"]),
    ("jam_cek", ["jam_cek", "jam cek", "jam"]),
    ("p_current_pct", ["p_current_pct", "p current(%)", "p_current"]),
    ("e_phase_voltase", ["e_phase_voltase", "e phase((%)voltase", "e phase(%)voltase", "e_phase"]),
    ("speed_mill", ["speed_mill", "speed/mill (m/min)2", "speed"]),
    ("hasil_uji_pipa", ["hasil_uji_pipa", "hasil uji pipa", "hasil_uji"]),
    ("impeder_waterflow", ["impeder_waterflow", "impeder waterflow", "waterflow"]),
    ("temperature_sigma", ["temperature_sigma", "temperature sigma", "temp_sigma", "temperature"]),
]


def _row_from_item(item, key_spec: list[tuple[str, list[str]]]) -> list[str]:
    if isinstance(item, list):
        vals = [clean_cell(x) for x in item]
        return (vals + [""] * len(key_spec))[: len(key_spec)]
    if not isinstance(item, dict):
        return [""] * len(key_spec)
    lower_map = {str(k).strip().lower(): clean_cell(v) for k, v in item.items() if v is not None}
    out: list[str] = []
    for _, aliases in key_spec:
        val = ""
        for a in aliases:
            if a in lower_map and lower_map[a] != "":
                val = lower_map[a]
                break
        out.append(val)
    return out


def _propagate_dittos(rows: list[list[str]], skip_cols: set[int] | None = None) -> None:
    skip = skip_cols or set()
    for r_idx in range(1, len(rows)):
        for c_idx in range(len(rows[r_idx])):
            if c_idx in skip:
                continue
            if _is_ditto(rows[r_idx][c_idx]):
                rows[r_idx][c_idx] = rows[r_idx - 1][c_idx]


def _fill_shared_context(rows: list[list[str]], col_indices: list[int]) -> None:
    for c in col_indices:
        first_val = next((r[c] for r in rows if r[c]), "")
        if not first_val:
            continue
        cur = first_val
        for r in rows:
            if r[c]:
                cur = r[c]
            else:
                r[c] = cur


def _normalize_joint_rows(raw_items: list) -> list[list[str]]:
    rows = [_row_from_item(it, _JOINT_KEYS) for it in (raw_items or [])]
    rows = [r for r in rows if any(c for c in r)]
    _propagate_dittos(rows, skip_cols={9, 10})
    for r in rows:
        r[0] = norm_machine(r[0])
        r[1] = norm_shift(r[1])
        r[2] = norm_date(r[2])
        r[4] = norm_coil_pisau(r[4])
        r[5] = norm_decimal(r[5])
        r[6] = norm_decimal(r[6])
        r[7] = norm_decimal(r[7])
        r[9] = "TEMPEL"
        r[10] = ""  # Sementara dikosongkan sampai kamus nama master terkumpul
    _fill_shared_context(rows, [0, 1, 2])
    return rows


def _normalize_mill_rows(raw_items: list) -> list[list[str]]:
    rows = [_row_from_item(it, _MILL_KEYS) for it in (raw_items or [])]
    rows = [r for r in rows if any(c for c in r)]
    _propagate_dittos(rows, skip_cols={2, 19})
    # Wariskan header & pasangan (core, holder) SEBELUM split_case_core_holder agar IMP tidak terbuang premature
    _fill_shared_context(rows, [0, 1, 3, 4, 5, 6, 7, 8, 11, 12, 13, 14])
    cur_pair = next(((r[9], r[10]) for r in rows if r[9] or r[10]), ("", ""))
    for r in rows:
        if r[9] or r[10]:
            cur_pair = (r[9], r[10])
        else:
            r[9], r[10] = cur_pair
    for r in rows:
        r[0] = norm_date_mill(r[0])
        r[1] = norm_shift(r[1])
        r[2] = ""  # Kolom PA sementara dikosongkan
        r[3] = norm_machine(r[3])
        r[8], r[9], r[10] = split_case_core_holder(r[8], r[9], r[10])
        r[11] = norm_number_only(r[11])
        r[20] = norm_number_only(r[20])
        for idx in (4, 5, 6, 12, 16, 17, 18, 21):
            r[idx] = norm_decimal(r[idx])
        r[15] = norm_time(r[15])
        r[19] = "OK"
    return rows


def _to_float(val: str) -> float | None:
    try:
        return float(str(val).replace(",", "."))
    except Exception:
        return None


def _reconcile_cross_forms(
    joint_rows: list[list[str]],
    mill_rows: list[list[str]],
) -> list[str]:
    warnings: list[str] = []

    for idx, jr in enumerate(joint_rows, start=1):
        if jr[0] == "K3":
            warnings.append(f"Joint Strip baris #{idx}: terdeteksi mesin K3 (503 sudah tidak beroperasi, periksa ulang).")
        if jr[5]:
            fv = _to_float(jr[5])
            if fv is None:
                warnings.append(f"Joint Strip baris #{idx}: tebal pisau '{jr[5]}' bukan angka valid.")
            elif fv >= 10:
                warnings.append(f"Joint Strip baris #{idx}: tebal pisau '{jr[5]}' >= 10 (periksa posisi koma desimal).")

    if joint_rows and mill_rows:
        for j_col, m_col in ((0, 3), (1, 1), (2, 0)):
            j_vals = {r[j_col] for r in joint_rows if r[j_col]}
            m_vals = {r[m_col] for r in mill_rows if r[m_col]}
            # Jangan menimpa tanggal jointstrip (DD/MM/YYYY) dengan dd-mmm tanpa tahun
            if not j_vals and len(m_vals) == 1 and (j_col, m_col) != (2, 0):
                only = next(iter(m_vals))
                for r in joint_rows:
                    r[j_col] = only
            elif not m_vals and len(j_vals) == 1:
                only = next(iter(j_vals))
                val = norm_date_mill(only) if (j_col, m_col) == (2, 0) else only
                for r in mill_rows:
                    r[m_col] = val

    mill_by_full: dict[tuple[str, str, str], list[list[str]]] = {}
    mill_by_ms: dict[tuple[str, str], list[list[str]]] = {}
    mill_dates_by_ms: dict[tuple[str, str], set[str]] = {}
    for mr in mill_rows:
        mill_by_full.setdefault((mr[3], mr[1], mr[0]), []).append(mr)
        mill_by_ms.setdefault((mr[3], mr[1]), []).append(mr)
        if mr[0]:
            mill_dates_by_ms.setdefault((mr[3], mr[1]), set()).add(mr[0])

    for idx, jr in enumerate(joint_rows, start=1):
        jr_date_mill = norm_date_mill(jr[2])
        matches = mill_by_full.get((jr[0], jr[1], jr_date_mill)) or []
        if not matches:
            ms_key = (jr[0], jr[1])
            ms_dates = mill_dates_by_ms.get(ms_key, set())
            # Hanya fallback tanpa tanggal jika tidak ada bentrok lintas tanggal di bundel yang sama
            if not jr_date_mill or not ms_dates:
                matches = mill_by_ms.get(ms_key) or []
        if not matches:
            continue
        mr = matches[0]

        j_mat, m_mat = jr[8], mr[14]
        if not j_mat and m_mat:
            jr[8] = m_mat
        elif not m_mat and j_mat:
            for m_item in matches:
                if not m_item[14]:
                    m_item[14] = j_mat
        elif j_mat and m_mat:
            norm_j = re.sub(r"[^A-Z0-9]", "", j_mat.upper())
            norm_m = re.sub(r"[^A-Z0-9]", "", m_mat.upper())
            if norm_j and norm_m and norm_j != norm_m:
                warnings.append(
                    f"Joint Strip baris #{idx} ({jr[0]}, Shift {jr[1]}): jenis bahan '{j_mat}' "
                    f"berbeda dengan SPEC MATERIAL '{m_mat}' di Mesin MILL."
                )

        j_thk, m_thk = jr[5], mr[5]
        if not j_thk and m_thk:
            jr[5] = m_thk
        elif not m_thk and j_thk:
            for m_item in matches:
                if not m_item[5]:
                    m_item[5] = j_thk
        elif j_thk and m_thk:
            fj, fm = _to_float(j_thk), _to_float(m_thk)
            if fj is not None and fm is not None and abs(fj - fm) > 1e-6:
                warnings.append(
                    f"Joint Strip baris #{idx} ({jr[0]}, Shift {jr[1]}): tebal pisau '{j_thk}' "
                    f"berbeda dengan T(MM) '{m_thk}' di Mesin MILL."
                )

    return warnings


def build_dual_result(raw_text: str, page_count: int) -> tuple[dict, list[str]]:
    payload = _extract_json_object(raw_text)
    joint_rows = _normalize_joint_rows(payload.get("jointstrip") or [])
    mill_rows = _normalize_mill_rows(payload.get("mesin_mill") or [])
    warnings = _reconcile_cross_forms(joint_rows, mill_rows)

    if not joint_rows and not mill_rows:
        warnings.append("Tidak ada baris Joint Strip maupun Mesin MILL yang terdeteksi dari JSON respons.")

    notes = clean_cell(payload.get("notes", ""))
    summary_lines = [
        f"Joint Strip: {len(joint_rows)} baris data ({len(JOINT_HEADERS)} kolom)",
        f"Mesin MILL: {len(mill_rows)} baris data ({len(MILL_HEADERS)} kolom)",
    ]
    if notes:
        summary_lines.append(f"Catatan OCR: {notes}")
    if not payload:
        summary_lines.append("\n--- Respons Mentah ---\n" + (raw_text or "").strip())

    result = {
        "tables": {
            "jointstrip": joint_rows,
            "mesin_mill": mill_rows,
        },
        "table_rows": joint_rows,
        "has_header_row": False,
        "full_text": "\n".join(summary_lines),
        "page_count": page_count,
        "failed_pages": [],
    }
    return result, warnings