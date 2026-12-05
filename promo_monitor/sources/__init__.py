"""Marketplace source adapters and location helpers."""
from promo_monitor.filters import build_region_city_set
from promo_monitor.models import TrustPolicy
from promo_monitor.sources.alfagift import AlfagiftSource
from promo_monitor.sources.blibli import BlibliSource
from promo_monitor.sources.klikindomaret import KlikIndomaretSource
from promo_monitor.sources.lazada import LazadaSource
from promo_monitor.sources.shopee import ShopeeSource
from promo_monitor.sources.tokopedia import TokopediaSource


def build_allowed_cities(policy: TrustPolicy) -> set:
    return build_region_city_set(policy.allowed_locations)


__all__ = [
    "AlfagiftSource",
    "BlibliSource",
    "KlikIndomaretSource",
    "LazadaSource",
    "ShopeeSource",
    "TokopediaSource",
    "build_allowed_cities",
]
