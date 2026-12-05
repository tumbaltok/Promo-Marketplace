"""Strict title, variant, location, and anti-scam trust filtering."""
import re
from typing import Dict, Iterable, List, Optional, Tuple

from promo_monitor.models import PromoCandidate, ProductRule, TrustPolicy
from tokopedia.locations import LOCATIONS

# Words commonly used in clickbait, empty-bottle, wholesale-box, or scam listings.
GLOBAL_SUSPICIOUS_TERMS = (
    "baca deskripsi",
    "baca dulu",
    "botol kosong",
    "kemasan kosong",
    "kardus kosong",
    "preloved",
    "bekas",
    "kadaluarsa",
    "expired dekat",
    "repack",
    "random",
    "acak",
    "mix varian",
    "benih",
    "bibit",
)

# Multi-pack cues that indicate bundling/cartons rather than single 2L/1kg packs.
MULTIPACK_PATTERNS = (
    re.compile(r"(?<![a-z0-9])(?:isi\s*[2-9]|isi\s*1[0-9]|1\s*dus|1\s*karton|karton|dus)(?![a-z0-9])", re.I),
    re.compile(r"(?<![a-z0-9])[2-9]\s*(?:pcs|pouch|botol|pack|bungkus|bks|kg)(?![a-z0-9])", re.I),
    re.compile(r"(?<![a-z0-9])(?:x\s*[2-9]|[2-9]\s*x)(?![a-z0-9])", re.I),
    re.compile(r"(?<![a-z0-9])(?:4\s*l|4\s*liter|5\s*l|5\s*liter|8\s*l|8\s*liter|10\s*l|18\s*l)(?![a-z0-9])", re.I),
)


