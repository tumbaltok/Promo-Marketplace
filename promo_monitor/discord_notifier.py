"""Discord Webhook formatter and sender with rate-limit retry handling."""
import time
from typing import List, Optional

import requests

from promo_monitor.models import PromoCandidate

TIER_LABELS = {
    "alfamart_official": "Alfagift Resmi (Alfamart)",
    "indomaret_official": "Klik Indomaret Resmi",
    "mall": "Official Store / Mall",
    "power_shop": "Seller Terverifikasi (Star / Power Shop)",
    "regular": "Toko Terverifikasi",
}

COLOR_PROMO = 0x16A34A      # Green for verified promo deals
COLOR_INFO = 0x2563EB       # Blue for target price without slash discount


def format_idr(amount: int) -> str:
    return "Rp " + f"{amount:,}".replace(",", ".")


def build_embed(candidate: PromoCandidate) -> dict:
    """Create a rich Discord embed summarizing price, discount, and anti-scam verification."""
    badge = "🔥 PROMO" if candidate.is_promo else "✅ HARGA TARGET"
    title_text = f"[{badge}] {candidate.title}"
    if candidate.variant_label:
        title_text = f"{title_text} ({candidate.variant_label})"

    price_lines = [f"**{format_idr(candidate.price)}**"]
    if candidate.original_price and candidate.original_price > candidate.price:
        saved = candidate.original_price - candidate.price
        pct_text = f"-{candidate.discount_percent:g}%" if candidate.discount_percent > 0 else ""
        price_lines.append(f"~~{format_idr(candidate.original_price)}~~ {pct_text} (Hemat {format_idr(saved)})".strip())
    if candidate.campaign_name:
        price_lines.append(f"🏷️ Campaign: **{candidate.campaign_name}**")

    tier_label = TIER_LABELS.get(candidate.shop_tier, candidate.shop_tier)
    rating_text = f"⭐ {candidate.rating:.1f}" if candidate.rating else "⭐ -"
    sold_text = f"Terjual {candidate.sold_count}+" if candidate.sold_count else "Stok Resmi"

    fields = [
        {"name": "Produk Target", "value": candidate.rule_name, "inline": True},
        {"name": "Harga", "value": "\n".join(price_lines), "inline": True},
        {"name": "Sumber & Kepercayaan", "value": f"{tier_label}\nSkor Anti-Scam: **{candidate.trust_score}/100**", "inline": False},
        {"name": "Toko & Lokasi", "value": f"{candidate.shop_name} • 📍 {candidate.shop_city}\n{rating_text} | {sold_text}", "inline": False},
    ]

    if candidate.trust_reasons:
        fields.append({"name": "Lolos Verifikasi", "value": " • ".join(candidate.trust_reasons), "inline": False})

    embed = {
        "title": title_text[:256],
        "url": candidate.url,
        "color": COLOR_PROMO if candidate.is_promo else COLOR_INFO,
        "fields": fields,
        "footer": {"text": f"Promo Marketplace Monitor • {candidate.source.capitalize()}"},
    }
    if candidate.image_url:
        embed["thumbnail"] = {"url": candidate.image_url}
    return embed


class DiscordWebhookNotifier:
    """Sends Discord Webhook embeds in batches of up to 10 with 429 retry support."""

    def __init__(self, webhook_url: str, username: str = "Promo Sembako Bot"):
        self.webhook_url = (webhook_url or "").strip()
        self.username = username

    def _post_payload(self, payload: dict) -> None:
        if not self.webhook_url:
            raise ValueError("DISCORD_WEBHOOK_URL is not configured.")

        for attempt in range(3):
            resp = requests.post(self.webhook_url, json=payload, timeout=15)
            if resp.status_code in (200, 204):
                return
            if resp.status_code == 429 and attempt < 2:
                retry_after = float((resp.json() or {}).get("retry_after", 2.0))
                time.sleep(min(retry_after, 10.0) + 0.2)
                continue
            raise RuntimeError(f"Discord webhook failed ({resp.status_code}): {resp.text[:300]}")

    def send_test(self) -> None:
        self._post_payload({
            "username": self.username,
            "content": "✅ **Koneksi Discord Webhook berhasil!** Bot pemantau promo Surabaya/Jawa Timur siap berjalan.",
        })

    def send_candidates(self, candidates: List[PromoCandidate], header: Optional[str] = None) -> int:
        if not candidates:
            return 0
        embeds = [build_embed(c) for c in candidates]
        sent = 0
        for start in range(0, len(embeds), 10):
            chunk = embeds[start:start + 10]
            payload = {"username": self.username, "embeds": chunk}
            if start == 0 and header:
                payload["content"] = header
            self._post_payload(payload)
            sent += len(chunk)
        return sent
