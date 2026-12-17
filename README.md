# OCR PDF Worker (Termux) dengan klien uji Google Apps Script

PDF masuk lewat Tailscale Funnel ke FastAPI di HP, tiap halaman dirender (poppler), dikirim ke 9Router lewat Tailscale, hasilnya digabung, lalu diambil klien.

## Keputusan desain

| Hal | Pilihan | Alasan |
|---|---|---|
| Alur API | Unggah → `job_id` → polling | Unggahan dan hasil tidak bergantung pada satu koneksi panjang. PDF besar dan model lambat tetap aman; tab ditutup pun hasil bisa diambil lagi (60 menit). |
| Unggahan | Body mentah `application/pdf`, ditulis ke disk per potongan | Tidak memakai multipart sehingga tidak ada salinan ganda dan PDF tidak pernah utuh di RAM. |
| Strategi vision | **Satu pass per halaman**, tabel ditulis sebagai baris `\| a \| b \|` di dalam teks | Satu panggilan per halaman, jadi separuh token dan separuh kuota model gratis dibanding dua pass. Teks penuh dan tabel berasal dari satu transkripsi yang sama, tidak bisa saling berbeda. |
| Render | `pdftoppm` per halaman, 250 DPI, grayscale, autocontrast, penajaman ringan, JPEG di bawah 1,8 MB | Hanya satu halaman di memori; PNG sementara dihapus segera. |
| Klien GAS | Browser mengunggah langsung ke Funnel | `UrlFetchApp` terbatas sekitar 60 detik dan 50 MB, dan `google.script.run` harus base64. `Code.gs` hanya menyajikan halaman dan diagnosis koneksi. |
| Konkurensi | 1 PDF sekaligus, halaman berurutan | Aman untuk RAM HP. Ubah lewat `MAX_CONCURRENT_JOBS`. |

## 1. Paket dan konfigurasi

Paket Termux: `python python-pillow poppler tailscale tmux`
Paket Python (`requirements.txt`): `fastapi uvicorn httpx>=0.27 python-dotenv Pillow`

`.env` (salinan dari `.env.example`):

| Variabel | Bawaan | Keterangan |
|---|---|---|
| `API_TOKEN` | (kosong) | Kosong = tanpa autentikasi. Isi (min. 16 karakter) untuk mewajibkan Bearer token. `setup.sh` mengisinya otomatis; hapus nilainya bila klien tidak memakai token. |
| `ROUTER_BASE_URL` | `http://100.76.249.5:20128/v1` | Endpoint 9Router. |
| `ROUTER_API_KEY` | key bawaan Anda | Key 9Router. |
| `ROUTER_MODEL` | `openrouter/nvidia/nemotron-3.5-super-vl:free` | Model bawaan; bisa diganti per permintaan. |
| `ROUTER_PROXY` | `http://127.0.0.1:1056` | Wajib pada `tailscaled` mode userspace (langkah 4). Kosongkan jika memakai aplikasi VPN Tailscale. |
| `ROUTER_TIMEOUT_S` / `ROUTER_MAX_RETRIES` | 240 / 5 | Batas tunggu per panggilan dan jumlah percobaan ulang (jeda 2, 4, 8, 16, 30 dtk; `Retry-After` dihormati). |
| `ROUTER_MAX_TOKENS` | 8000 | Batas keluaran per halaman. Jika tabel padat terpotong, muncul peringatan di hasil. |
| `DEFAULT_PROCESS_MODE` | `image_pages` | `image_pages` (render per halaman) atau `native_pdf` (PDF utuh, satu permintaan). Bisa diganti per permintaan lewat `process_mode`. |
| `NATIVE_MAX_MB` | 20 | Batas ukuran PDF untuk `native_pdf` (dimuat ke RAM sebagai base64). |
| `HOST` / `PORT` | `127.0.0.1` / `8000` | Biarkan `127.0.0.1`; Funnel yang membuka ke luar. |
| `WORK_DIR` | `work` | Folder kerja di disk proyek, juga menjadi `TMPDIR` Python (bukan `/tmp`). |
| `RENDER_DPI` | 250 | 200 sampai 300. |
| `GRAYSCALE` | true | Ubah ke false bila warna stempel/garis penting. |
| `MAX_SIDE_PX`, `MAX_IMAGE_KB` | 2600, 1800 | Batas dimensi dan ukuran gambar per halaman. |
| `MAX_UPLOAD_MB`, `MAX_PAGES` | 100, 80 | Batas PDF. |
| `MAX_CONCURRENT_JOBS`, `JOB_TTL_MIN` | 1, 60 | Antrean dan lama hasil disimpan di memori. |

## 2. Instalasi di Termux

Pasang Termux dari F-Droid atau GitHub, bukan Play Store (versi Play Store usang). Salin folder proyek ini ke HP (mis. `~/ocr-worker`), lalu:

