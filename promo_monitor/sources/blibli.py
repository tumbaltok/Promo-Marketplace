"""Blibli search adapter using shared Playwright Chrome session."""
import logging
from typing import Dict, List, Optional
from urllib.parse import quote

from promo_monitor.browser import PlaywrightSession
from promo_monitor.filters import (
    compute_discount_percent,
    matches_rule_text,
    parse_sold_count,
    sort_candidates,
)
from promo_monitor.models import PromoCandidate, ProductRule, TrustPolicy
from promo_monitor.sources.common import finalize_candidate, to_int_price

LOGGER = logging.getLogger(__name__)

TRUSTED_BLIBLI_BADGES = {"diamond", "gold", "silver", "top rated"}


def _blibli_tier(item: dict, rating: float, sold_count: Optional[int]) -> str:
    if item.get("official") or item.get("officialMerchant") or item.get("officialBrand"):
        return "mall"
    review = item.get("review") or {}
    if review.get("isNewSeller"):
        return "regular"
    badge_name = ((item.get("badge") or {}).get("merchantBadge") or "").strip().lower()
    seller_rating = float(review.get("sellerRating") or rating or 0.0)
    if badge_name in TRUSTED_BLIBLI_BADGES or (seller_rating >= 4.7 and (sold_count or 0) >= 10):
        return "power_shop"
    return "regular"


class BlibliSource:
    """Scrapes Blibli search backend JSON via Playwright headless Chrome."""

    def __init__(self, browser_session: PlaywrightSession, location_label: str = "Jawa Timur"):
        self.browser_session = browser_session
        self.location_label = location_label

    def search_rule(self, rule: ProductRule, policy: TrustPolicy, allowed_cities: set) -> List[PromoCandidate]:
        queries = rule.blibli_queries or rule.tokopedia_queries
        seen: Dict[str, PromoCandidate] = {}

        for query in queries:
            for item in self._fetch_query(query):
                cand = self._parse_item(item, rule, policy, allowed_cities)
                if cand and cand.dedup_key not in seen:
                    seen[cand.dedup_key] = cand

        return sort_candidates(list(seen.values()))

    def _fetch_query(self, query: str) -> List[dict]:
        page = self.browser_session.get_page()
        if page is None:
            return []

        matched_responses: List[object] = []

        def on_response(resp):
            if "blibli.com/backend/search/products" in resp.url and "facetOnly" not in resp.url and resp.status == 200:
                matched_responses.append(resp)

        captured: List[dict] = []
        try:
            page.on("response", on_response)
            url = f"https://www.blibli.com/cari/{quote(query)}?location={quote(self.location_label)}"
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            for _ in range(28):
                if matched_responses:
                    break
                page.wait_for_timeout(500)
            if matched_responses:
                page.wait_for_timeout(1200)
                for resp in matched_responses:
                    try:
                        captured.append(resp.json())
                    except Exception:
                        pass
        except Exception as exc:
            LOGGER.warning("Blibli scrape failed for %r: %s", query, exc)
        finally:
            try:
                page.close()
            except Exception:
                pass

        if not captured:
            return []
        return ((captured[-1].get("data") or {}).get("products")) or []

    def _parse_item(
        self, item: dict, rule: ProductRule, policy: TrustPolicy, allowed_cities: set
    ) -> Optional[PromoCandidate]:
        if item.get("buyable") is False:
            return None
        if policy.reject_preorder and item.get("preorder"):
            return None
        if (item.get("storeClosingInfo") or {}).get("storeClosed"):
            return None

        title = (item.get("name") or "").strip()
        matched, needs_variant_check, reason = matches_rule_text(title, rule)
        if not matched:
            LOGGER.debug("Blibli rejected %r: %s", title, reason)
            return None
        # Blibli search JSON does not expand per-size child variants; skip mixed-size clickbait.
        if needs_variant_check and item.get("hasVariants"):
            return None

        price_obj = item.get("price") or {}
        price = to_int_price(price_obj.get("salePrice") or price_obj.get("minPrice"))
        if not price or price > int(rule.max_price * 1.6):
            return None

        raw_orig = to_int_price(price_obj.get("listPrice"))
        orig = raw_orig if raw_orig and raw_orig > price else None
        disc_pct = compute_discount_percent(price, orig, price_obj.get("discount"))

        review = item.get("review") or {}
        rating = float(review.get("absoluteRating") or review.get("sellerRating") or 0.0) or None
        sold_raw = item.get("soldCountTotal")
        if sold_raw is None:
            sold_raw = (item.get("soldRangeCount") or {}).get("id")
        sold_count = parse_sold_count(sold_raw)
        tier = _blibli_tier(item, rating or 0.0, sold_count)

        raw_url = (item.get("url") or "").split("?")[0]
        product_id = str(item.get("id") or item.get("sku") or "")
        if not product_id or not raw_url:
            return None
        full_url = raw_url if raw_url.startswith("http") else f"https://www.blibli.com{raw_url}"
        images = item.get("images") or []
        promo_tags = item.get("promoLabelTags") or []
        campaign = str(promo_tags[0]) if promo_tags else None

        cand = PromoCandidate(
            source="blibli",
            rule_id=rule.id,
            rule_name=rule.name,
            product_id=product_id,
            title=title,
            price=price,
            original_price=orig,
            discount_percent=disc_pct,
            campaign_name=campaign,
            url=full_url,
            image_url=images[0] if images else None,
            shop_name=item.get("merchantName") or "Blibli Seller",
            shop_tier=tier,
            shop_city=item.get("location") or "",
            rating=rating,
            sold_count=sold_count,
            stock=1,
            is_promo=bool(disc_pct > 0 or campaign),
            matches_target_price=price <= rule.max_price,
        )
        return finalize_candidate(cand, rule, policy, allowed_cities)
