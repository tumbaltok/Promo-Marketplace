"""Automated unit tests for promo_monitor across all 6 Indonesian marketplace adapters."""
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

from promo_monitor.discord_notifier import DiscordWebhookNotifier, build_embed, format_idr
from promo_monitor.filters import (
    build_region_city_set,
    compute_discount_percent,
    evaluate_trust,
    is_allowed_city,
    matches_rule_text,
    parse_sold_count,
    select_matching_variant,
    sort_candidates,
)
from promo_monitor.models import PromoCandidate
from promo_monitor.runner import load_config, parse_rules, parse_trust_policy
from promo_monitor.sources import (
    BlibliSource,
    KlikIndomaretSource,
    LazadaSource,
    ShopeeSource,
)
from promo_monitor.state import NotificationState


def _rules_by_id():
    cfg = load_config("promo_config.json")
    return {r.id: r for r in parse_rules(cfg)}, parse_trust_policy(cfg)


def test_oil_rule_rejects_decoys_and_wrong_sizes():
    rules, _ = _rules_by_id()
    oil = rules["sunco_sanco_2l"]

    assert matches_rule_text("SunCo Minyak Goreng Pouch 2 L", oil)[:2] == (True, False)
    assert matches_rule_text("Minyak Goreng Sanco 2 Liter Murah", oil)[:2] == (True, False)
    assert matches_rule_text("SunCo Minyak Goreng 12L", oil)[0] is False
    assert matches_rule_text("SunCo Minyak Goreng Botol 1L", oil)[0] is False
    assert matches_rule_text("SunCo /Tropical Minyak Goreng 2L/1L", oil)[0] is False
    assert matches_rule_text("SUNCO KARTON 2L *6 POUCH / 1 DUS", oil)[0] is False
    assert matches_rule_text("Repack Sunco Masterchef Deep Frying Fat", oil)[0] is False
    assert matches_rule_text("SunCo Minyak Goreng Baik 1 Liter & 2 Liter", oil)[:2] == (True, True)


def test_sugar_rules_reject_scams_and_wrong_colors():
    rules, _ = _rules_by_id()
    gulaku = rules["gulaku_1kg"]
    rose = rules["rose_brand_hijau_1kg"]

    assert matches_rule_text("Gulaku Gula Pasir Tebu Premium 1 kg", gulaku)[:2] == (True, False)
    assert matches_rule_text("Benih Jagung GULAKU 250 gram", gulaku)[0] is False
    assert matches_rule_text("Promo Gulaku 1Kg [BACA DESKRIPSI]", gulaku)[0] is False

    assert matches_rule_text("Rose Brand Gula Pasir Kristal Putih Premium 1 kg", rose)[:2] == (True, False)
    assert matches_rule_text("Rose Brand Gula Pasir Tebu Kuning 1 kg", rose)[0] is False
    assert matches_rule_text("Rose Brand Tepung Beras Putih 500 g", rose)[0] is False
    assert matches_rule_text("Rose Brand Gula Kristal Putih 1kg Hijau Kuning", rose)[:2] == (True, True)


def test_select_matching_variant_avoids_1l_and_kuning_clickbait():
    rules, _ = _rules_by_id()
    oil = rules["sunco_sanco_2l"]
    rose = rules["rose_brand_hijau_1kg"]

    oil_details = {
        "variants": {
            "items": [
                {
                    "id": "1",
                    "name": "SunCo Minyak Goreng 2L - Sunco 1L",
                    "options": ["Sunco 1L"],
                    "is_buyable": True,
                    "stock": 10,
                    "price": {"amount": 20000},
                },
                {
                    "id": "2",
                    "name": "SunCo Minyak Goreng 2L - Tropical 2L",
                    "options": ["Tropical 2L"],
                    "is_buyable": True,
                    "stock": 10,
                    "price": {"amount": 36000},
                },
                {
                    "id": "3",
                    "name": "SunCo Minyak Goreng 2L - Sunco 2L",
                    "options": ["Sunco 2L"],
                    "is_buyable": True,
                    "stock": 5,
                    "price": {"amount": 38500},
                },
            ]
        }
    }
    picked = select_matching_variant(oil_details, oil, strict_variant=True)
    assert picked is not None
    assert picked["id"] == "3"

    rose_details = {
        "variants": {
            "items": [
                {"id": "10", "name": "Rose Brand 1kg Hijau Kuning - Kuning", "options": ["Kuning"], "is_buyable": True, "stock": 20, "price": {"amount": 15000}},
                {"id": "11", "name": "Rose Brand 1kg Hijau Kuning - Hijau", "options": ["Hijau"], "is_buyable": True, "stock": 12, "price": {"amount": 16500}},
            ]
        }
    }
    picked_rose = select_matching_variant(rose_details, rose, strict_variant=True)
    assert picked_rose is not None
    assert picked_rose["id"] == "11"

    oil_details["variants"]["items"][2]["stock"] = 0
    assert select_matching_variant(oil_details, oil, strict_variant=True) is None