```bash
cd ~/ocr-worker
bash scripts/setup.sh
```

Catat `API_TOKEN` yang dicetak (juga ada di `.env`). Bila `pip` gagal membangun `pydantic-core` (butuh Rust), jalankan `pkg install rust binutils` lalu ulangi `pip install -r requirements.txt` (lama), atau pakai versi pydantic murni Python: `pip install "fastapi<0.100" "pydantic<2"`. Kode ini kompatibel dengan keduanya.

## 3. Wakelock dan pengecualian baterai

1. Android: Pengaturan → Aplikasi → Termux → Baterai → **Tidak dibatasi** (Unrestricted). Nama menu berbeda tiap merek; pada beberapa merek ada juga "Mulai otomatis" atau "Jalankan di latar belakang" yang perlu diaktifkan.
2. Pada Android 12+, matikan pembunuh proses latar belakang (sekali, lewat `adb` dari PC; opsional tetapi sangat membantu):
   `adb shell "settings put global settings_enable_monitor_phantom_procs false"`
3. `scripts/start.sh` memanggil `termux-wake-lock` sendiri. Notifikasi Termux harus tetap ada (jangan di-swipe atau dimatikan).
4. Biarkan HP tercolok selama jam PKL, dan jalankan dalam `tmux` agar sesi tidak hilang: `tmux new -s ocr`.

## 4. Tailscale di Termux

Aplikasi Tailscale Android tidak bisa menjalankan `tailscale funnel`. Karena itu HP menjalankan `tailscaled` sendiri di Termux (mode userspace) sebagai satu perangkat tailnet, dan aplikasi Tailscale Android sebaiknya dimatikan agar tidak ada dua node. Mode userspace tidak punya antarmuka jaringan, jadi panggilan ke 9Router melewati proxy HTTP lokal `127.0.0.1:1056` (`ROUTER_PROXY`).

Sekali saja di admin console Tailscale (login.tailscale.com): aktifkan **MagicDNS** dan **HTTPS Certificates**, dan izinkan Funnel untuk perangkat ini (halaman akan menawarkan tombol saat `funnel` pertama dijalankan; kebijakan ACL perlu atribut `funnel`).

```bash
bash scripts/tailscale.sh        # login pertama: buka URL yang tampil, setujui perangkat
```

Skrip itu menjalankan `tailscaled`, `tailscale up --hostname=hp-ocr`, dan `tailscale funnel --bg 8000`. Hasilnya URL seperti `https://hp-ocr.<tailnet>.ts.net`. Cek jangkauan 9Router dari HP: `curl --proxy http://127.0.0.1:1056 http://100.76.249.5:20128/v1/models -H "Authorization: Bearer <ROUTER_API_KEY>"`.

Catatan: perintah `tailscale` pada versi Termux/Tailscale Anda bisa sedikit berbeda (mis. nama flag). Skrip ini belum saya jalankan di Termux sungguhan, jadi cek `tailscale funnel --help` jika ada flag yang ditolak.

## 5. Menjalankan server

```bash
bash scripts/start.sh
```

Uji lokal dari sesi Termux lain: `curl http://127.0.0.1:8000/health` harus menampilkan `"ok":true` dan `"router_ok":true`. Jika `router_ok` false, periksa `ROUTER_PROXY`, Tailscale, dan bahwa 9Router di homeserver hidup.

## 6. Deploy klien Google Apps Script

1. script.google.com → Proyek baru.
2. Ganti isi `Code.gs` dengan `gas/Code.gs`.
3. Tambah file HTML bernama persis `Index` dan tempel `gas/Index.html`. Alamat worker ada di satu baris di awal script: `var CFG = { url: 'https://hp-ocr.tailf0410b.ts.net', token: '' };`.
4. Opsional: Project Settings → centang "Show appsscript.json" lalu tempel `gas/appsscript.json`.
5. Deploy → New deployment → Web app → Execute as **Me** → pilih akses → Deploy, izinkan otorisasi, buka URL `/exec`.

Klien ini tidak mengirim token, jadi `API_TOKEN` di `.env` HP harus **kosong** (server mencatat peringatan saat start). Titik di pojok kanan atas: hijau = server dan 9Router siap; merah = ada yang bermasalah (alasannya tertulis di sebelahnya).

Tanpa token, siapa pun yang mengetahui URL Funnel bisa memakai worker (dan kuota model Anda). Nama host Funnel juga bisa muncul di catatan sertifikat publik, jadi "tidak ada yang tahu URL-nya" tidak dijamin.

## 7. Uji dengan satu PDF

