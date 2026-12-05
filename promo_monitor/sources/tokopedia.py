"""Tokopedia scraper backed by cloned tokopedia.api with variant & trust verification."""
import logging
from typing import Dict, List, Optional

from promo_monitor.filters import (
    compute_discount_percent,
    matches_rule_text,
    select_matching_variant,
    sort_candidates,
)
from promo_monitor.models import PromoCandidate, ProductRule, TrustPolicy
from promo_monitor.sources.common import finalize_candidate, to_int_price
from tokopedia import api as tkpd_api
from tokopedia import refs as tkpd_refs

LOGGER = logging.getLogger(__name__)


class TokopediaSource:
    """Tokopedia scraper using cloned tokopedia.api with deep variant & anti-scam verification."""

    def __init__(self, location_names: Optional[List[str]] = None):
        names = location_names or ["Surabaya", "Jawa Timur"]
        self._location_param = tkpd_refs.resolve_location(",".join(names))

    def search_rule(self, rule: ProductRule, policy: TrustPolicy, allowed_cities: set) -> List[PromoCandidate]:
        stage1: Dict[str, PromoCandidate] = {}

        # Query both relevance and price_low; avoid GraphQL is_discount=true because
        # Tokopedia sometimes omits valid slash-price promos from that filter.
        for query in rule.tokopedia_queries:
            for sort_key in ("relevance", "price_low"):
                for row in self._safe_search(query, sort_key, rule.max_price):
                    cand = self._stage1_candidate(row, rule, policy, allowed_cities)
                    if cand and cand.product_id not in stage1:
                        stage1[cand.product_id] = cand

        ordered = sort_candidates(list(stage1.values()))
        verify_limit = max(1, policy.verify_top_n_details)
        verified: List[PromoCandidate] = []

        for idx, cand in enumerate(ordered):
            if idx < verify_limit:
                enriched = self._verify_details(cand, rule, policy, allowed_cities)
                if enriched:
                    verified.append(enriched)
            elif not cand.needs_variant_check:
                verified.append(cand)

        return sort_candidates(verified)

    def _safe_search(self, query: str, sort_key: str, max_price: int) -> List[dict]:
        search_cap = int(max_price * 1.6)
        try:
            res = tkpd_api.products_search(
                query=query,
                page=1,
                sort=tkpd_refs.SORTS[sort_key],
                min_price=None,
                max_price=search_cap,
                rating_4_up=True,
                condition=tkpd_refs.CONDITIONS["new"],
                shop_type=None,
                location=self._location_param,
                cod=False,
                discounted=False,
                stock=None,
                listed_within_days=None,
                delivery=None,
                category=None,
            )
            return res.get("products") or []
        except Exception as exc:
            LOGGER.warning("Tokopedia search failed (%s, %s): %s", query, sort_key, exc)
            return []

    def _stage1_candidate(
        self, row: dict, rule: ProductRule, policy: TrustPolicy, allowed_cities: set
    ) -> Optional[PromoCandidate]:
        title = (row.get("name") or "").strip()
        matched, needs_variant_check, reason = matches_rule_text(title, rule)
        if not matched:
            LOGGER.debug("Tokopedia stage-1 rejected %r: %s", title, reason)
            return None

        price_obj = row.get("price") or {}
        price = to_int_price(price_obj.get("amount"))
        if not price or (not needs_variant_check and price > int(rule.max_price * 1.6)):
            return None

        orig = to_int_price(price_obj.get("original_amount"))
        if orig and orig <= price:
            orig = None
        disc_pct = compute_discount_percent(price, orig, price_obj.get("discount_percent"))

        shop = row.get("shop") or {}
        url = row.get("link") or ""
        product_id = str(row.get("id") or "")
        if not product_id or not url:
            return None

        cand = PromoCandidate(
            source="tokopedia",
            rule_id=rule.id,
            rule_name=rule.name,
            product_id=product_id,
            title=title,
            price=price,
            original_price=orig,
            discount_percent=disc_pct,
            url=url,
            image_url=row.get("image"),
            shop_name=shop.get("name") or "Tokopedia Seller",
            shop_tier=shop.get("tier") or "regular",
            shop_city=shop.get("city") or "",
            rating=row.get("rating"),
            sold_count=row.get("sold_count"),
            is_promo=disc_pct > 0,
            matches_target_price=price <= rule.max_price,
            needs_variant_check=needs_variant_check,
        )
        return finalize_candidate(cand, rule, policy, allowed_cities)

    def _verify_details(
        self, cand: PromoCandidate, rule: ProductRule, policy: TrustPolicy, allowed_cities: set
    ) -> Optional[PromoCandidate]:
        try:
            details = tkpd_api.products_details(cand.product_id)
        except Exception as exc:
            LOGGER.warning("Tokopedia detail lookup failed for %s: %s", cand.product_id, exc)
            return None if cand.needs_variant_check else cand

        price_obj = details.get("price") or {}
        price = to_int_price(price_obj.get("amount")) or cand.price
        orig = to_int_price(price_obj.get("original_amount")) or cand.original_price
        disc_pct = compute_discount_percent(price, orig, price_obj.get("discount_percent"))
        variant_label = None
        url = details.get("link") or cand.url
        stock = details.get("stock")
        campaign = (details.get("campaign") or {}).get("name")

        variants = (details.get("variants") or {}).get("items") or []
        if variants:
            chosen = select_matching_variant(details, rule, strict_variant=cand.needs_variant_check)
            if chosen is None:
                LOGGER.debug("No matching in-stock variant for %r", cand.title)
                return None
            v_price = chosen.get("price") or {}
            price = to_int_price(v_price.get("amount")) or price
            orig = to_int_price(v_price.get("original_amount"))
            if orig and orig <= price:
                orig = None
            v_camp = chosen.get("campaign") or {}
            disc_pct = compute_discount_percent(
                price, orig, v_camp.get("discount_percent") or v_price.get("discount_percent")
            )
            campaign = v_camp.get("name") or campaign
            variant_label = " / ".join(chosen.get("options") or []) or chosen.get("name")
            url = chosen.get("link") or url
            if chosen.get("stock") is not None:
                stock = chosen["stock"]

        if price > int(rule.max_price * 1.6):
            return None

        shop = details.get("shop") or {}
        shipping = details.get("shipping") or {}
        ships_city = ((shipping.get("ships_from") or {}).get("city")) or shop.get("location") or cand.shop_city
        tier = "mall" if details.get("is_official_store") else (shop.get("tier") or cand.shop_tier)
        weight_grams = to_int_price((details.get("weight") or {}).get("grams"))

        updated = PromoCandidate(
            source="tokopedia",
            rule_id=cand.rule_id,
            rule_name=cand.rule_name,
            product_id=cand.product_id,
            title=details.get("name") or cand.title,
            variant_label=variant_label,
            price=price,
            original_price=orig if orig and orig > price else None,
            discount_percent=disc_pct,
            campaign_name=campaign,
            url=url,
            image_url=(details.get("images") or [cand.image_url])[0] if details.get("images") else cand.image_url,
            shop_name=shop.get("name") or cand.shop_name,
            shop_tier=tier,
            shop_city=ships_city,
            rating=details.get("rating") or cand.rating,
            sold_count=details.get("sold_count") if details.get("sold_count") is not None else cand.sold_count,
            stock=stock,
            weight_grams=weight_grams,
            is_promo=bool(disc_pct > 0 or campaign),
            matches_target_price=price <= rule.max_price,
            deep_verified=True,
            needs_variant_check=cand.needs_variant_check,
        )

        verified = finalize_candidate(updated, rule, policy, allowed_cities, details=details)
        if not verified:
            return None

        if shipping.get("has_free_shipping"):
            verified.trust_reasons.append("Bebas Ongkir")
        verified.trust_reasons.append("Terverifikasi Detail & Stok")
        return verified
