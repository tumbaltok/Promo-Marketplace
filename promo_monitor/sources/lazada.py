"""Lazada Indonesia (lazada.co.id) search adapter via Playwright Chrome."""
import logging
from typing import Dict, List, Optional
from urllib.parse import quote_plus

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

LAZMALL_BIZ_TYPES = {"lazmall", "lazmalldaily", "official"}


def _lazada_tier(item: dict, rating: Optional[float], reviews: int, sold: Optional[int]) -> str:
    for icon in item.get("icons") or []:
        biz = (icon.get("bizType") or "").strip().lower()
        dom_class = str(icon.get("domClass") or "")
        if biz in LAZMALL_BIZ_TYPES or dom_class in ("68675", "68676"):
            return "mall"
    if (rating or 0.0) >= 4.7 and reviews >= 10 and (sold or 0) >= 10:
        return "power_shop"
    return "regular"


class LazadaSource:
    """Scrapes Lazada catalog ajax JSON in East Java via shared Playwright Chrome."""

    def __init__(self, browser_session: PlaywrightSession, location_code: str = "A-ID-4"):
        self.browser_session = browser_session
        self.location_code = location_code

    def search_rule(self, rule: ProductRule, policy: TrustPolicy, allowed_cities: set) -> List[PromoCandidate]:
        queries = rule.lazada_queries or rule.tokopedia_queries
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
            if "lazada.co.id" in resp.url and "ajax=true" in resp.url and resp.status == 200:
                matched_responses.append(resp)

        captured: List[dict] = []
        try:
            page.on("response", on_response)
            url = f"https://www.lazada.co.id/catalog/?q={quote_plus(query)}&location={self.location_code}"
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
            LOGGER.warning("Lazada scrape failed for %r: %s", query, exc)
        finally:
            try:
                page.close()
            except Exception:
                pass

        if not captured:
            return []
        return ((captured[-1].get("mods") or {}).get("listItems")) or []

    def _parse_item(
        self, item: dict, rule: ProductRule, policy: TrustPolicy, allowed_cities: set
    ) -> Optional[PromoCandidate]:
        if item.get("inStock") is False:
            return None

        title = (item.get("name") or "").strip()
        matched, needs_variant_check, reason = matches_rule_text(title, rule)
        if not matched:
            LOGGER.debug("Lazada rejected %r: %s", title, reason)
            return None
        # Reject mixed-size listings (e.g. '1LITER / 2LITER') because catalog rows show min SKU price.
        if needs_variant_check:
            return None

        price = to_int_price(item.get("price"))
        if not price or price > int(rule.max_price * 1.6):
            return None

        raw_orig = to_int_price(item.get("originalPrice"))
        orig = raw_orig if raw_orig and raw_orig > price else None
        disc_pct = compute_discount_percent(price, orig)
        if not disc_pct and item.get("discount"):
            m_disc = to_int_price(item.get("discount"))
            if m_disc and m_disc <= 99:
                disc_pct = float(m_disc)

        try:
            rating = round(float(item["ratingScore"]), 2) if item.get("ratingScore") else None
        except (TypeError, ValueError):
            rating = None
        try:
            reviews = int(item.get("review") or 0)
        except (TypeError, ValueError):
            reviews = 0
        sold_count = parse_sold_count(item.get("itemSoldCntShow"))
        tier = _lazada_tier(item, rating, reviews, sold_count)

        raw_url = (item.get("itemUrl") or "").strip()
        product_id = str(item.get("itemId") or "")
        if not product_id or not raw_url:
            return None
        full_url = f"https:{raw_url}" if raw_url.startswith("//") else raw_url

        campaign = None
        for icon in item.get("icons") or []:
            if icon.get("text") and icon.get("bizType") in ("subsidy", "voucherApplied", "campaign"):
                campaign = str(icon["text"])
                break

        cand = PromoCandidate(
            source="lazada",
            rule_id=rule.id,
            rule_name=rule.name,
            product_id=product_id,
            title=title,
            price=price,
            original_price=orig,
            discount_percent=disc_pct,
            campaign_name=campaign,
            url=full_url,
            image_url=item.get("image"),
            shop_name=item.get("sellerName") or "Lazada Seller",
            shop_tier=tier,
            shop_city=item.get("location") or "",
            rating=rating,
            sold_count=sold_count,
            stock=1,
            is_promo=bool(disc_pct > 0 or campaign),
            matches_target_price=price <= rule.max_price,
        )
        return finalize_candidate(cand, rule, policy, allowed_cities)