1. Buka klien. Titik di pojok kanan atas harus hijau ("Terhubung").
2. Pilih mode pemrosesan (pilihan terakhir diingat browser), lalu pilih PDF dan klik **Mulai OCR**. Indikator: Mengunggah → Membaca halaman n dari N. Model yang dipakai adalah `ROUTER_MODEL` di `.env`.
3. Periksa hasil: sel tabel bisa diedit langsung; area teks lengkap juga.
4. **Salin tabel**, tempel di Excel/Google Sheets: kolom harus lurus, sel kosong tetap kosong. **Salin full PDF**: seluruh teks dengan pemisah `===== HALAMAN n / N =====`.
5. Pastikan `work/jobs/` kosong setelah selesai.

Tanpa klien, via curl:

```bash
T=<API_TOKEN>; U=https://hp-ocr.<tailnet>.ts.net
J=$(curl -s -X POST -H "Authorization: Bearer $T" -H "Content-Type: application/pdf" --data-binary @contoh.pdf "$U/v1/ocr?filename=contoh.pdf" | python -c "import sys,json;print(json.load(sys.stdin)['job_id'])")
curl -s -H "Authorization: Bearer $T" "$U/v1/ocr/$J"
```

## 8. Referensi API

| Endpoint | Auth | Fungsi |
|---|---|---|
| `GET /health` | tidak | Status server dan keterjangkauan 9Router. |
| `GET /v1/models` | ya | Daftar model aktif dari 9Router. |
| `POST /v1/ocr?filename=&model=&process_mode=` | ya | Body mentah PDF. Balas `202 {job_id}`. `model` dan `process_mode` opsional; mode tidak valid dijawab 400. |
| `GET /v1/ocr/{id}` | ya | `status` (queued/running/done/error/cancelled), `page`, `total`, dan `result` saat selesai. |
| `DELETE /v1/ocr/{id}` | ya | Batalkan dan hapus. |

`result`: `full_text`, `table_rows` (sel kosong dipertahankan, lebar seragam), `table_tsv`, `has_table`, `pages[]` (teks per halaman), `failed_pages`.

Aturan gabungan tabel: baris awal halaman lanjutan yang sama persis dengan baris awal tabel (header yang diulang) dibuang; semua baris dipadatkan ke lebar kolom terbesar. Semua baris `|` dari seluruh halaman dianggap satu tabel bersambung.

## 9. Pemecahan masalah

| Gejala | Penyebab dan solusi |
|---|---|
| Klien: "Tidak bisa menjangkau server" | HP mati/tidur, server tidak jalan, Funnel mati (`tailscale funnel status`), URL salah. Tombol Tes koneksi menjalankan diagnosis dari sisi Google. |
| 401 | Token klien beda dengan `API_TOKEN`. |
| `router_ok: false` | `ROUTER_PROXY` kosong pada mode userspace, 9Router mati, atau IP/port salah. |
| 404 dari 9Router | Nama model salah; pakai **Muat daftar**. |
| Halaman gagal, 429/502/503 | Percobaan ulang otomatis; jika tetap gagal halaman ditandai `[HALAMAN_GAGAL]`, dan 3 kegagalan berturut-turut menghentikan job. Coba model lain atau ulangi nanti. |
| Job lama dan gagal dengan "HTTP 200 tetapi isi jawaban kosong" | Model tidak menulis jawaban (biasanya thinking memakan jatah token). Pesan error memuat `finish_reason`, token keluar, dan cuplikan thinking. Coba naikkan `ROUTER_MAX_TOKENS`. Jawaban kosong tidak diulang otomatis. Log `9Router OK ... isi=N huruf` di tmux menunjukkan hasil tiap panggilan. |
| Peringatan "terpotong batas token" | Naikkan `ROUTER_MAX_TOKENS`. |
| Server mati saat layar padam | Ulangi langkah 3 (baterai tidak dibatasi, wakelock, phantom process). |
| `pdftoppm` tidak ditemukan | `pkg install poppler`. |

## 10. Batasan yang perlu diketahui

- Job disimpan di memori. Jika server dimulai ulang, job berjalan hilang dan harus diunggah lagi.
- Tidak ada pembatasan ukuran halaman PDF (poster A0 pada 250 DPI akan sangat besar). Dokumen kantor/scan A4 tidak bermasalah. Jika perlu, ganti `-r` dengan `-scale-to` di `app/pdf.py`.
- Akurasi akhir bergantung pada model. Aturan anti-halusinasi ada di `app/prompts.py`, tetapi model gratis tetap bisa keliru; angka penting perlu diperiksa ulang pada sampel nyata Anda.
- `.env.example` memuat key 9Router bawaan Anda. Jangan unggah `.env` atau folder ini ke repositori publik; ganti key jika sempat bocor.

## 11. Tes

```bash
python -m pytest -q tests                     # parser dan penggabung tabel
python tests/mock_router.py &                 # 9Router palsu (port 20128)
ROUTER_BASE_URL=http://127.0.0.1:20128/v1 python -m app &
python tests/e2e.py contoh.pdf http://127.0.0.1:8000 <API_TOKEN>
```
