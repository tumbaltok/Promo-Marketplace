"""CLI entrypoint for scraping marketplace promos and notifying Discord."""
import argparse
import logging
import os
import sys

from promo_monitor.discord_notifier import DiscordWebhookNotifier
from promo_monitor.runner import load_config, load_dotenv, scan_once, watch_loop


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Monitor promo termurah & terpercaya (Tokopedia + Alfagift) lalu kirim ke Discord Webhook."
    )
    parser.add_argument("--config", default="promo_config.json", help="Path ke file konfigurasi JSON.")
    parser.add_argument("--env", default=".env", help="Path ke file .env (untuk DISCORD_WEBHOOK_URL).")
    parser.add_argument("--once", action="store_true", help="Jalankan scan 1 kali lalu keluar.")
    parser.add_argument("--watch", action="store_true", help="Jalankan terus menerus secara terjadwal.")
    parser.add_argument("--interval", type=float, default=30.0, help="Interval pengecekan dalam menit (default: 30).")
    parser.add_argument("--dry-run", action="store_true", help="Tampilkan hasil di terminal tanpa mengirim ke Discord.")
    parser.add_argument("--show-all", action="store_true", help="Tampilkan juga produk termurah meski di atas target harga.")
    parser.add_argument("--test-webhook", action="store_true", help="Kirim pesan uji coba ke Discord Webhook.")
    parser.add_argument("--verbose", action="store_true", help="Tampilkan log debug detail.")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    load_dotenv(args.env)
    raw_config = load_config(args.config)

    if args.test_webhook:
        webhook_url = os.environ.get("DISCORD_WEBHOOK_URL") or raw_config.get("discord_webhook_url", "")
        notifier = DiscordWebhookNotifier(
            webhook_url=webhook_url,
            username=raw_config.get("discord_username", "Promo Sembako Bot"),
        )
        notifier.send_test()
        print("Pesan uji coba berhasil dikirim ke Discord Webhook!")
        return 0

    if args.watch:
        try:
            watch_loop(raw_config, interval_minutes=args.interval, dry_run=args.dry_run, show_all=args.show_all)
        except KeyboardInterrupt:
            print("\nPemantauan dihentikan.")
        return 0

    scan_once(raw_config, dry_run=args.dry_run, show_all=args.show_all)
    return 0


if __name__ == "__main__":
    sys.exit(main())
