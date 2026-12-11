import httpx
import pytest
from conftest import fixture

from digikala_mcp.product import held_low

pytestmark = pytest.mark.anyio

PID = {"product_id": 20109389}


async def test_dk_product(client, api):
    api["/product/v1/products/20109389/"] = fixture("product.json")
    p = (await client.call_tool("dk_product", {**PID, "max_offers": 3})).structured_content
    assert p["price"] == 42503600 and p["in_stock"] and p["rating"] == 4.4
    assert p["brand_code"] == "samsung" and p["brand_id"] == 18 and p["store"] == "digikala"
    assert p["category"] == {"id": 11, "code": "mobile-phone", "title": "گوشی موبایل"}
    assert p["lowest_price_30d"] == 28373600 and p["colors"] == ["سبز", "مشکی"]
    assert p["offers_count"] == 8
    assert p["image"].startswith("https://") and len(p["images"]) == 4 and p["images"][0] != p["image"]
    # cheapest first, across colors and sellers
    assert [(o["variant_id"], o["price"]) for o in p["offers"]] == [
        (72287314, 42503600),
        (80919193, 42918000),
        (74547381, 42979400),
    ]
    assert p["offers"][1] == {
        "variant_id": 80919193,
        "variant": "سبز",
        "price": 42918000,  # no discount: price_before_discount and discount_pct left out
        "stock_left": 2,
        "seller": "سپاهان همراه یاقوت",
        "seller_code": "CGXGH",
        "seller_rating": 4.3,
        "warranty": "گارانتی 18 ماهه شرکتی",
        "shipping": "موجود در انبار دیجی\u200cکالا",
        "ships_by": ["digikala"],
        "free_shipping": False,
        "lead_time_days": 0,
    }
    assert p["specs"]["صفحه نمایش"]["اندازه"] == "6.7 اینچ"


async def test_dk_product_free_shipping_offer(client, api):
    body = fixture("product.json")
    body["data"]["product"]["variants"][0]["shipment_methods"]["providers"] = [
        {"type": "seller", "price": {"text": "رایگان", "is_free": True}}
    ]
    api["/product/v1/products/20109389/"] = body
    p = (await client.call_tool("dk_product", PID)).structured_content
    assert [o["free_shipping"] for o in p["offers"]].count(True) == 1


async def test_dk_product_without_specs(client, api):
    api["/product/v1/products/20109389/"] = fixture("product.json")
    p = (await client.call_tool("dk_product", {**PID, "include_specs": False})).structured_content
    assert "specs" not in p and len(p["offers"]) == 8


async def test_dk_product_falls_back_to_fresh(client, api):
    # Fresh (supermarket) ids answer HTTP 200 with body status 301 on the main product service.
    api["/product/v1/products/4369031/"] = fixture("fresh_redirect.json")
    api["/fresh/v1/product/4369031/"] = fixture("fresh_product.json")
    p = (await client.call_tool("dk_product", {"product_id": 4369031})).structured_content
    assert p["price"] == 28000 and p["category"]["code"] == "low-fat-milk"
    assert p["store"] == "supermarket" and p["url"] == "https://www.digikala.com/supermarket/product/4369031/"
    assert (
        p["offers"][0]["ships_by"] == ["ارسال سریع سوپرمارکتی دیجی\u200cکالا"] and "seller_rating" not in p["offers"][0]
    )
    assert p["lowest_price_30d"] is None


async def test_dk_product_explains_legacy_fresh_redirect(client, api):
    api["/product/v1/products/4369031/"] = fixture("fresh_redirect.json")
    api["/fresh/v1/product/4369031/"] = {"status": 301, "data": {"redirect_url": "/supermarket/"}}
    result = await client.call_tool("dk_product", {"product_id": 4369031})
    assert result.is_error and "SHOP_ID/PRODUCT_ID" in result.content[0].text
    assert [r.url.host for r in api.calls] == ["api.digikala.com", "api.digikala.com"]


