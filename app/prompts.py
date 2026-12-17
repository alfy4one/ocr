"""Prompt OCR umum dan preset laporan produksi (Joint Strip & Mesin MILL)."""

JOINT_HEADERS = [
    "mesin",
    "shift",
    "tanggal",
    "asal coil",
    "no-coil - pisau",
    "tebal pisau",
    "ampere",
    "speed",
    "jenis bahan",
    "posisi strip",
    "nama operator",
]

MILL_HEADERS = [
    "TANGGAL",
    "SHIFT",
    "PA",
    "MESIN",
    "Ø 1(MM)",
    "T(MM)",
    "PANJANG(MM)",
    "CUSTOMER",
    "IMPEDER CASE (MM)",
    "CORE (MM)",
    "HOLDER REMOVE",
    "ID WORK COIL (MM)",
    "RADIUS PAHAT LUAS",
    "TIPE",
    "SPEC MATERIAL",
    "JAM CEK",
    "P CURRENT(%)",
    "E PHASE(%)VOLTASE",
    "SPEED/MILL (M/MIN)2",
    "HASIL UJI PIPA",
    "IMPEDER WATERFLOW",
    "TEMPERATURE SIGMA",
]

PRESET_LABELS = {
    "general": "OCR Umum / Bebas",
    "joint_strip_mesin_mill": "Joint Strip & Mesin MILL",
    "sambung_strip_k1_k9": "Joint Strip & Mesin MILL",
}


def normalize_preset(preset: str | None) -> str:
    p = (preset or "general").strip().lower()
    if p in ("joint_strip_mesin_mill", "sambung_strip_k1_k9"):
        return "joint_strip_mesin_mill"
    return "general"


def page_prompt(page_num: int, total_pages: int) -> str:
    return (
        f"Ekstrak seluruh teks dan tabel dari halaman {page_num} (dari {total_pages}) dokumen PDF ini.\n"
        "Aturan:\n"
        "1. Salin semua teks dan angka persis seperti tertulis pada dokumen (termasuk tulisan tangan).\n"
        "2. Jika terdapat tabel, format sebagai tabel Markdown standar menggunakan pemisah `|` dengan baris header dan pemisah `| --- |`.\n"
        "3. Jangan mengarang atau menebak data yang tidak terlihat; tulis `-` atau kosongkan sel jika tidak terbaca.\n"
        "4. Pertahankan urutan baca dari atas ke bawah, kiri ke kanan."
    )


def whole_pdf_prompt() -> str:
    return (
        "Ekstrak seluruh teks dan tabel dari semua halaman PDF ini secara berurutan.\n"
        "Aturan:\n"
        "1. Pisahkan tiap halaman dengan penanda `=== HALAMAN N ===`.\n"
        "2. Format setiap tabel menggunakan tabel Markdown standar (`| kol1 | kol2 |`).\n"
        "3. Salin angka dan tulisan tangan apa adanya tanpa menambah atau mengubah nilai."
    )


