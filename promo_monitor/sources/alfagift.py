"""Alfagift (Alfamart official online store) source adapter."""
import logging
import random
from typing import Dict, List, Optional

from curl_cffi import requests

from promo_monitor.filters import compute_discount_percent, matches_rule_text, sort_candidates
from promo_monitor.models import PromoCandidate, ProductRule, TrustPolicy
from promo_monitor.sources.common import finalize_candidate, slugify, to_int_price

LOGGER = logging.getLogger(__name__)

ALFAGIFT_SEARCH_URL = "https://webcommerce-gw.alfagift.id/v1/products/search"
ALFAGIFT_HEADERS = {
    "accept": "application/json",
    "accept-language": "id",
    "devicemodel": "chrome",
    "devicetype": "Web",
    "fingerprint": "hNvsXdRTVhrqH5gGgHkI8OnvtKOGC8E/vIk1u9NwkKyV1i1yorHlQQr52UMqtait",
    "latitude": "-7.2575",
    "longitude": "112.7521",
    "Referer": "https://alfagift.id/",
}


def _alfagift_image_url(item: dict) -> Optional[str]:
    for group in item.get("productImageModel") or []:
        urls = group.get("url") or []
        if urls:
            return urls[0]
    return None


class AlfagiftSource:
    """Official Alfamart online retail API search for Surabaya coordinates."""

    def __init__(self, latitude: str = "-7.2575", longitude: str = "112.7521", city_label: str = "Surabaya"):
        self.latitude = str(latitude)
        self.longitude = str(longitude)
        self.city_label = city_label

    def search_rule(self, rule: ProductRule, policy: TrustPolicy, allowed_cities: set) -> List[PromoCandidate]:
        seen: Dict[str, PromoCandidate] = {}
        headers = {
            **ALFAGIFT_HEADERS,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "trxid": str(random.randint(1000000000, 9999999999)),
        }
        for query in rule.alfagift_queries:
            try:
                resp = requests.get(
                    ALFAGIFT_SEARCH_URL,
                    params={"keyword": query, "limit": 30, "start": 0},
                    headers=headers,
                    impersonate="chrome",
                    timeout=15,
                )
                resp.raise_for_status()
                products = (resp.json() or {}).get("products") or []
            except Exception as exc:
                LOGGER.warning("Alfagift search failed for %r: %s", query, exc)
                continue

            for item in products:
                cand = self._parse_item(item, rule, policy, allowed_cities)
                if cand and cand.dedup_key not in seen:
                    seen[cand.dedup_key] = cand

        return sort_candidates(list(seen.values()))

    def _parse_item(
        self, item: dict, rule: ProductRule, policy: TrustPolicy, allowed_cities: set
    ) -> Optional[PromoCandidate]:
        if not item.get("isAlfaProduct") or not item.get("productStockAvailability"):
            return None

        title = (item.get("productName") or "").strip()
        matched, _, reason = matches_rule_text(title, rule)
        if not matched:
            LOGGER.debug("Alfagift rejected %r: %s", title, reason)
            return None

        price = to_int_price(item.get("finalPrice") or item.get("productSpecialPrice") or item.get("productAlfagiftPrice"))
        if not price:
            return None

        raw_orig = to_int_price(item.get("productAlfagiftPrice"))
        orig = raw_orig if raw_orig and raw_orig > price else None
        disc_pct = compute_discount_percent(
            price, orig, item.get("productAlfagiftBestPriceDiscountPercent") or item.get("productAlfagiftDiscountPercent")
        )
        campaign = "Special Price Alfagift" if (item.get("setAlfagiftSpecialPrice") and orig) else None

        product_id = str(item.get("productId") or "")
        if not product_id:
            return None

        cand = PromoCandidate(
            source="alfagift",
            rule_id=rule.id,
            rule_name=rule.name,
            product_id=product_id,
            title=title,
            price=price,
            original_price=orig,
            discount_percent=disc_pct,
            campaign_name=campaign,
            url=f"https://alfagift.id/p/{slugify(title)}-{product_id}",
            image_url=_alfagift_image_url(item),
            shop_name="Alfagift Resmi (Alfamart)",
            shop_tier="alfamart_official",
            shop_city=self.city_label,
            rating=5.0,
            stock=1,
            weight_grams=to_int_price(item.get("weight")),
            is_promo=disc_pct > 0,
            matches_target_price=price <= rule.max_price,
            deep_verified=True,
        )
        return finalize_candidate(cand, rule, policy, allowed_cities)
