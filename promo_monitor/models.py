"""Data models for promo rules and verified marketplace candidates."""
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class ProductRule:
    """Configuration for a target product and its anti-scam matching criteria."""

    id: str
    name: str
    tokopedia_queries: List[str]
    alfagift_queries: List[str]
    max_price: int
    min_price: int
    require_any_groups: List[List[str]]
    blibli_queries: List[str] = field(default_factory=list)
    lazada_queries: List[str] = field(default_factory=list)
    indomaret_categories: List[str] = field(default_factory=list)
    exclude_keywords: List[str] = field(default_factory=list)
    variant_include: List[str] = field(default_factory=list)
    variant_exclude: List[str] = field(default_factory=list)
    min_weight_grams: Optional[int] = None
    max_weight_grams: Optional[int] = None
    require_discount: bool = False
    min_discount_percent: float = 0.0


@dataclass
class TrustPolicy:
    """Anti-scam seller verification thresholds."""

    allowed_locations: List[str] = field(default_factory=lambda: ["Surabaya", "Jawa Timur"])
    trusted_tiers: List[str] = field(
        default_factory=lambda: ["alfamart_official", "indomaret_official", "mall", "power_shop"]
    )
    allow_regular_shops: bool = False
    min_power_rating: float = 4.7
    min_power_sold: int = 10
    min_regular_rating: float = 4.8
    min_regular_sold: int = 100
    reject_preorder: bool = True
    verify_top_n_details: int = 8


@dataclass
class PromoCandidate:
    """Normalized product listing evaluated for promo eligibility and trustworthiness."""

    source: str
    rule_id: str
    rule_name: str
    product_id: str
    title: str
    price: int
    url: str
    shop_name: str
    shop_tier: str
    shop_city: str
    variant_label: Optional[str] = None
    original_price: Optional[int] = None
    discount_percent: float = 0.0
    campaign_name: Optional[str] = None
    image_url: Optional[str] = None
    rating: Optional[float] = None
    sold_count: Optional[int] = None
    stock: Optional[int] = None
    weight_grams: Optional[int] = None
    trust_score: int = 0
    trust_reasons: List[str] = field(default_factory=list)
    is_promo: bool = False
    matches_target_price: bool = False
    deep_verified: bool = False
    needs_variant_check: bool = False

    @property
    def dedup_key(self) -> str:
        """Unique identifier per marketplace, product, and selected variant."""
        variant_part = (self.variant_label or "default").strip().lower()
        return f"{self.source}:{self.product_id}:{variant_part}"
