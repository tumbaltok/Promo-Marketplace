"""Configuration loader, multi-source monitor runner, and CLI reporting."""
import json
import logging
import os
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from promo_monitor.browser import PlaywrightSession
from promo_monitor.discord_notifier import DiscordWebhookNotifier, format_idr
from promo_monitor.filters import sort_candidates
from promo_monitor.models import PromoCandidate, ProductRule, TrustPolicy
from promo_monitor.sources import (
    AlfagiftSource,
    BlibliSource,
    KlikIndomaretSource,
    LazadaSource,
    ShopeeSource,
    TokopediaSource,
    build_allowed_cities,
)
from promo_monitor.state import NotificationState

LOGGER = logging.getLogger(__name__)


def load_dotenv(env_path: str = ".env") -> None:
    """Populate os.environ from a local .env file without overwriting existing vars."""
    path = Path(env_path)
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def load_config(config_path: str = "promo_config.json") -> dict:
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")
    return json.loads(path.read_text(encoding="utf-8"))


def parse_rules(raw_config: dict) -> List[ProductRule]:
    rules = []
    for item in raw_config.get("products", []):
        rules.append(
            ProductRule(
                id=item["id"],
                name=item["name"],
                tokopedia_queries=item.get("tokopedia_queries", []),
                alfagift_queries=item.get("alfagift_queries", []),
                blibli_queries=item.get("blibli_queries", []),
                lazada_queries=item.get("lazada_queries", []),
                indomaret_categories=item.get("indomaret_categories", []),
                max_price=int(item["max_price"]),
                min_price=int(item.get("min_price", 0)),
                require_any_groups=item.get("require_any_groups", []),
                exclude_keywords=item.get("exclude_keywords", []),
                variant_include=item.get("variant_include", []),
                variant_exclude=item.get("variant_exclude", []),
                min_weight_grams=item.get("min_weight_grams"),
                max_weight_grams=item.get("max_weight_grams"),
                require_discount=bool(item.get("require_discount", False)),
                min_discount_percent=float(item.get("min_discount_percent", 0.0)),
            )
        )
    return rules


def parse_trust_policy(raw_config: dict) -> TrustPolicy:
    tp = raw_config.get("trust_policy", {})
    return TrustPolicy(
        allowed_locations=tp.get("allowed_locations", ["Surabaya", "Jawa Timur"]),
        trusted_tiers=tp.get(
            "trusted_tiers",
            ["alfamart_official", "indomaret_official", "mall", "power_shop"],
        ),
        allow_regular_shops=bool(tp.get("allow_regular_shops", False)),
        min_power_rating=float(tp.get("min_power_rating", 4.7)),
        min_power_sold=int(tp.get("min_power_sold", 10)),
        min_regular_rating=float(tp.get("min_regular_rating", 4.8)),
        min_regular_sold=int(tp.get("min_regular_sold", 100)),
        reject_preorder=bool(tp.get("reject_preorder", True)),
        verify_top_n_details=int(tp.get("verify_top_n_details", 8)),
    )


def _qualifies_for_alert(cand: PromoCandidate, rule: ProductRule) -> bool:
    if cand.price > rule.max_price:
        return False
    if rule.require_discount and not cand.is_promo:
        return False
    if rule.min_discount_percent > 0 and cand.discount_percent < rule.min_discount_percent:
        return False
    return True


def _build_sources(raw_config: dict, policy: TrustPolicy, browser_session: PlaywrightSession) -> List[Tuple[str, object]]:
    sources_cfg = raw_config.get("sources", {})
    sources: List[Tuple[str, object]] = []

    if sources_cfg.get("alfagift", {}).get("enabled", True):
        alfa = sources_cfg.get("alfagift", {})
        sources.append((
            "alfagift",
            AlfagiftSource(
                latitude=str(alfa.get("latitude", "-7.2575")),
                longitude=str(alfa.get("longitude", "112.7521")),
                city_label=str(alfa.get("city_label", "Surabaya")),
            ),
        ))

    if sources_cfg.get("klikindomaret", {}).get("enabled", True):
        idm = sources_cfg.get("klikindomaret", {})
        sources.append((
            "klikindomaret",
            KlikIndomaretSource(
                store_code=str(idm.get("store_code", "TSGK")),
                district_id=str(idm.get("district_id", "141500113")),
                latitude=str(idm.get("latitude", "-7.2575")),
                longitude=str(idm.get("longitude", "112.7521")),
                city_label=str(idm.get("city_label", "Surabaya")),
                kecamatan=str(idm.get("kecamatan", "Genteng")),
            ),
        ))

    if sources_cfg.get("tokopedia", {}).get("enabled", True):
        sources.append(("tokopedia", TokopediaSource(location_names=policy.allowed_locations)))

    if sources_cfg.get("blibli", {}).get("enabled", True):
        bli = sources_cfg.get("blibli", {})
        sources.append(("blibli", BlibliSource(browser_session, location_label=str(bli.get("location_label", "Jawa Timur")))))

    if sources_cfg.get("lazada", {}).get("enabled", True):
        lzd = sources_cfg.get("lazada", {})
        sources.append(("lazada", LazadaSource(browser_session, location_code=str(lzd.get("location_code", "A-ID-4")))))

    if sources_cfg.get("shopee", {}).get("enabled", True):
        shp = sources_cfg.get("shopee", {})
        sources.append((
            "shopee",
            ShopeeSource(
                max_sessions=int(shp.get("max_sessions", 2)),
                max_pages_per_session=int(shp.get("max_pages_per_session", 4)),
                allow_unknown_location=bool(shp.get("allow_unknown_location", True)),
            ),
        ))

    return sources


