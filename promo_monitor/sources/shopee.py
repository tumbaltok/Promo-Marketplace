"""Shopee Indonesia (shopee.co.id) Flash Sale monitor with PDP location verification."""
import logging
import re
from typing import Dict, List, Optional

from curl_cffi import requests

from promo_monitor.filters import compute_discount_percent, matches_rule_text, sort_candidates
from promo_monitor.models import PromoCandidate, ProductRule, TrustPolicy
from promo_monitor.sources.common import finalize_candidate

LOGGER = logging.getLogger(__name__)

SHOPEE_SESSIONS_URL = "https://shopee.co.id/api/v4/flash_sale/get_all_sessions"
SHOPEE_FLASH_ITEMS_URL = "https://shopee.co.id/api/v4/flash_sale/flash_sale_get_items"
SHOPEE_HEADERS = {
    "accept": "application/json",
    "accept-language": "id-ID,id;q=0.9,en-US;q=0.8",
    "x-shopee-language": "id",
    "x-requested-with": "XMLHttpRequest",
    "referer": "https://shopee.co.id/flash_sale",
}
_LOC_RE = re.compile(r'"shop_location"\s*:\s*"([^"]*)"')


def _shopee_tier(item: dict) -> str:
    if item.get("is_shop_official") or item.get("is_mart"):
        return "mall"
    if item.get("is_shop_preferred_plus") or item.get("is_shop_preferred"):
        return "power_shop"
    return "regular"


def _fetch_pdp_location(shop_id: int, item_id: int) -> str:
    """Read shop_location from Shopee's server-rendered mfe-initial-data HTML blob."""
    url = f"https://shopee.co.id/product/{shop_id}/{item_id}"
    try:
        resp = requests.get(
            url,
            headers={
                "accept-language": "id-ID,id;q=0.9,en-US;q=0.8",
                "x-shopee-language": "id",
                "x-requested-with": "XMLHttpRequest",
            },
            impersonate="chrome",
            timeout=12,
        )
        if resp.status_code != 200:
            return ""
        match = _LOC_RE.search(resp.text)
        return match.group(1).strip() if match else ""
    except Exception as exc:
        LOGGER.debug("Shopee PDP location lookup failed for %s/%s: %s", shop_id, item_id, exc)
        return ""


class ShopeeSource:
    """Monitors Shopee Flash Sale sessions without login and verifies seller location via PDP."""

    def __init__(self, max_sessions: int = 2, max_pages_per_session: int = 4, allow_unknown_location: bool = False):
        self.max_sessions = max_sessions
        self.max_pages_per_session = max_pages_per_session
        self.allow_unknown_location = allow_unknown_location
        self._flash_items_cache: Optional[List[dict]] = None

    def _load_flash_items(self) -> List[dict]:
        if self._flash_items_cache is not None:
            return self._flash_items_cache

        collected: List[dict] = []
        try:
            sess_resp = requests.get(SHOPEE_SESSIONS_URL, headers=SHOPEE_HEADERS, impersonate="chrome", timeout=15)
            sess_resp.raise_for_status()
            sessions = ((sess_resp.json().get("data") or {}).get("sessions")) or []
        except Exception as exc:
            LOGGER.warning("Shopee flash sale sessions fetch failed: %s", exc)
            self._flash_items_cache = []
            return []

        for session in sessions[: self.max_sessions]:
            promo_id = session.get("promotionid")
            if not promo_id:
                continue
            session_label = session.get("name") or "Shopee Flash Sale"
            for page_idx in range(self.max_pages_per_session):
                try:
                    resp = requests.get(
                        SHOPEE_FLASH_ITEMS_URL,
                        params={
                            "promotionid": promo_id,
                            "offset": page_idx * 50,
                            "limit": 50,
                            "need_personalize": "true",
                            "sort_soldout": "true",
                        },
                        headers=SHOPEE_HEADERS,
                        impersonate="chrome",
                        timeout=15,
                    )
                    resp.raise_for_status()
                    rows = ((resp.json().get("data") or {}).get("items")) or []
                    for row in rows:
                        row["_session_name"] = session_label
                    collected.extend(rows)
                    if len(rows) < 50:
                        break
                except Exception as exc:
                    LOGGER.warning("Shopee flash sale page %s failed: %s", page_idx, exc)
                    break

        self._flash_items_cache = collected
        return collected

    def search_rule(self, rule: ProductRule, policy: TrustPolicy, allowed_cities: set) -> List[PromoCandidate]:
        seen: Dict[str, PromoCandidate] = {}
        for item in self._load_flash_items():
            cand = self._parse_item(item, rule, policy, allowed_cities)
            if cand and cand.dedup_key not in seen:
                seen[cand.dedup_key] = cand
        return sort_candidates(list(seen.values()))

    def _parse_item(
        self, item: dict, rule: ProductRule, policy: TrustPolicy, allowed_cities: set
    ) -> Optional[PromoCandidate]:
        stock = item.get("stock")
        if stock is not None and stock <= 0:
            return None

        title = (item.get("name") or "").strip()
        matched, needs_variant_check, reason = matches_rule_text(title, rule)
        if not matched or needs_variant_check:
            LOGGER.debug("Shopee Flash Sale rejected %r: %s", title, reason or "mixed variant")
            return None

        raw_price = item.get("price")
        if not raw_price:
            return None
        price = int(raw_price // 100000)
        if price <= 0 or price > rule.max_price:
            return None

        raw_orig = item.get("price_before_discount")
        orig = int(raw_orig // 100000) if raw_orig else None
        if orig and orig <= price:
            orig = None
        disc_pct = compute_discount_percent(price, orig, item.get("raw_discount"))

        shop_id = int(item.get("shopid") or 0)
        item_id = int(item.get("itemid") or 0)
        if not shop_id or not item_id:
            return None

        tier = _shopee_tier(item)
        if tier not in policy.trusted_tiers and not (policy.allow_regular_shops and tier == "regular"):
            return None

        rating_val = (item.get("item_rating") or {}).get("rating_star")
        rating = round(float(rating_val), 2) if rating_val else None
        sold = item.get("historical_sold")
        location = (item.get("shop_location") or "").strip()
        if not location:
            location = _fetch_pdp_location(shop_id, item_id)

        image_hash = item.get("image")
        image_url = f"https://down-id.img.susercontent.com/file/{image_hash}" if image_hash else None

        cand = PromoCandidate(
            source="shopee",
            rule_id=rule.id,
            rule_name=rule.name,
            product_id=f"{shop_id}.{item_id}",
            title=title,
            price=price,
            original_price=orig,
            discount_percent=disc_pct,
            campaign_name=item.get("promo_name") or item.get("_session_name") or "Shopee Flash Sale",
            url=f"https://shopee.co.id/product/{shop_id}/{item_id}",
            image_url=image_url,
            shop_name="Shopee Mall / Supermarket" if tier == "mall" else "Shopee Star Seller",
            shop_tier=tier,
            shop_city=location,
            rating=rating,
            sold_count=int(sold) if sold is not None else None,
            stock=int(stock) if stock is not None else None,
            is_promo=True,
            matches_target_price=price <= rule.max_price,
            deep_verified=bool(location),
        )
        return finalize_candidate(
            cand,
            rule,
            policy,
            allowed_cities,
            allow_unknown_location=self.allow_unknown_location,
        )