@pytest.mark.parametrize(
    ("actual_shop", "actual_product"), [(145112855179, 83209508), (48911070399, 83209508), (145112855179, 4369031)]
)
async def test_dk_product_fresh_shop_identity(client, api, actual_shop, actual_product):
    shop_id, product_id = 145112855179, 83209508
    image = "https://dkstatics-public.digikala.com/jet-public/product.png"
    path = f"/shop/{shop_id}/product/{product_id}/"
    api[path] = {
        "status": 200,
        "data": {
            "product": {
                "id": actual_product,
                "title": "Paper towel bundle",
                "shop": {"id": str(actual_shop), "is_in_range": False},
                "stock": {"has_stock": True},
                "price": {
                    "price": 500000,
                    "discount": 50000,
                    "discount_percentage": 10,
                    "aggregated_price": 520000,
                },
                "media": image,
                "media_list": [image],
            }
        },
    }
    result = await client.call_tool("dk_product", {"product_id": product_id, "shop_id": shop_id})
    assert [str(r.url) for r in api.calls] == [f"https://api.digikalajet.ir{path}"]
    if (actual_shop, actual_product) != (shop_id, product_id):
        assert result.is_error and "different shop or product" in result.content[0].text
        return
    p = result.structured_content
    assert (p["shop_id"], p["id"]) == (shop_id, product_id)
    assert p["url"] == f"https://www.digikala.com/supermarket/shop/product/{shop_id}/{product_id}"
    assert p["store"] == "supermarket" and p["in_stock"] and "shop_in_range" not in p
    assert p["price"] == 45000 and p["image"] == image and p["offers_count"] == 1
    assert p["offers"] == [{"shop_id": shop_id, "price": 45000, "price_before_discount": 50000, "discount_pct": 10}]


async def test_dk_product_inactive(client, api):
    api["/product/v1/products/1/"] = {"status": 200, "data": {"product": {"is_inactive": True}}}
    result = await client.call_tool("dk_product", {"product_id": 1})
    assert result.is_error and "dk_search" in result.content[0].text


async def test_dk_price_history(client, api):
    api["/v1/product/20109389/price-chart/"] = fixture("price_chart.json")
    data = (await client.call_tool("dk_price_history", PID)).structured_content
    black, purple = data["variants"]
    assert black["variant"] == "مشکی" and black["lowest"] == 34499000 and black["highest"] == 37819600
    assert black["last_price"] == 34499000 and black["days"][0] == {"day": "1405/07/07", "price": 34500000}
    # 34.5M and 34.499M were single days; 36,967,000 held on two days in a row (09 and 10)
    assert black["lowest_2_days"] == 36967000
    # a variant not for sale on any day has no prices
    assert purple["days"] == [] and purple["lowest"] is None and purple["lowest_2_days"] is None


def test_held_low_skips_a_one_day_dip():
    # 20109389 lilac, 1405/06/27-29: one day at 28.4M between 34M days
    assert held_low([34000000, 28373600, 34100000, 33900000, 34000000]) == 34000000
    assert held_low([5]) is None and held_low([]) is None


async def test_dk_reviews(client, api):
    api["/v1/rate-review/products/20109389/"] = fixture("comments.json")
    data = (await client.call_tool("dk_reviews", {**PID, "sort": "buyers_first", "page": 2})).structured_content
    assert data["total"] == 1251 and len(data["reviews"]) == 3
    first, long = data["reviews"][0], data["reviews"][1]
    assert first["rating"] == 4 and first["verified_buyer"] and first["likes"] == 120 and first["variant"] == "سبز"
    assert first["seller"] == "دیجی\u200cکالا"
    assert len(long["text"]) == 301 and long["text"].endswith("…")
    sent = api.calls[0].url.params
    assert sent["sort"] == "buyers" and sent["page"] == "2"


async def test_dk_reviews_caps(client, api):
    body = fixture("comments.json")
    body["data"]["comments"][0]["advantages"] = [f"p{i}" + "x" * 100 for i in range(8)]
    api["/v1/rate-review/products/20109389/"] = body
    data = (await client.call_tool("dk_reviews", {**PID, "limit": 2})).structured_content
    first = data["reviews"][0]
    assert len(data["reviews"]) == 2 and len(first["pros"]) == 5 and len(first["pros"][0]) == 81
    assert all(v is not None for r in data["reviews"] for v in r.values())  # null fields are left out


async def test_dk_reviews_full_text(client, api):
    body = fixture("comments.json")
    body["data"]["comments"][0]["advantages"] = [f"p{i}" + "x" * 100 for i in range(8)]
    api["/v1/rate-review/products/20109389/"] = body
    data = (await client.call_tool("dk_reviews", {**PID, "full_text": True})).structured_content
    first, long = data["reviews"][0], data["reviews"][1]
    assert len(first["pros"]) == 8 and len(first["pros"][0]) == 102
    assert len(long["text"]) == len(body["data"]["comments"][1]["body"]) > 301 and not long["text"].endswith("…")


async def test_dk_questions_full_text(client, api):
    body = fixture("questions.json")
    body["data"]["questions"][0]["text"] = "q" * 400
    body["data"]["questions"][0]["answers"][0]["text"] = "a" * 400
    api["/v1/product/20109389/questions/"] = body
    short = (await client.call_tool("dk_questions", PID)).structured_content["questions"][0]
    full = (await client.call_tool("dk_questions", {**PID, "full_text": True})).structured_content["questions"][0]
    assert len(short["text"]) == 301 and len(short["answers"][0]["text"]) == 301
    assert full["text"] == "q" * 400 and full["answers"][0]["text"] == "a" * 400