def preset_batch_prompt(preset: str, total_pages: int) -> str:
    norm = normalize_preset(preset)
    if norm != "joint_strip_mesin_mill":
        return whole_pdf_prompt()

    return f"""Kamu menerima {total_pages} halaman scan laporan produksi pipa (tulisan tangan dan cetakan formulir) dalam satu bundel.
Tugasmu adalah mengekstrak data ke dalam DUA tabel JSON sekaligus:
1) `jointstrip` (dari formulir Laporan Sambung Strip / Joint Strip)
2) `mesin_mill` (dari formulir Laporan Harian / Technical Data Mesin MILL)

Kembalikan HANYA objek JSON valid (tanpa teks pembuka/penutup) dengan struktur persis berikut:
{{
  "jointstrip": [
    {{
      "mesin": "",
      "shift": "",
      "tanggal": "",
      "asal_coil": "",
      "no_coil_pisau": "",
      "tebal_pisau": "",
      "ampere": "",
      "speed": "",
      "jenis_bahan": "",
      "posisi_strip": "",
      "nama_operator": ""
    }}
  ],
  "mesin_mill": [
    {{
      "tanggal": "",
      "shift": "",
      "pa": "",
      "mesin": "",
      "od_mm": "",
      "t_mm": "",
      "panjang_mm": "",
      "customer": "",
      "impeder_case_mm": "",
      "core_mm": "",
      "holder_remove": "",
      "id_work_coil_mm": "",
      "radius_pahat_luas": "",
      "tipe": "",
      "spec_material": "",
      "jam_cek": "",
      "p_current_pct": "",
      "e_phase_voltase": "",
      "speed_mill": "",
      "hasil_uji_pipa": "",
      "impeder_waterflow": "",
      "temperature_sigma": ""
    }}
  ],
  "notes": "catatan singkat halaman mana berisi form apa atau angka yang meragukan"
}}

ATURAN KETAT EKSTRAKSI & NORMALISASI:
1. Kode Mesin (`mesin`):
   - Selalu tulis dalam format `K1` sampai `K9` (contoh: `501` -> `K1`, `502` -> `K2`, ..., `509` -> `K9`, `Mill 4` / `M4` / `04` -> `K4`).
   - JANGAN menggabungkan kata `Mill` dengan `K` (jangan tulis `Mill K4`, cukup `K4`).
2. Kolom `pa` pada `mesin_mill`:
   - SELALU isi string kosong `""`. Jangan isi apa pun di kolom `pa`.
3. Format Tanggal (`tanggal`):
   - Untuk `jointstrip`, gunakan format `DD/MM/YYYY` (contoh: `14/12/2026`). Jika tanggal hanya tertulis sekali di header formulir, terapkan ke semua baris pada halaman/shift tersebut.
4. Format Shift (`shift`):
   - Tulis angka saja: `1`, `2`, atau `3`.
5. Angka Desimal & Pengukuran:
   - Gunakan titik `.` sebagai pemisah desimal (contoh: `1,6` -> `1.6`, `19,1` -> `19.1`).
   - `no_coil_pisau`: gabungkan nomor coil dan nomor pisau dengan tanda hubung, misal `A12345 - 1` (jika tidak ada nomor pisau, tulis nomor coil saja).
   - `jam_cek`: format `HH:MM` (contoh: `08.30` -> `08:30`).
6. Tanda Pengulangan (`"` / `''` / `sda`):
   - Jika baris tulisan tangan memakai tanda petik ulang (`"` atau `sda`), salin nilai dari baris tepat di atasnya.
7. Validasi Lintas Halaman:
   - Jika halaman 1 adalah form Joint Strip dan halaman 2 adalah form Mesin MILL (atau sebaliknya) untuk shift & tanggal yang sama, pastikan `tanggal`, `shift`, dan `mesin` (`K1`..`K9`) konsisten, serta cocokan `jenis_bahan` dengan `spec_material` dan `tebal_pisau` dengan `t_mm` bila salah satu halaman lebih jelas terbaca.
8. Jika salah satu jenis formulir tidak ada di bundel PDF ini, biarkan array-nya kosong `[]`. Jangan mengarang baris data.
9. Aturan Khusus Field `mesin_mill` (JANGAN ubah aturan `jointstrip`):
   - `tanggal`: khusus `mesin_mill`, gunakan format `dd-mmm` singkatan bulan Indonesia 3 huruf (contoh: `31-10-2026` -> `31-Okt`, `05/03/2026` -> `05-Mar`, `10/08/2026` -> `10-Agu`).
   - `t_mm`: wajib ambil dari baris `THICKNESS` di header `PDT/PP/13` (cadangan: nilai tebal di `DIMENSI PIPA` / Bon Bahan Baku), isi ke SEMUA baris.
   - `impeder_case_mm`, `core_mm`, `holder_remove`:
     - Salin lengkap ukuran 2 atau 3 dimensi dengan format `275 x 125 x 250` (tanpa `Ø`/`mm`).
     - `ME` selalu ditaruh di `holder_remove` (jika tertulis di `CORE`, pindahkan ke `holder_remove` dan kosongkan `core_mm`).
     - Jika di `holder_remove` ada `ME` sekaligus ukuran ber-`x`, buang `ME` dan simpan ukuran ber-`x`-nya saja.
     - Buang awalan `IMP` jika `holder_remove` tidak memakai `ME`, ATAU jika `impeder_case_mm` sudah mengandung ukuran ber-`x` (contoh: `IMP 275 x 125 x 250 | ME 3 | kosong` -> `275 x 125 x 250 | kosong | ME 3`).
     - Pertahankan `IMP` hanya jika `holder_remove` memakai `ME` dan `impeder_case_mm` tidak mengandung `x` (contoh: `IMP 34 | ME 3 | kosong` -> `IMP 34 | kosong | ME 3`).
   - `id_work_coil_mm`: wajib baca label `ID WORK COIL (mm)` atau `Work Coil` di `PDT/PP/13` (jika tertulis rasio `70/35`, ambil `70`), isi ke SEMUA baris.
   - `impeder_waterflow`: tulis ANGKA SAJA tanpa satuan `L/mnt`, `L/min`, atau `lpm` (contoh: `12,5`)."""