def test_trust_evaluation_and_location_filtering():
    rules, policy = _rules_by_id()
    oil = rules["sunco_sanco_2l"]
    cities = build_region_city_set(policy.allowed_locations)

    assert is_allowed_city("Surabaya", cities)
    assert is_allowed_city("Kab. Sidoarjo", cities)
    assert is_allowed_city("East Java", cities)
    assert not is_allowed_city("Jakarta Pusat", cities)

    trusted_mall = PromoCandidate(
        source="tokopedia", rule_id=oil.id, rule_name=oil.name, product_id="1",
        title="SunCo 2L", price=38000, url="https://tokopedia.com/x",
        shop_name="Official Store", shop_tier="mall", shop_city="Surabaya",
        rating=4.9, sold_count=500, weight_grams=2000,
    )
    ok, score, _, reason = evaluate_trust(trusted_mall, oil, policy, cities)
    assert ok and score == 95 and reason is None

    regular_seller = PromoCandidate(
        source="tokopedia", rule_id=oil.id, rule_name=oil.name, product_id="2",
        title="SunCo 2L", price=35000, url="https://tokopedia.com/y",
        shop_name="Random", shop_tier="regular", shop_city="Surabaya",
        rating=4.9, sold_count=200,
    )
    assert not evaluate_trust(regular_seller, oil, policy, cities)[0]

    too_cheap_scam = PromoCandidate(
        source="tokopedia", rule_id=oil.id, rule_name=oil.name, product_id="3",
        title="SunCo 2L", price=5000, url="https://tokopedia.com/z",
        shop_name="Store", shop_tier="mall", shop_city="Surabaya",
    )
    assert not evaluate_trust(too_cheap_scam, oil, policy, cities)[0]

    wrong_weight = PromoCandidate(
        source="tokopedia", rule_id=oil.id, rule_name=oil.name, product_id="4",
        title="SunCo 2L", price=37000, url="https://tokopedia.com/w",
        shop_name="Store", shop_tier="mall", shop_city="Surabaya", weight_grams=1000,
    )
    assert not evaluate_trust(wrong_weight, oil, policy, cities)[0]


def test_parse_sold_count_and_discount_sorting():
    assert parse_sold_count("2.0K sold") == 2000
    assert parse_sold_count("73,6 rb") == 73600
    assert parse_sold_count(120) == 120
    assert compute_discount_percent(36000, 45000, None) == 20.0

    a = PromoCandidate("tokopedia", "r", "R", "1", "A", 38000, "u", "S1", "power_shop", "Surabaya", trust_score=80)
    b = PromoCandidate("alfagift", "r", "R", "2", "B", 38000, "u", "S2", "alfamart_official", "Surabaya", trust_score=100)
    c = PromoCandidate("tokopedia", "r", "R", "3", "C", 36000, "u", "S3", "mall", "Surabaya", trust_score=95)
    assert [x.product_id for x in sort_candidates([a, b, c])] == ["3", "2", "1"]