async def test_dk_questions(client, api):
    api["/v1/product/20109389/questions/"] = fixture("questions.json")
    data = (await client.call_tool("dk_questions", PID)).structured_content
    q = data["questions"][0]
    assert q["answer_count"] == 18 and len(q["answers"]) == 2
    assert q["answers"][0] == {"text": "صد در صد سامسونگ بهنره", "answered_by": "buyer", "likes": 28}
    assert api.calls[0].url.params["sort"] == "answers"


async def test_dk_similar(client, api):
    api["/v1/products/20109389/similar/"] = fixture("similar.json")
    data = (await client.call_tool("dk_similar", {**PID, "sort": "cheapest"})).structured_content
    assert [p["price"] for p in data["products"]] == [1570000, 1633000, 1635000]
    assert data["products"][1]["rating"] == 1.0
    assert api.calls[0].url.params["sort"] == "20"


async def test_dk_similar_unknown_id(client, api):
    api["/v1/products/999999999/similar/"] = lambda r: httpx.Response(
        400, json={"status": 400, "message": 'Value "<ARRAY>" is empty, but non empty value was expected.'}
    )
    result = await client.call_tool("dk_similar", {"product_id": 999999999})
    assert result.is_error and "Product 999999999 not found" in result.content[0].text


async def test_dk_compare(client, api):
    api["/v1/product/compare/"] = fixture("compare.json")
    data = (await client.call_tool("dk_compare", {"product_ids": [20109389, 20110013]})).structured_content
    assert [p["id"] for p in data["products"]] == [20109389, 20110013]
    # both are Galaxy A07s: every row is identical, so it is folded into same_specs
    assert data["specs"] == [] and data["same_specs"]["مشخصات کلی / مدل"] == "Galaxy A07"
    assert len(data["same_specs"]) == 13 and data["missing_ids"] == []
    # a spec only one product has is null for the other, and unknown ids are reported
    body = fixture("compare.json")
    body["data"]["compare_products"][1]["attribute_groups"][0]["attributes"][0]["values"] = []
    api["/v1/product/compare/"] = body
    data = (await client.call_tool("dk_compare", {"product_ids": [20109389, 20110013, 999]})).structured_content
    assert data["specs"] == [{"group": "مشخصات کلی", "name": "نوع گوشی موبایل", "values": ["سیستم عامل اندروید", None]}]
    assert len(data["same_specs"]) == 12 and data["missing_ids"] == [999]
    sent = api.calls[0].url.params
    assert sent["product_ids[0]"] == "20109389" and sent["product_ids[1]"] == "20110013"


async def test_dk_compare_needs_two(client, api):
    result = await client.call_tool("dk_compare", {"product_ids": [20109389]})
    assert result.is_error and not api.calls


async def test_dk_shortlist(client, api):
    api["/product/v1/products/20109389/"] = fixture("product.json")  # 999 has no route: 404
    api["/v1/product/20109389/price-chart/"] = fixture("price_chart.json")
    data = (await client.call_tool("dk_shortlist", {"product_ids": [20109389, 999]})).structured_content
    p = data["products"][0]
    assert (p["id"], p["price"], p["in_stock"], p["offers_count"]) == (20109389, 42503600, True, 8)
    assert p["cheapest_offer"] == 42503600
    # the two-day low of the chart, not Digikala's one-day 28,373,600
    assert (p["low_30d"], p["lowest_one_day_30d"]) == (36967000, 28373600)
    assert p["vs_30d_low_pct"] == 15  # (42,503,600 - 36,967,000) / 36,967,000
    assert data["errors"][0]["id"] == 999 and "404" in data["errors"][0]["error"]


async def test_dk_shortlist_without_a_price_chart(client, api):
    api["/product/v1/products/20109389/"] = fixture("product.json")  # the chart route is missing: 404
    p = (await client.call_tool("dk_shortlist", {"product_ids": [20109389]})).structured_content["products"][0]
    assert p["price"] == 42503600 and p["low_30d"] is None and p["vs_30d_low_pct"] is None


async def test_dk_installments(client, api):
    api["/v1/product/20109389/digipay-credit/"] = fixture("installments.json")
    data = (await client.call_tool("dk_installments", PID)).structured_content
    # three variants with the same terms collapse into one plan
    assert data["plans"] == [
        {
            "credit_amount": 70000000,
            "monthly_repayment": 6585300,
            "months": 12,
            "variant_ids": [71571641, 71571681, 72287314],
        }
    ]
