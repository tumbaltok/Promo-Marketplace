"""Shared helper functions across marketplace source adapters."""
import logging
import re
from typing import Optional

from promo_monitor.filters import evaluate_trust
from promo_monitor.models import PromoCandidate, ProductRule, TrustPolicy

LOGGER = logging.getLogger(__name__)


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug or "produk"


def to_int_price(value) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        amount = int(round(float(value)))
        return amount if amount > 0 else None
    text = str(value).strip()
    if not text:
        return None
    # Handle plain decimal strings like "55000.0" vs formatted IDR "Rp 55.000".
    if re.fullmatch(r"\d+\.\d{1,2}", text):
        amount = int(round(float(text)))
        return amount if amount > 0 else None
    digits = re.sub(r"[^0-9]", "", text)
    if not digits:
        return None
    amount = int(digits)
    return amount if amount > 0 else None


def finalize_candidate(
    cand: PromoCandidate,
    rule: ProductRule,
    policy: TrustPolicy,
    allowed_cities: set,
    details: Optional[dict] = None,
    allow_unknown_location: bool = False,
) -> Optional[PromoCandidate]:
    """Run shared trust evaluation and populate trust score/reasons on a candidate."""
    ok, score, reasons, reject_reason = evaluate_trust(
        cand,
        rule,
        policy,
        allowed_cities,
        details=details,
        allow_unknown_location=allow_unknown_location,
    )
    if not ok:
        LOGGER.debug("%s trust rejected %r: %s", cand.source, cand.title, reject_reason)
        return None
    cand.trust_score = score
    cand.trust_reasons = reasons
    return cand
