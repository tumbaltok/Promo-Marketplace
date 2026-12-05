# Promo Sembako Monitor — Semua Marketplace Indonesia (Surabaya / Jawa Timur)

Dikembangkan di atas repositori **[omkarcloud/tokopedia-scraper](https://github.com/omkarcloud/tokopedia-scraper)** dan diperluas menjadi pemantau promo multi-marketplace Indonesia lengkap dengan filter anti-scam serta notifikasi **Discord Webhook**.

## Platform yang Dipantau
1. **Alfagift (Alfamart Resmi)** — API pencarian resmi area Surabaya (`-7.2575, 112.7521`).
2. **Klik Indomaret Resmi** — API katalog resmi cabang Surabaya/Gresik (`Genteng` / `TSGK`).
3. **Tokopedia** — Search + verifikasi detail varian (`products_details`) untuk Official Store (`mall`) & Power Shop (`rating >= 4.7`) di Surabaya / Jawa Timur.
4. **Blibli** — Pencarian Jawa Timur via headless Chrome (Playwright), memverifikasi `official`, badge seller (`Diamond`/`Gold`/`Silver`), rating, terjual, dan non-preorder.
5. **Lazada Indonesia (`lazada.co.id`)** — Pencarian Jawa Timur (`location=A-ID-4`) via headless Chrome, memverifikasi LazMall (`lazMall`) atau seller ber-rating tinggi & terjual `>= 10`.
6. **Shopee Indonesia (`shopee.co.id`)** — Pemantauan sesi **Shopee Flash Sale** (`get_all_sessions` + `flash_sale_get_items`) untuk Shopee Mall / Supermarket / Star Seller, lengkap dengan pengecekan `shop_location` dari halaman produk. *(Catatan: endpoint pencarian keyword Shopee saat ini diblokir login gate `90309999`, sehingga Shopee difokuskan pada Flash Sale resmi tanpa login).*

## Cara Pakai

1. **Siapkan Discord Webhook URL:**
   ```powershell
   Copy-Item .env.example .env
   ```
   Lalu isi `DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...` di `.env`.

2. **Uji koneksi Discord Webhook:**
   ```powershell
   .\.venv\Scripts\python.exe promo_cli.py --test-webhook
   ```

3. **Cek harga & promo sekarang di semua marketplace (tanpa kirim Discord):**
   ```powershell
   .\.venv\Scripts\python.exe promo_cli.py --once --dry-run --show-all
   ```

4. **Jalankan 1x & kirim promo yang cocok ke Discord:**
   ```powershell
   .\.venv\Scripts\python.exe promo_cli.py --once
   ```

5. **Pantau otomatis berkala (misal setiap 30 menit):**
   ```powershell
   .\.venv\Scripts\python.exe promo_cli.py --watch --interval 30
   ```

## Pengaturan Produk & Platform (`promo_config.json`)
- Anda dapat mengaktifkan/menonaktifkan tiap marketplace di bagian `"sources"`.
- Target bawaan:
  - **Minyak Goreng SunCo / Sanco 2L:** `max_price: 40000` (Rp40.000)
  - **Gula Pasir Gulaku 1 kg:** `max_price: 17000`
  - **Gula Pasir Rose Brand Hijau 1 kg:** `max_price: 17000` (menolak varian kuning)