def _normalize_text(text: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def has_token(text: str, token: str) -> bool:
    """Match a keyword/unit token with alphanumeric boundaries so '2l' will not match '12l'."""
    norm_text = _normalize_text(text)
    norm_token = _normalize_text(token)
    if not norm_text or not norm_token:
        return False
    escaped = re.escape(norm_token).replace(r"\ ", r"\s+")
    pattern = rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"
    return re.search(pattern, norm_text) is not None


def has_any_token(text: str, tokens: Iterable[str]) -> bool:
    return any(has_token(text, tok) for tok in tokens)


def compute_discount_percent(price: int, original_price: Optional[int], explicit: Optional[float] = None) -> float:
    """Use explicit discount if present; otherwise derive from slash/original price."""
    if explicit and explicit > 0:
        return round(float(explicit), 1)
    if original_price and original_price > price > 0:
        return round((original_price - price) / original_price * 100.0, 1)
    return 0.0


_SOLD_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(k|rb|jt)?", re.I)
_SOLD_UNITS = {"k": 1000, "rb": 1000, "jt": 1000000}


def parse_sold_count(value) -> Optional[int]:
    """Parse marketplace sold strings ('2.0K sold', '73,6 rb', 50) into an integer count."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        out = int(value)
        return out if out >= 0 else None
    match = _SOLD_RE.search(str(value))
    if not match:
        return None
    num_str, unit = match.group(1), (match.group(2) or "").lower()
    if unit:
        return int(round(float(num_str.replace(",", ".")) * _SOLD_UNITS[unit]))
    digits = re.sub(r"[.,]", "", num_str)
    return int(digits) if digits else None


def build_region_city_set(region_names: Iterable[str]) -> set:
    """Resolve province/city names from Tokopedia LOCATIONS into lowercase city names."""
    target_ids = set()
    for name in region_names:
        ids = LOCATIONS.get(name)
        if ids:
            target_ids.update(ids.split(","))
    cities = set()
    for name, ids in LOCATIONS.items():
        if "," not in ids and ids in target_ids:
            clean_name = name.lower()
            cities.add(clean_name)
            for prefix in ("kota ", "kab. ", "kota administrasi "):
                if clean_name.startswith(prefix):
                    cities.add(clean_name[len(prefix):])
    cities.update({"surabaya", "jawa timur", "east java", "jatim", "sidoarjo", "gresik"})
    return cities


def is_allowed_city(city_text: Optional[str], allowed_cities: set) -> bool:
    norm = _normalize_text(city_text)
    if not norm:
        return False
    if norm in allowed_cities:
        return True
    return any(city in norm for city in allowed_cities)


def _is_multipack_or_suspicious(text: str, exclude_keywords: Iterable[str]) -> Optional[str]:
    for term in GLOBAL_SUSPICIOUS_TERMS:
        if has_token(text, term):
            return f"suspicious term '{term}'"
    for kw in exclude_keywords:
        if has_token(text, kw):
            return f"excluded keyword '{kw}'"
    for pat in MULTIPACK_PATTERNS:
        m = pat.search(text)
        if m:
            return f"multipack/wrong-volume cue '{m.group(0)}'"
    return None


def matches_rule_text(title: str, rule: ProductRule) -> Tuple[bool, bool, Optional[str]]:
    """Return (matched, needs_variant_check, rejection_reason) for a listing title."""
    norm = _normalize_text(title)
    if not norm:
        return False, False, "empty title"

    # Allow multi-variant listings (e.g. '1 Liter & 2 Liter' or 'Hijau Kuning') through to detail verification.
    has_required_groups = all(has_any_token(norm, group) for group in rule.require_any_groups)
    if not has_required_groups:
        return False, False, "missing required product/size keywords"

    has_variant_mix = bool(rule.variant_exclude) and has_any_token(norm, rule.variant_exclude)
    if has_variant_mix and rule.variant_include:
        # Only pass mixed listings if they also mention the desired variant so stage-2 can resolve child SKU.
        if has_any_token(norm, rule.variant_include):
            reason = _is_multipack_or_suspicious(norm, [k for k in rule.exclude_keywords if k not in rule.variant_exclude])
            if reason:
                return False, False, reason
            return True, True, None
        return False, False, "only excluded variant mentioned"

    reason = _is_multipack_or_suspicious(norm, rule.exclude_keywords)
    if reason:
        return False, False, reason
    return True, False, None


def _variant_option_text(item: dict) -> str:
    """Inspect only the variant's own option labels (never the parent listing title)."""
    options = [str(opt).strip() for opt in (item.get("options") or []) if str(opt).strip()]
    if options:
        return " ".join(options)
    name = (item.get("name") or "").strip()
    if " - " in name:
        return name.rsplit(" - ", 1)[-1]
    return name


def select_matching_variant(details: dict, rule: ProductRule, strict_variant: bool = False) -> Optional[dict]:
    """Pick the cheapest in-stock child variant matching the target rule."""
    variants = (details.get("variants") or {}).get("items") or []
    if not variants:
        return None

    non_excluded = []
    preferred = []
    hard_excludes = [k for k in rule.exclude_keywords if k not in rule.variant_exclude]
    for item in variants:
        if not item.get("is_buyable") or (item.get("stock") is not None and item["stock"] <= 0):
            continue
        norm_label = _normalize_text(_variant_option_text(item))
        if _is_multipack_or_suspicious(norm_label, hard_excludes):
            continue
        if rule.variant_exclude and has_any_token(norm_label, rule.variant_exclude):
            # Keep only if option explicitly names an included token and not purely excluded.
            if not (rule.variant_include and has_any_token(norm_label, rule.variant_include)):
                continue
        price = (item.get("price") or {}).get("amount")
        if not (price and price > 0):
            continue
        non_excluded.append(item)
        if rule.variant_include and has_any_token(norm_label, rule.variant_include):
            preferred.append(item)

    pool = preferred if preferred else ([] if strict_variant else non_excluded)
    if not pool:
        return None
    return min(pool, key=lambda row: (row.get("price") or {}).get("amount") or 10**9)


def evaluate_trust(
    candidate: PromoCandidate,
    rule: ProductRule,
    policy: TrustPolicy,
    allowed_cities: set,
    details: Optional[dict] = None,
    allow_unknown_location: bool = False,
) -> Tuple[bool, int, List[str], Optional[str]]:
    """Validate seller trustworthiness, location, weight, stock, and price floor."""
    reasons: List[str] = []

    if candidate.price < rule.min_price:
        return False, 0, reasons, f"price Rp{candidate.price:,} below anti-scam floor Rp{rule.min_price:,}"

    if candidate.shop_tier not in policy.trusted_tiers:
        if not (policy.allow_regular_shops and candidate.shop_tier == "regular"):
            return False, 0, reasons, f"untrusted shop tier '{candidate.shop_tier}'"

    if candidate.source == "alfagift":
        score = 100
        reasons.append("Resmi Alfamart (Alfagift)")
    elif candidate.source == "klikindomaret":
        score = 100
        reasons.append("Resmi Indomaret (Klik Indomaret)")
    elif candidate.shop_tier == "mall":
        score = 95
        label = {
            "tokopedia": "Tokopedia Official Store (Mall)",
            "blibli": "Blibli Official Store",
            "lazada": "LazMall Official Store",
            "shopee": "Shopee Mall / Supermarket",
        }.get(candidate.source, "Official Store (Mall)")
        reasons.append(label)
    elif candidate.shop_tier == "power_shop":
        rating = candidate.rating or 0.0
        sold = candidate.sold_count or 0
        if rating < policy.min_power_rating:
            return False, 0, reasons, f"power_shop rating {rating} < {policy.min_power_rating}"
        if sold < policy.min_power_sold:
            return False, 0, reasons, f"power_shop sold {sold} < {policy.min_power_sold}"
        score = 80 + min(10, int(sold >= 100) * 5 + int(rating >= 4.9) * 5)
        reasons.append(f"Power Shop (rating {rating}, terjual {sold}+)")
    else:
        rating = candidate.rating or 0.0
        sold = candidate.sold_count or 0
        if rating < policy.min_regular_rating or sold < policy.min_regular_sold:
            return False, 0, reasons, f"regular shop rating/sold too low ({rating}, {sold})"
        score = 65
        reasons.append(f"Toko terverifikasi (rating {rating}, terjual {sold}+)")

    if candidate.shop_city:
        if not is_allowed_city(candidate.shop_city, allowed_cities):
            return False, 0, reasons, f"location '{candidate.shop_city}' outside Surabaya/Jatim"
        reasons.append(f"Lokasi {candidate.shop_city}")
    elif not allow_unknown_location:
        return False, 0, reasons, "location missing (outside Surabaya/Jatim)"
    else:
        reasons.append("Lokasi cek di halaman produk")

    if candidate.weight_grams is not None and candidate.weight_grams > 0:
        if rule.min_weight_grams and candidate.weight_grams < rule.min_weight_grams:
            return False, 0, reasons, f"weight {candidate.weight_grams}g < min {rule.min_weight_grams}g"
        if rule.max_weight_grams and candidate.weight_grams > rule.max_weight_grams:
            return False, 0, reasons, f"weight {candidate.weight_grams}g > max {rule.max_weight_grams}g"

    if details:
        if details.get("is_blacklisted"):
            return False, 0, reasons, "product blacklisted by Tokopedia"
        if details.get("status") not in (None, "active"):
            return False, 0, reasons, f"inactive product status '{details.get('status')}'"
        if policy.reject_preorder and details.get("is_preorder"):
            return False, 0, reasons, "preorder listing rejected"
        if details.get("stock") is not None and details["stock"] <= 0:
            return False, 0, reasons, "out of stock"
        shop = details.get("shop") or {}
        if shop.get("closed_note"):
            return False, 0, reasons, f"shop temporarily closed ({shop.get('closed_note')})"

    if candidate.stock is not None and candidate.stock <= 0:
        return False, 0, reasons, "out of stock"

    return True, score, reasons, None


def sort_candidates(candidates: List[PromoCandidate]) -> List[PromoCandidate]:
    """Order verified candidates by price ascending, breaking ties by trust score and sold count."""
    return sorted(
        candidates,
        key=lambda c: (
            c.price,
            -c.trust_score,
            -(c.sold_count or 0),
        ),
    )
