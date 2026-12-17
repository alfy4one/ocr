/**
 * Klien uji OCR PDF (Google Apps Script web app).
 *
 * Unggahan PDF dan polling hasil dilakukan LANGSUNG dari browser ke Tailscale Funnel
 * (fetch/XHR + CORS di server). Jalur UrlFetchApp sengaja tidak dipakai untuk itu karena:
 *  - satu panggilan UrlFetchApp dibatasi sekitar 60 detik dan 50 MB;
 *  - mengirim PDF lewat google.script.run berarti base64 (+33%) dan batas ukuran argumen.
 * Fungsi di sini hanya melayani halaman dan diagnosis koneksi dari sisi Google.
 */

function doGet() {
  return HtmlService.createHtmlOutputFromFile('Index')
    .setTitle('OCR PDF')
    .addMetaTag('viewport', 'width=device-width, initial-scale=1');
}

/**
 * Dipanggil UI saat browser gagal menjangkau server, untuk membedakan
 * "server mati" dari "browser memblokir permintaan".
 */
function healthCheck(baseUrl) {
  var base = String(baseUrl || '').replace(/\/+$/, '');
  if (!/^https:\/\/[a-z0-9.-]+\.ts\.net(:\d+)?$/i.test(base)) {
    return { ok: false, error: 'URL harus berbentuk https://nama-perangkat.tailnet.ts.net' };
  }
  try {
    var res = UrlFetchApp.fetch(base + '/health', {
      muteHttpExceptions: true,
      followRedirects: true
    });
    return { ok: res.getResponseCode() === 200, code: res.getResponseCode(), body: res.getContentText().slice(0, 300) };
  } catch (e) {
    return { ok: false, error: String(e.message || e) };
  }
}
