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
1) `jointstrip` (dari formulir Laporan Pemakaian dan Sambung Strip / PDT/PP/03)
2) `mesin_mill` (dari formulir Laporan Technical Data Mesin MILL / PDT/PP/13)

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
      "posisi_strip": "TEMPEL",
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
      "hasil_uji_pipa": "OK",
      "impeder_waterflow": "",
      "temperature_sigma": ""
    }}
  ],
  "notes": "catatan singkat halaman mana berisi form apa atau angka yang meragukan"
}}

ATURAN KETAT EKSTRAKSI & NORMALISASI:
1. Kode Mesin (`mesin`):
   - Selalu tulis dalam format `K1` sampai `K9` (contoh: `501` -> `K1`, `502` -> `K2`, ..., `509` -> `K9`, `Mill 4` / `M4` / `04` -> `K4`; `K3`/`503` sudah tidak beroperasi).
   - JANGAN menggabungkan kata `Mill` dengan `K` (jangan tulis `Mill K4`, cukup `K4`).
2. Kolom `pa` (`mesin_mill`) & `nama_operator` (`jointstrip`):
   - Keduanya SELALU isi string kosong `""` untuk saat ini.
3. Format Tanggal (`tanggal`):
   - `jointstrip`: gunakan format `DD/MM/YYYY` (contoh: `21/10/2026`).
   - `mesin_mill`: gunakan format `dd-mmm` singkatan bulan Indonesia 3 huruf (`Jan`, `Feb`, `Mar`, `Apr`, `Mei`, `Jun`, `Jul`, `Agu`, `Sep`, `Okt`, `Nov`, `Des`; contoh: `31-Okt`, `05-Mar`, `10-Agu`).
   - Jika tanggal hanya tertulis sekali di header formulir, terapkan ke semua baris pada halaman/shift tersebut.
4. Format Shift (`shift`):
   - Tulis angka saja: `1`, `2`, atau `3` (konversi Romawi `I`/`II`/`III` yang dilingkari).
5. Angka Desimal, Jam & No. Coil:
   - Semua angka desimal gunakan koma `,` (contoh: `1.6` -> `1,6`, `3.96` -> `3,96`), KECUALI `jam_cek` gunakan titik `HH.MM` (contoh: `12:50` -> `12.50`, `14:00` -> `14.00`).
   - `no_coil_pisau`: gabungkan nomor coil/batch (cadangan: `NO BATCH` di WHS/MM/95) dan kode pisau TANPA spasi atau tanda hubung (`5240025` + `I 04` -> `5240025I04`; tulisan tangan `701` setelah batch bisa berarti `I01`, dan huruf kapital penyisip diwariskan ke baris bawahnya). KECUALI huruf `E`, wajib beri 1 spasi sebelum angka varian (contoh: `201283E 16`, bukan `201283E16`).
6. Tanda Pengulangan (`"` / `''` / `sda`) & Baris Yang Diabaikan:
   - Abaikan baris `STANDART`/`STANDARD`, subtotal, dan `TOTAL`.
   - Jika baris tulisan tangan memakai tanda petik ulang (`"` atau `sda`), salin nilai dari baris tepat di atasnya.
   - Untuk `ampere` dan `speed`: jika sel di baris tersebut kosong, isi `""` (jangan menyalin dari baris atas).
7. Validasi Lintas Halaman:
   - Tarik data pendukung dari form lain (WHS/MM/95, PDT/PP/03, PDT/PP/13) HANYA jika `mesin`, `shift`, dan `tanggal` cocok.
   - `jenis_bahan` (`jointstrip`): P1 dari `SPEC. MATERIAL` (PDT/PP/13), P2 dari `JENIS BAHAN` (WHS/MM/95).
   - Cocokkan juga `tebal_pisau` dengan `t_mm` bila salah satu halaman lebih jelas terbaca.
8. Jika salah satu jenis formulir tidak ada di bundel PDF ini, biarkan array-nya kosong `[]`. Jangan mengarang baris data.
9. Aturan Khusus Field `jointstrip` & `mesin_mill`:
   - `tebal_pisau` (`jointstrip`): wajib ambil sub-kolom `AKHIR` di bawah `TEBAL (mm)` (bukan `AWAL`). Nilainya < 10.
   - `posisi_strip` (`jointstrip`): selalu isi `"TEMPEL"` (abaikan tanda `--` di formulir).
   - `t_mm` (`mesin_mill`): wajib ambil dari baris `THICKNESS` di header PDT/PP/13 (cadangan: `DIMENSI PIPA` / WHS/MM/95), isi ke SEMUA baris.
   - `impeder_case_mm`, `core_mm`, `holder_remove`:
     - Salin lengkap ukuran 2 atau 3 dimensi dengan format `275 x 125 x 250` (tanpa `Ø`/`mm`).
     - `ME` selalu ditaruh di `holder_remove` (jika tertulis di `CORE`, pindahkan ke `holder_remove` dan kosongkan `core_mm`).
     - Jika di `holder_remove` ada `ME` sekaligus ukuran ber-`x`, buang `ME` dan simpan ukuran ber-`x`-nya saja.
     - Buang awalan `IMP` jika `holder_remove` tidak memakai `ME`, ATAU jika `impeder_case_mm` sudah mengandung ukuran ber-`x` (contoh: `IMP 275 x 125 x 250 | ME 3 | kosong` -> `275 x 125 x 250 | kosong | ME 3`).
     - Pertahankan `IMP` hanya jika `holder_remove` memakai `ME` dan `impeder_case_mm` tidak mengandung `x` (contoh: `IMP 34 | ME 3 | kosong` -> `IMP 34 | kosong | ME 3`).
   - `id_work_coil_mm`: wajib baca label `ID WORK COIL (mm)` atau `Work Coil` di PDT/PP/13 (jika rasio `70/35`, ambil `70`), isi ke SEMUA baris.
   - `p_current_pct` vs `e_phase_voltase`: PERHATIAN urutan terbalik! Pada cetakan PDT/PP/13 kolom ke-1 adalah `Voltase` dan kolom ke-2 adalah `Current`. Di JSON, isi `p_current_pct` dengan `Current` dan `e_phase_voltase` dengan `Voltase` (angka saja tanpa `%`).
   - `hasil_uji_pipa`: selalu isi `"OK"`.
   - `impeder_waterflow`: angka saja tanpa satuan `L/mnt`, `L/min`, atau `lpm` (contoh: `12,5`)."""