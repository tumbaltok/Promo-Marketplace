# 🛒 Promo Marketplace Indonesia — Scraper & Discord Notifier

Pemantau promo otomatis **paling murah dan terpercaya (anti-scam)** lintas **6 marketplace & ritel resmi Indonesia** (area **Surabaya / Jawa Timur**) dengan notifikasi langsung ke **Discord Webhook**.

> Dibangun di atas fondasi **[omkarcloud/tokopedia-scraper](https://github.com/omkarcloud/tokopedia-scraper)** (API scraper Tokopedia tanpa browser/proxy) yang diperluas dengan modul multi-marketplace, validasi varian anti-clickbait, filter reputasi penjual, dan pengirim Discord Rich Embed.

---

## ✨ Fitur Utama

- **Multi-Marketplace Indonesia (6 Sumber):** Memantau **Alfagift**, **Klik Indomaret**, **Tokopedia**, **Blibli**, **Lazada**, dan **Shopee Flash Sale** dalam satu kali pemindaian.
- **Filter Anti-Scam Ketat:**
  - Memprioritaskan toko resmi (**Alfagift Resmi**, **Klik Indomaret Resmi**, **Official Store / Mall**, **LazMall**, **Shopee Mall / Supermarket**) dan seller bereputasi tinggi (**Power Shop / Star Seller**, rating ≥ 4.7, terjual ≥ 10).
  - Menolak otomatis toko baru/tidak terverifikasi, produk *preorder*, produk *blacklist*, stok habis, serta judul jebakan (`[BACA DESKRIPSI]`, `repack`, `random`, `benih`, `dus/karton`).
  - Memeriksa batas harga wajar minimum (`min_price`) dan rentang berat produk (`min_weight_grams`–`max_weight_grams`).
- **Anti-Clickbait Multi-Varian:** Memverifikasi detail SKU varian anak di Tokopedia (`products_details`) agar produk dengan judul campuran (misalnya `"1 Liter & 2 Liter"` atau `"Hijau Kuning"`) hanya mengambil harga dari varian yang benar-benar sesuai target.
- **Perhitungan Diskon Akurat:** Menghitung otomatis persentase hemat dari harga coret jika marketplace tidak menyertakan label persentase diskon.
- **Discord Webhook + Anti-Spam:** Mengirim notifikasi rapi (*Rich Embed* berisi harga promo, harga asli, persentase diskon, skor anti-scam, kota toko, gambar, dan link produk) serta menyimpan histori di `data/seen_promos.json` agar tidak mengirim spam item & harga yang sama dalam 12 jam (kecuali harga turun lebih murah).

---

## 🏪 Marketplace yang Didukung

| Platform | Cakupan & Lokasi | Metode Scraping | Kriteria Kepercayaan |
| :--- | :--- | :--- | :--- |
| **Alfagift** | Produk ritel Alfamart area **Surabaya** (`-7.2575, 112.7521`) | API resmi Alfagift (`curl_cffi`) | Resmi Alfamart (`isAlfaProduct`) |
| **Klik Indomaret** | Katalog cabang **Surabaya / Gresik** (`Genteng` / `TSGK`) | API resmi Klik Indomaret (`curl_cffi`) | Resmi Indomaret (`selling`, non-blacklist) |
| **Tokopedia** | Pencarian + detail varian area **Surabaya / Jawa Timur** | GraphQL internal (`tokopedia.api`) | Official Store (`mall`) & `power_shop` (≥ 4.7, terjual ≥ 10) |
| **Blibli** | Pencarian area **Jawa Timur** | Headless Chrome (Playwright) | `official` & seller ber-badge/rating tinggi (bukan seller baru) |
| **Lazada** | Pencarian area **Jawa Timur** (`location=A-ID-4`) | Headless Chrome (Playwright) | `LazMall` atau seller ber-rating ≥ 4.7, ulasan ≥ 10, terjual ≥ 10 |
| **Shopee** | Sesi **Shopee Flash Sale** + cek `shop_location` halaman produk | API Flash Sale & PDP (`curl_cffi`) | Shopee Mall / Supermarket / Star Seller |

> **Catatan Teknis:**
> - **Blibli & Lazada** membutuhkan browser **Google Chrome** terpasang di komputer (dijalankan otomatis dalam mode *headless* oleh Playwright).
> - **Shopee** saat ini mengunci endpoint pencarian *keyword* di balik *login gate* (`error 90309999`), sehingga integrasi Shopee difokuskan pada pemantauan **Flash Sale** tanpa login.

---

## 🚀 Instalasi & Konfigurasi

### 1. Clone Repositori & Buat Virtual Environment
```powershell
git clone https://github.com/tumbaltok/Promo-Marketplace.git
cd Promo-Marketplace
apt install python3-venv -y
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
```

### 2. Atur Discord Webhook
Salin file contoh [.env.example](.env.example) menjadi `.env`:
```powershell
Copy-Item .env.example .env
```
Lalu buka `.env` dan isi URL Discord Webhook Anda:
```env
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/ID_WEBHOOK/TOKEN_WEBHOOK
```

---

## ▶️ Cara Menjalankan

| Kebutuhan | Perintah |
| :--- | :--- |
| **Uji koneksi Discord Webhook** | `.\.venv\Scripts\python.exe promo_cli.py --test-webhook` |
| **Cek promo & harga termurah (tanpa kirim Discord)** | `.\.venv\Scripts\python.exe promo_cli.py --once --dry-run --show-all` |
| **Scan 1x & kirim promo cocok ke Discord** | `.\.venv\Scripts\python.exe promo_cli.py --once` |
| **Pantau otomatis setiap 30 menit** | `.\.venv\Scripts\python.exe promo_cli.py --watch --interval 30` |
| **Jalankan cepat di Windows** | Klik dua kali atau jalankan `run_promo_monitor.bat` |

---

## ⚙️ Pengaturan Produk & Filter ([promo_config.json](promo_config.json))

Target produk bawaan sudah dikonfigurasi untuk area **Surabaya / Jawa Timur**:

- **Minyak Goreng SunCo / Sanco 2L:** `min_price: 18000`, `max_price: 40000`, berat `1700g–2600g`
- **Gula Pasir Gulaku 1 kg:** `min_price: 9500`, `max_price: 17000`, berat `850g–1300g`
- **Gula Pasir Rose Brand Hijau 1 kg:** `min_price: 9500`, `max_price: 17000`, berat `850g–1300g` (menolak varian kuning)

Anda dapat mengubah daftar produk, batas harga (`max_price`), wajib diskon (`require_discount`), atau mengaktifkan/menonaktifkan marketplace tertentu (`"enabled": true/false`) langsung di [promo_config.json](promo_config.json).

---

## 🧪 Menjalankan Pengujian (Tests)

Jalankan seluruh *automated test* (unit test filter anti-scam, varian, deduplikasi, Discord embed, serta test parser Tokopedia):
```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

---

## 📁 Struktur Proyek

```text
Promo Marketplace/
├── promo_cli.py              # CLI utama untuk scan, watch, dry-run, dan test webhook
├── promo_config.json         # Konfigurasi target produk, batas harga, dan sumber marketplace
├── .env.example              # Template variabel DISCORD_WEBHOOK_URL
├── run_promo_monitor.bat     # Shortcut runner untuk Windows / Task Scheduler
├── promo_monitor/
│   ├── browser.py            # Sesi Chrome Playwright bersama untuk Blibli & Lazada
│   ├── discord_notifier.py   # Pengirim Discord Rich Embed + retry rate-limit
│   ├── filters.py            # Filter anti-scam, varian, lokasi, berat, dan sorting
│   ├── models.py             # Dataclass ProductRule, TrustPolicy, PromoCandidate
│   ├── runner.py             # Orkestrator scan_once dan watch_loop
│   ├── state.py              # Deduplikasi notifikasi (data/seen_promos.json)
│   ├── test_promo_monitor.py # Unit test untuk filter dan seluruh adapter marketplace
│   └── sources/              # Adapter: alfagift, klikindomaret, tokopedia, blibli, lazada, shopee
├── tokopedia/                # Core Tokopedia GraphQL scraper (dari omkarcloud/tokopedia-scraper)
└── run.py                    # Server REST API lokal Tokopedia bawaan (opsional, port 8000)
```

---

## 📜 Lisensi & Kredit

- Basis scraper Tokopedia mengacu pada **[omkarcloud/tokopedia-scraper](https://github.com/omkarcloud/tokopedia-scraper)** ([LICENSE](LICENSE) — MIT).
- Gunakan secara bijak dengan interval pemindaian wajar untuk keperluan pemantauan promo pribadi.