def test_indomaret_blibli_lazada_and_shopee_adapters(monkeypatch):
    rules, policy = _rules_by_id()
    oil = rules["sunco_sanco_2l"]
    cities = build_region_city_set(policy.allowed_locations)

    # Klik Indomaret
    idm = KlikIndomaretSource()
    idm_item = {
        "productId": 13997890,
        "permalink": "sunco-sunco-minyak-goreng-pch-2l",
        "productName": "Sunco Minyak Goreng 2L",
        "price": 47000,
        "finalPrice": 38900,
        "weight": 1830,
        "selling": True,
        "blacklist": False,
        "promoText": "Promo JSM",
    }
    idm_cand = idm._parse_item(idm_item, oil, policy, cities)
    assert idm_cand is not None
    assert idm_cand.shop_tier == "indomaret_official"
    assert idm_cand.trust_score == 100
    assert idm_cand.price == 38900

    # Blibli rejects new/untrusted sellers and mixed-size variants, accepts Official Jawa Timur
    blibli = BlibliSource(Mock())
    blibli_ok = blibli._parse_item(
        {
            "id": "BL-1",
            "name": "SunCo Minyak Goreng Pouch 2L",
            "price": {"salePrice": 39500, "listPrice": 46000, "discount": 14},
            "location": "Kota Surabaya",
            "merchantName": "BlibliMart Official",
            "official": True,
            "review": {"absoluteRating": 4.9, "isNewSeller": False},
            "soldRangeCount": {"id": "1,2 rb"},
            "url": "/p/sunco-2l/ps--BL-1?foo=bar",
            "images": ["https://img/a.jpg"],
            "buyable": True,
            "preorder": False,
        },
        oil,
        policy,
        cities,
    )
    assert blibli_ok is not None and blibli_ok.shop_tier == "mall" and blibli_ok.sold_count == 1200

    blibli_new_scam = blibli._parse_item(
        {
            "id": "BL-2",
            "name": "SunCo Minyak Goreng 2L",
            "price": {"salePrice": 31000, "listPrice": 46000},
            "location": "Surabaya",
            "merchantName": "Toko Baru",
            "official": False,
            "review": {"absoluteRating": 5.0, "isNewSeller": True},
            "url": "/p/sunco-2l/ps--BL-2",
            "buyable": True,
        },
        oil,
        policy,
        cities,
    )
    assert blibli_new_scam is None

    # Lazada rejects zero-review scammer and mixed 1L/2L, accepts LazMall Jawa Timur
    lazada = LazadaSource(Mock())
    lzd_scam = lazada._parse_item(
        {
            "itemId": "LZ-1",
            "name": "Promo Cooking Oil SunCo 2L",
            "price": "31000",
            "location": "Kab. Banyuwangi",
            "sellerName": "PABRIK MACRAME",
            "ratingScore": "",
            "review": "",
            "itemSoldCntShow": "",
            "itemUrl": "//www.lazada.co.id/products/pdp-i1.html",
            "icons": [],
            "inStock": True,
        },
        oil,
        policy,
        cities,
    )
    assert lzd_scam is None

    lzd_mall = lazada._parse_item(
        {
            "itemId": "LZ-2",
            "name": "SunCo Minyak Goreng 2L",
            "price": "38900",
            "originalPrice": "45000",
            "location": "Kota Surabaya",
            "sellerName": "LazMall Mart",
            "ratingScore": "4.9",
            "review": "120",
            "itemSoldCntShow": "2.0K sold",
            "itemUrl": "//www.lazada.co.id/products/pdp-i2.html",
            "icons": [{"bizType": "lazMall", "domClass": "68675"}],
            "inStock": True,
        },
        oil,
        policy,
        cities,
    )
    assert lzd_mall is not None and lzd_mall.shop_tier == "mall" and lzd_mall.sold_count == 2000

    # Shopee Flash Sale verifies PDP location (rejects Jakarta, accepts Surabaya)
    monkeypatch.setattr("promo_monitor.sources.shopee._fetch_pdp_location", lambda s, i: "KOTA JAKARTA BARAT")
    shopee = ShopeeSource(allow_unknown_location=True)
    shp_item = {
        "shopid": 100,
        "itemid": 200,
        "name": "SunCo Minyak Goreng Pouch 2L",
        "price": 37900 * 100000,
        "price_before_discount": 46000 * 100000,
        "raw_discount": 18,
        "stock": 10,
        "is_shop_official": True,
        "historical_sold": 500,
        "item_rating": {"rating_star": 4.9},
    }
    assert shopee._parse_item(shp_item, oil, policy, cities) is None

    monkeypatch.setattr("promo_monitor.sources.shopee._fetch_pdp_location", lambda s, i: "KOTA SURABAYA")
    shp_ok = shopee._parse_item(shp_item, oil, policy, cities)
    assert shp_ok is not None and shp_ok.shop_tier == "mall" and shp_ok.price == 37900


def test_notification_state_dedup_and_price_drop(tmp_path):
    state_file = tmp_path / "seen.json"
    st = NotificationState(path=str(state_file), cooldown_hours=12.0)
    t0 = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
    cand = PromoCandidate("alfagift", "r", "R", "13858", "SunCo 2L", 39000, "https://alfagift.id/p/x-13858", "Alfagift", "alfamart_official", "Surabaya")

    assert st.should_notify(cand, now=t0)
    st.mark_notified(cand, now=t0)
    st.save()

    st2 = NotificationState(path=str(state_file), cooldown_hours=12.0)
    assert not st2.should_notify(cand, now=t0 + timedelta(hours=2))

    cand_cheaper = PromoCandidate("alfagift", "r", "R", "13858", "SunCo 2L", 36500, "https://alfagift.id/p/x-13858", "Alfagift", "alfamart_official", "Surabaya")
    assert st2.should_notify(cand_cheaper, now=t0 + timedelta(hours=2))
    assert st2.should_notify(cand, now=t0 + timedelta(hours=13))


def test_discord_embed_and_chunked_delivery(monkeypatch):
    assert format_idr(39500) == "Rp 39.500"
    cand = PromoCandidate(
        source="alfagift", rule_id="sunco", rule_name="Minyak Goreng SunCo 2L",
        product_id="13858", title="SunCo Minyak Goreng Pouch 2 L", price=37900,
        original_price=48200, discount_percent=21.4, campaign_name="Special Price",
        url="https://alfagift.id/p/sunco-13858", shop_name="Alfagift Resmi",
        shop_tier="alfamart_official", shop_city="Surabaya", trust_score=100,
        trust_reasons=["Resmi Alfamart"], is_promo=True, matches_target_price=True,
    )
    embed = build_embed(cand)
    assert "🔥 PROMO" in embed["title"]
    assert "Rp 37.900" in embed["fields"][1]["value"]

    calls = []

    def fake_post(url, json=None, timeout=15):
        calls.append((url, len(json["embeds"])))
        resp = Mock()
        resp.status_code = 204
        return resp

    monkeypatch.setattr("promo_monitor.discord_notifier.requests.post", fake_post)
    notifier = DiscordWebhookNotifier("https://discord.com/api/webhooks/1/abc")
    sent = notifier.send_candidates([cand] * 12, header="Test")
    assert sent == 12
    assert calls == [
        ("https://discord.com/api/webhooks/1/abc", 10),
        ("https://discord.com/api/webhooks/1/abc", 2),
    ]