def scan_once(
    raw_config: dict,
    dry_run: bool = False,
    show_all: bool = False,
    state: Optional[NotificationState] = None,
) -> Tuple[Dict[str, List[PromoCandidate]], List[PromoCandidate]]:
    """Run one scrape cycle across all enabled marketplaces and optionally send Discord alerts."""
    rules = parse_rules(raw_config)
    policy = parse_trust_policy(raw_config)
    allowed_cities = build_allowed_cities(policy)

    max_alerts_per_rule = int(raw_config.get("max_alerts_per_rule", 3))
    cooldown_hours = float(raw_config.get("cooldown_hours", 12.0))
    state = state or NotificationState(
        path=raw_config.get("state_file", "data/seen_promos.json"),
        cooldown_hours=cooldown_hours,
    )

    all_by_rule: Dict[str, List[PromoCandidate]] = {}
    alerts_to_send: List[PromoCandidate] = []
    source_names: List[str] = []

    with PlaywrightSession() as browser_session:
        sources = _build_sources(raw_config, policy, browser_session)
        source_names = [name for name, _ in sources]

        for rule in rules:
            combined: List[PromoCandidate] = []
            for src_name, src in sources:
                try:
                    combined.extend(src.search_rule(rule, policy, allowed_cities))
                except Exception as exc:
                    LOGGER.warning("Source %s error for %s: %s", src_name, rule.id, exc)

            ordered = sort_candidates(combined)
            all_by_rule[rule.id] = ordered

            qualified = [c for c in ordered if _qualifies_for_alert(c, rule)]
            picked = 0
            for cand in qualified:
                if picked >= max_alerts_per_rule:
                    break
                if dry_run or state.should_notify(cand):
                    alerts_to_send.append(cand)
                    picked += 1

    print_scan_summary(rules, all_by_rule, alerts_to_send, source_names=source_names, show_all=show_all)

    if not dry_run and alerts_to_send:
        webhook_url = os.environ.get("DISCORD_WEBHOOK_URL") or raw_config.get("discord_webhook_url", "")
        notifier = DiscordWebhookNotifier(
            webhook_url=webhook_url,
            username=raw_config.get("discord_username", "Promo Sembako Bot"),
        )
        sent = notifier.send_candidates(
            alerts_to_send,
            header=f"🛒 **Ditemukan {len(alerts_to_send)} Promo Terpercaya Area Surabaya/Jatim!**",
        )
        for cand in alerts_to_send:
            state.mark_notified(cand)
        state.save()
        print(f"\n[Discord] Berhasil mengirim {sent} notifikasi promo ke webhook.")

    return all_by_rule, alerts_to_send


def print_scan_summary(
    rules: List[ProductRule],
    all_by_rule: Dict[str, List[PromoCandidate]],
    alerts_to_send: List[PromoCandidate],
    source_names: Optional[List[str]] = None,
    show_all: bool = False,
) -> None:
    print("\n=== HASIL PEMINDAIAN PROMO TERPERCAYA (SURABAYA / JAWA TIMUR) ===")
    if source_names:
        print("Platform dipindai:", ", ".join(s.upper() for s in source_names))
    for rule in rules:
        items = all_by_rule.get(rule.id, [])
        print(f"\n[{rule.name}] (Batas Target: <= {format_idr(rule.max_price)} | Terkumpul: {len(items)})")
        if not items:
            print("  - Belum ditemukan produk terpercaya yang cocok.")
            continue
        display_limit = 8 if show_all else 3
        for c in items[:display_limit]:
            status = "PROMO COCOK" if _qualifies_for_alert(c, rule) else "DI ATAS TARGET"
            disc = f" (-{c.discount_percent:g}% dari {format_idr(c.original_price)})" if c.original_price else ""
            var = f" [{c.variant_label}]" if c.variant_label else ""
            city_txt = c.shop_city or "Cek Lokasi"
            print(
                f"  * [{status}] {format_idr(c.price)}{disc} | {c.source.upper()} ({c.shop_tier}) "
                f"| {c.shop_name} ({city_txt}) | {c.title}{var}"
            )
            print(f"    Link: {c.url}")
    print(f"\nTotal kandidat siap kirim notifikasi: {len(alerts_to_send)}")


def watch_loop(raw_config: dict, interval_minutes: float, dry_run: bool = False, show_all: bool = False) -> None:
    """Continuously poll marketplaces on a fixed interval until interrupted."""
    interval_seconds = max(60.0, interval_minutes * 60.0)
    print(f"Memulai pemantauan otomatis setiap {interval_minutes:g} menit. Tekan Ctrl+C untuk berhenti.")
    while True:
        try:
            scan_once(raw_config, dry_run=dry_run, show_all=show_all)
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            LOGGER.exception("Scan cycle error: %s", exc)
        time.sleep(interval_seconds)
