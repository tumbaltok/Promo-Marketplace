"""Klik Indomaret official retail source adapter (Surabaya area)."""
import json
import logging
import uuid
from typing import Dict, List, Optional

from curl_cffi import requests

from promo_monitor.filters import compute_discount_percent, matches_rule_text, sort_candidates
from promo_monitor.models import PromoCandidate, ProductRule, TrustPolicy
from promo_monitor.sources.common import finalize_candidate, to_int_price

LOGGER = logging.getLogger(__name__)

IDM_SEARCH_URL = "https://ap-mc.klikindomaret.com/assets-klikidmgroceries/api/get/catalog-xpress/api/webapp/search/result"
IDM_AREA_BASE = "https://ap-mc.klikindomaret.com/assets-klikidmorder/api/get/coverage-area/api/mobile"
IDM_STORE_SEARCH_URL = "https://ap-mc.klikindomaret.com/assets-klikidmorder/api/get/catalog-xpress/api/webapp/stores/search"


def _idm_headers() -> dict:
    return {
        "accept": "application/json, text/plain, */*",
        "apps": json.dumps({
            "app_version": "Mozilla/5.0",
            "device_class": "browser|browser",
            "device_family": "none",
            "device_id": str(uuid.uuid4()),
            "os_name": "Windows",
            "os_version": "10",
        }),
        "page": "unpage",
        "x-correlation-id": str(uuid.uuid4()),
        "Referer": "https://www.klikindomaret.com/",
    }


class KlikIndomaretSource:
    """Official Indomaret online grocery scraper using Surabaya/Gresik Xpress store config."""

    def __init__(
        self,
        store_code: str = "TSGK",
        district_id: str = "141500113",
        latitude: str = "-7.2575",
        longitude: str = "112.7521",
        city_label: str = "Surabaya",
        kecamatan: str = "Genteng",
    ):
        self.store_config = {
            "storeCode": store_code,
            "districtId": str(district_id),
            "latitude": str(latitude),
            "longitude": str(longitude),
            "mode": "DELIVERY",
        }
        self.city_label = city_label
        self.kecamatan = kecamatan
        self._resolved_store = False
        self._category_cache: Dict[str, List[dict]] = {}

    def _ensure_surabaya_store(self) -> None:
        """Resolve dynamic storeCode/districtId for Surabaya once per instance, falling back to defaults."""
        if self._resolved_store:
            return
        self._resolved_store = True
        try:
            kels = requests.get(
                f"{IDM_AREA_BASE}/kelurahan",
                params={"provinsi": "Jawa Timur", "kota": "Kota Surabaya", "kecamatan": self.kecamatan},
                headers=_idm_headers(),
                impersonate="chrome",
                timeout=10,
            ).json().get("data") or []
            if not kels:
                return
            did = str(kels[0]["districtId"])
            st = requests.get(
                IDM_STORE_SEARCH_URL,
                params={"districtId": did},
                headers=_idm_headers(),
                impersonate="chrome",
                timeout=10,
            ).json().get("data") or {}
            if st.get("storeCode"):
                self.store_config.update({
                    "storeCode": st["storeCode"],
                    "districtId": did,
                    "latitude": str(st.get("latitude", self.store_config["latitude"])),
                    "longitude": str(st.get("longitude", self.store_config["longitude"])),
                })
        except Exception as exc:
            LOGGER.debug("Using fallback Klik Indomaret Surabaya store config (%s)", exc)

    def _fetch_category(self, category_slug: str) -> List[dict]:
        if category_slug in self._category_cache:
            return self._category_cache[category_slug]

        self._ensure_surabaya_store()
        all_items: List[dict] = []
        for page in range(3):
            try:
                params = {
                    **self.store_config,
                    "categories": category_slug,
                    "page": str(page),
                    "size": "60",
                }
                resp = requests.get(IDM_SEARCH_URL, params=params, headers=_idm_headers(), impersonate="chrome", timeout=15)
                resp.raise_for_status()
                items = ((resp.json().get("data") or {}).get("content")) or []
                all_items.extend(items)
                if len(items) < 60:
                    break
            except Exception as exc:
                LOGGER.warning("Klik Indomaret fetch failed for %r page %s: %s", category_slug, page, exc)
                break

        self._category_cache[category_slug] = all_items
        return all_items

    def search_rule(self, rule: ProductRule, policy: TrustPolicy, allowed_cities: set) -> List[PromoCandidate]:
        categories = rule.indomaret_categories or ["minyak", "produk-gula"]
        seen: Dict[str, PromoCandidate] = {}

        for cat in categories:
            for item in self._fetch_category(cat):
                cand = self._parse_item(item, rule, policy, allowed_cities)
                if cand and cand.dedup_key not in seen:
                    seen[cand.dedup_key] = cand

        return sort_candidates(list(seen.values()))

    def _parse_item(
        self, item: dict, rule: ProductRule, policy: TrustPolicy, allowed_cities: set
    ) -> Optional[PromoCandidate]:
        if item.get("blacklist") or item.get("selling") is False:
            return None

        title = (item.get("productName") or item.get("name") or "").strip()
        matched, _, reason = matches_rule_text(title, rule)
        if not matched:
            LOGGER.debug("Klik Indomaret rejected %r: %s", title, reason)
            return None

        raw_price = to_int_price(item.get("price"))
        final_price = to_int_price(item.get("finalPrice"))
        price = final_price or raw_price
        if not price:
            return None

        orig = raw_price if (raw_price and final_price and raw_price > final_price) else None
        disc_pct = compute_discount_percent(price, orig, item.get("discountValue"))
        promo_label = item.get("promoText") or item.get("discountText")
        if not promo_label and item.get("listPromoDisplay"):
            promo_label = str(item["listPromoDisplay"][0])

        product_id = str(item.get("productId") or item.get("plu") or "")
        permalink = item.get("permalink") or ""
        if not product_id or not permalink:
            return None

        cand = PromoCandidate(
            source="klikindomaret",
            rule_id=rule.id,
            rule_name=rule.name,
            product_id=product_id,
            title=title,
            price=price,
            original_price=orig,
            discount_percent=disc_pct,
            campaign_name=str(promo_label) if promo_label else None,
            url=f"https://www.klikindomaret.com/product/{permalink}",
            image_url=item.get("imageUrl") or item.get("thumbnail"),
            shop_name="Klik Indomaret Resmi",
            shop_tier="indomaret_official",
            shop_city=self.city_label,
            rating=5.0,
            stock=1,
            weight_grams=to_int_price(item.get("weight")),
            is_promo=bool(disc_pct > 0 or promo_label),
            matches_target_price=price <= rule.max_price,
            deep_verified=True,
        )
        return finalize_candidate(cand, rule, policy, allowed_cities)
