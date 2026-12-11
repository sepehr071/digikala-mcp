import httpx
import pytest
from conftest import SEARCH, fixture, v2

from digikala_mcp import catalog

pytestmark = pytest.mark.anyio

PHONES = "/discovery/api/v1/categories/mobile-phone/products"


async def test_dk_search(client, api):
    api[SEARCH] = v2(fixture("search.json"))
    args = {"query": "samsung a07", "sort": "cheapest", "min_price": 1000000, "max_price": 60000000, "brand_ids": [18]}
    data = (await client.call_tool("dk_search", args)).structured_content
    assert data["total"] == 828 and data["total_pages"] == 42
    # brand + price range: the API sorts only within each category, so the page is re-sorted
    prices = [p["price"] for p in data["products"]]
    assert prices == sorted(prices) and prices[0] == 145000
    assert next(p for p in data["products"] if p["id"] == 20109389) == {
        "id": 20109389,
        "title": "گوشی موبایل سامسونگ مدل Galaxy A07 دو سیم کارت ظرفیت 64 گیگابایت و رم 4 گیگابایت",
        "brand": "سامسونگ",
        "price": 42503600,  # 425,036,000 Rial; no discount, so no price_before_discount/discount_pct
        "in_stock": True,
        "seller": "دیجی\u200cکالا",
        "rating": 4.4,  # 87.64 / 20
        "rating_count": 2164,
        "image": "https://dkstatics-public.digikala.com/digikala-products/img20109389.jpg?x-oss-process=image/resize,m_lfit,h_300,w_300/quality,q_80",
        "url": "https://www.digikala.com/product/dkp-20109389/",
        "match": "all",
    }
    # cases for the phone: Persian title only, so 'samsung' is missing; 'a07' is in some of them
    case = next(p for p in data["products"] if p["id"] == 20915539)
    assert case["match"] == "some" and case["missing_words"] == ["samsung"]
    assert data["matches"] == {"all": 7, "some": 5, "none": 0} and "note" not in data
    deal = next(p for p in data["products"] if p["id"] == 20915539)
    assert deal["discount_pct"] == 12 and deal["price_before_discount"] == 235500
    # the facets list low-id brands (IBM, ...) and unrelated categories, so they are dropped
    assert "brands" not in data and "categories" not in data
    sent = api.calls[0].url.params
    assert sent["q"] == "samsung a07" and sent["sort"] == "20" and sent["page"] == "1"
    assert sent["price[min]"] == "10000000" and sent["price[max]"] == "600000000"  # Toman -> Rial
    assert sent["brands[0]"] == "18" and sent["has_selling_stock"] == "1"


async def test_dk_search_can_include_out_of_stock(client, api):
    api[SEARCH] = v2(fixture("search.json"))
    await client.call_tool("dk_search", {"query": "samsung", "in_stock_only": False})
    assert "has_selling_stock" not in api.calls[0].url.params


async def test_dk_find_cheapest(client, api):
    api[SEARCH] = v2(fixture("search.json"))
    data = (await client.call_tool("dk_find_cheapest", {"query": "samsung a07", "pages": 2})).structured_content
    # "مناسب برای" cases are dropped; median of the top 5 phones (47,500,000) / 4; the repeated page adds nothing
    assert data["price_floor"] == 11875000 and data["scanned"] == 7 and "note" not in data
    assert [(p["id"], p["price"]) for p in data["products"]] == [
        (20109389, 42503600),
        (20381217, 44518000),
        (20110012, 46811800),
        (21013179, 47500000),
        (20381216, 48377000),
        (20110013, 52960800),
        (20381116, 55002000),
    ]
    assert sorted(c.url.params["page"] for c in api.calls) == ["1", "2"]
    assert all(c.url.params["has_selling_stock"] == "1" for c in api.calls)


async def test_dk_find_cheapest_drops_titles_without_query_words(client, api):
    api[SEARCH] = v2(fixture("search.json"))
    data = (await client.call_tool("dk_find_cheapest", {"query": "zzqxqzzqxq", "pages": 1})).structured_content
    assert data["products"] == [] and data["scanned"] == 0 and "dk_suggest" in data["note"]
    # Persian digits and Latin case are normalised; the English title counts too
    data = (await client.call_tool("dk_find_cheapest", {"query": "SAMSUNG A۰۷", "pages": 1})).structured_content
    assert data["products"][0]["id"] == 20109389


async def test_dk_find_cheapest_needs_every_query_word(client, api):
    body = fixture("search.json")
    body["data"]["products"][0].update(title_fa="گوشی موبایل شیائومی مدل Redmi A3", title_en="")
    api[SEARCH] = v2(body)
    data = (await client.call_tool("dk_find_cheapest", {"query": "گوشی سامسونگ", "pages": 1})).structured_content
    assert 20109389 not in [p["id"] for p in data["products"]] and data["scanned"] == 6 and "note" not in data
    # nothing has every word: fall back to any word, and say so
    data = (await client.call_tool("dk_find_cheapest", {"query": "گوشی هواوی", "pages": 1})).structured_content
    assert data["scanned"] == 7 and "only some" in data["note"]
    # an accessory query keeps the "suitable for" titles
    data = (await client.call_tool("dk_find_cheapest", {"query": "کاور مناسب برای", "pages": 1})).structured_content
    assert data["scanned"] == 5


async def test_dk_find_cheapest_floor_ignores_max_price(client, api):
    def search(request):
        if "price[max]" in request.url.params:  # the price-filtered pages only have the cases
            body = fixture("search.json")
            body["data"]["products"] = body["data"]["products"][7:]
            body["data"]["products"][0]["title_fa"] = "کیف کلاسوری Samsung Galaxy A07"  # no "suitable for"
            return httpx.Response(200, json=v2(body))
        return httpx.Response(200, json=v2(fixture("search.json")))

    api[SEARCH] = search
    data = (
        await client.call_tool("dk_find_cheapest", {"query": "samsung a07", "pages": 1, "max_price": 1000000})
    ).structured_content
    # the floor comes from the unfiltered page (phones), so the case is not "the cheapest samsung a07"
    assert data["price_floor"] == 11875000 and data["products"] == [] and "price range" in data["note"]
    assert len(api.calls) == 2


async def test_dk_find_cheapest_with_min_price(client, api):
    api[SEARCH] = v2(fixture("search.json"))
    data = (
        await client.call_tool(
            "dk_find_cheapest", {"query": "samsung a07", "pages": 1, "min_price": 300000, "limit": 2}
        )
    ).structured_content
    assert data["price_floor"] == 300000 and len(api.calls) == 1
    assert [p["price"] for p in data["products"]] == [42503600, 44518000]
    # the API returns nothing for price[min] alone, so an open upper bound is always sent
    assert (
        api.calls[0].url.params["price[min]"] == "3000000" and api.calls[0].url.params["price[max]"] == "10000000000000"
    )


async def test_dk_suggest(client, api):
    api["/discovery/api/v2/autocomplete"] = fixture("autocomplete.json")
    data = (await client.call_tool("dk_suggest", {"query": "موبایل سامسونگ"})).structured_content
    assert data["keywords"][2] == "موبایل سامسونگ a17" and len(data["keywords"]) == 4
    assert data["categories"][0] == {"keyword": "موبایل سامسونگ", "code": "mobile-phone", "title": "گوشی موبایل"}
    assert len(data["categories"]) == 2 and len(data["trending"]) == 2


async def test_dk_search_reads_the_v2_listing_widget(client, api):
    api[SEARCH] = fixture("search_v2.json")
    data = (await client.call_tool("dk_search", {"query": "موبایل", "in_stock_only": False})).structured_content
    assert (data["total"], data["total_pages"]) == (958, 48)
    assert [p["id"] for p in data["products"]] == [14794189, 21679993, 21660239]
    assert data["products"][0]["price"] == 41459990 and data["products"][0]["image"].startswith("https://")


async def test_dk_categories(client, api):
    api["/v1/category-tree/"] = fixture("category_tree.json")
    found = (await client.call_tool("dk_categories", {"query": "هدفون"})).structured_content
    assert {c["code"] for c in found["categories"]} == {"headphone", "monitor-headphones"}
    # Arabic yeh/kaf in the query still match Persian titles
    phones = (await client.call_tool("dk_categories", {"query": "گوشي موبايل"})).structured_content
    assert {c["code"] for c in phones["categories"]} == {"mobile-phone", "mobile-accessories"}
    children = (await client.call_tool("dk_categories", {"parent_id": 1})).structured_content["categories"]
    assert [c["code"] for c in children] == ["mobile-phone"]
    roots = (await client.call_tool("dk_categories", {})).structured_content["categories"]
    assert [c["code"] for c in roots] == ["donation", "vehicles", "home-and-kitchen", "mobile", "electronic-devices"]
    mobile = next(
        c
        for c in (await client.call_tool("dk_categories", {"query": "mobile"})).structured_content["categories"]
        if c["id"] == 1
    )
    assert mobile["subcategories"] == 1
    assert len(api.calls) == 1  # the 1.7 MB tree is fetched once


async def test_dk_categories_uses_storefront_when_tree_is_gone(client, api):
    root = {"id": 1, "code": "mobile", "title_fa": "موبایل"}
    phone = {"id": 11, "code": "mobile-phone", "title_fa": "گوشی موبایل", "parent_id": 1, "is_leaf": True}
    api["/v1/best-selling/"] = {"status": 200, "data": {"categories": [root]}}
    api["/discovery/api/v1/dynamic-category/1"] = {"status": 200, "data": {"category_id": 1, "category_code": "mobile"}}
    api["/discovery/api/v1/categories/mobile/products"] = {
        "status": 200,
        "data": {"category": root, "sub_categories_best_selling": [phone, {**phone, "id": 12, "parent_id": 6060}]},
    }
    api["/discovery/api/v1/categories/mobile-phone/products"] = {"status": 200, "data": {"category": phone}}
    roots = (await client.call_tool("dk_categories", {})).structured_content
    assert roots == {
        "categories": [{"id": 1, "code": "mobile", "title": "موبایل", "parent_id": None, "subcategories": None}],
        "found": 1,
        "complete": False,
    }
    expected_phone = {"id": 11, "code": "mobile-phone", "title": "گوشی موبایل", "parent_id": 1, "subcategories": 0}
    children = (await client.call_tool("dk_categories", {"parent_id": 1})).structured_content
    assert children == {"categories": [expected_phone], "found": 1, "complete": False}
    unknown = (await client.call_tool("dk_categories", {"parent_id": 999999})).structured_content
    assert unknown == {"categories": [], "found": 0, "complete": False}
    expected = {"categories": [expected_phone], "found": 1, "complete": False}
    exact = (await client.call_tool("dk_categories", {"query": "mobile-phone", "limit": 1})).structured_content
    assert exact == expected

    suggestions = fixture("autocomplete.json")
    suggestions["data"]["auto_complete"].insert(0, {"type": "category", "url": {"url": "/search/category-obsolete/"}})
    api["/discovery/api/v2/autocomplete"] = suggestions
    matching = (await client.call_tool("dk_categories", {"query": "موبایل سامسونگ", "limit": 1})).structured_content
    assert matching == expected


async def test_dk_category_products_unsellable_cards(client, api):
    api[PHONES] = fixture("category_products.json")
    data = (
        await client.call_tool("dk_category_products", {"category_code": "mobile-phone", "in_stock_only": False})
    ).structured_content
    assert data["total"] == 4026
    p = data["products"][0]
    # null fields and a zero rating count are left out of cards
    assert {k: v for k, v in p.items() if k not in ("image", "url")} == {
        "id": 22667973,
        "title": p["title"],
        "brand": "اپل",
        "in_stock": False,
    }
    assert p["url"].endswith("dkp-22667973/") and p["image"].startswith("https://") and "brands" not in data
    assert api.calls[0].url.params["sort"] == "22"


async def test_dk_category_products_feature_filters(client, api):
    api[PHONES] = fixture("category_products.json")
    args = {
        "category_code": "mobile-phone",
        "attributes": {"2226": [19239], "2251": [19515, 19516]},  # Android; two storage sizes
        "colors": [1],
        "seller_type": "digikala",
        "fast_delivery": True,
        "ready_to_ship": True,
    }
    assert not (await client.call_tool("dk_category_products", args)).is_error
    sent = api.calls[0].url.params
    assert sent["attributes[2226][0]"] == "19239"
    assert (sent["attributes[2251][0]"], sent["attributes[2251][1]"]) == ("19515", "19516")
    assert sent["color_palettes[0]"] == "1" and sent["seller_types[0]"] == "digikala"
    assert sent["has_jet_shipment_by_seller_or_digikala"] == "1" and sent["has_ready_to_shipment"] == "1"


@pytest.mark.parametrize("brand_code", [None, "xiaomi"])
async def test_dk_filters_for_a_category(client, api, brand_code):
    path = "/discovery/api/v1/categories/mobile-phone/brands/xiaomi/products" if brand_code else PHONES
    api[path] = fixture("category_filters.json")
    args = {"category_code": "mobile-phone", "brand_code": brand_code}
    result = await client.call_tool("dk_filters", args)
    assert not result.is_error, result.content[0].text
    data = result.structured_content
    assert data["total"] == 4031
    assert data["price_range"] == {"min": 0, "max": 579999000}  # Rial / 10
    os_ = data["attributes"][0]
    assert (os_["id"], os_["title"]) == (2226, "سیستم عامل")
    assert os_["values"]["Android"] == 19239 and "value_count" not in os_
    assert data["colors"]["صورتی"] == 1
    assert data["seller_types"] == ["trusted", "digikala"] and data["fast_delivery_available"] is True
    assert "categories" not in data
    if brand_code:
        assert "brands" not in data
    else:
        assert data["brands"]["archos"] == 62


async def test_dk_filters_one_attribute_and_cap(client, api, monkeypatch):
    api[PHONES] = fixture("category_filters.json")
    monkeypatch.setattr(catalog, "FILTER_VALUES", 2)
    data = (await client.call_tool("dk_filters", {"category_code": "mobile-phone"})).structured_content
    # an alphabetical list cut short would hide common values, so a long one only gives its count
    assert data["attributes"][0] == {"id": 2226, "title": "سیستم عامل", "value_count": 4}
    assert data["attributes"][2]["values"] == {"فاقد پشتیبانی از کارت حافظه": 31362, "microSD": 19520}  # 2: listed
    one = (
        await client.call_tool("dk_filters", {"category_code": "mobile-phone", "attribute_id": 2226})
    ).structured_content
    assert one["title"] == "سیستم عامل" and len(one["values"]) == 4  # every value, not cut
    missing = await client.call_tool("dk_filters", {"category_code": "mobile-phone", "attribute_id": 1})
    assert missing.is_error and "No attribute 1" in missing.content[0].text


async def test_dk_filters_for_a_query(client, api):
    api[SEARCH] = fixture("search_v2.json")
    data = (await client.call_tool("dk_filters", {"query": "موبایل"})).structured_content
    assert list(data["categories"]) == ["doll-house", "brush-and-makeup-accesories", "stabilizer-gimbal"]
    assert "brands" not in data  # the search's brand facet is not the query's brands
    assert data["seller_types"] == ["official", "trusted", "digikala", "roosta"]
    assert data["total"] == 958 and data["fast_delivery_available"]
    # v2 lists attributes as attribute_<id> keys
    assert next(a for a in data["attributes"] if a["id"] == 2251)["values"]["256 گیگابایت"] == 19476
    assert next(a for a in data["attributes"] if a["id"] == 2226)["values"]["Android"] == 19239
    assert api.calls[0].url.params["q"] == "موبایل"


async def test_dk_filters_needs_a_category_or_query(client, api):
    result = await client.call_tool("dk_filters", {})
    assert result.is_error and not api.calls


async def test_dk_best_for_budget(client, api):
    api[SEARCH] = v2(fixture("budget_search.json"))
    data = (
        await client.call_tool("dk_best_for_budget", {"query": "هدفون بی سیم", "max_price": 5000000})
    ).structured_content
    # only titles with every word (most 'هدفون بلوتوثی' ones are out); mean of the 6 ratings = 21.8 / 6
    assert data["candidates"] == 6 and data["skipped_few_ratings"] == 0 and data["average_rating"] == 3.63
    assert [p["id"] for p in data["picks"]] == [15556320, 9053401, 11477591, 5112620, 6454441, 19019009]
    top = data["picks"][0]
    assert (top["rating"], top["rating_count"], top["weighted_rating"]) == (4.0, 68, 3.92)  # (20*3.633 + 4*68) / 88
    assert top["price"] == 950000 and top["budget_used_pct"] == 19
    # both 3.8, but 3129 ratings hold their score better than 142 ratings
    assert [p["weighted_rating"] for p in data["picks"][1:3]] == [3.8, 3.78]
    budget = api.calls[0].url.params
    assert budget["price[max]"] == "50000000" and budget["has_selling_stock"] == "1"
    assert "price[max]" not in api.calls[-1].url.params  # the unfiltered call for the accessory floor


async def test_dk_best_for_budget_min_ratings_and_empty(client, api):
    api[SEARCH] = v2(fixture("budget_search.json"))
    args = {"query": "هدفون بی سیم", "max_price": 5000000, "min_ratings": 100}
    data = (await client.call_tool("dk_best_for_budget", args)).structured_content
    assert data["skipped_few_ratings"] == 2 and len(data["picks"]) == 4  # 65 and 68 ratings dropped
    data = (await client.call_tool("dk_best_for_budget", {**args, "max_price": 1000})).structured_content
    assert data["picks"] == [] and "note" in data


async def test_dk_best_for_budget_by_category(client, api):
    api["/discovery/api/v1/categories/headphone/products"] = fixture("budget_search.json")
    args = {"category_code": "headphone", "max_price": 5000000, "pages": 1}
    data = (await client.call_tool("dk_best_for_budget", args)).structured_content
    assert data["candidates"] == 12  # no title check when browsing a category
    assert len(api.calls) == 1 and api.calls[0].url.params["price[max]"] == "50000000"


async def test_fetch_reuses_a_recent_answer(client, api):
    api[SEARCH] = v2(fixture("search.json"))
    for _ in range(2):
        await client.call_tool("dk_search", {"query": "samsung a07"})
    assert len(api.calls) == 1


async def test_dk_category_products_one_brand(client, api):
    api["/discovery/api/v1/categories/mobile-phone/brands/xiaomi/products"] = fixture("category_products.json")
    result = await client.call_tool("dk_category_products", {"category_code": "mobile-phone", "brand_code": "xiaomi"})
    assert not result.is_error and len(api.calls) == 1


async def test_dk_category_products_accepts_real_odd_codes(client, api):
    path = "/discovery/api/v1/categories/finger_food/products"
    api[path] = fixture("category_products.json")
    result = await client.call_tool("dk_category_products", {"category_code": "finger_food"})
    assert not result.is_error and api.calls[0].url.path == path


async def test_dk_brand_products(client, api):
    body = fixture("brand_products.json")
    body["data"]["brand"] = {"id": 18, "code": "samsung", "title_fa": "سامسونگ", "title_en": "Samsung"}
    api["/v1/brands/samsung/"] = body
    data = (
        await client.call_tool("dk_brand_products", {"brand_code": "samsung", "sort": "best_selling", "page": 2})
    ).structured_content
    assert data["brand"] == {"id": 18, "code": "samsung", "title": "سامسونگ"}
    assert [p["id"] for p in data["products"]] == [20490694, 20109389, 21660239]
    assert data["products"][2]["price"] == 138367100
    assert api.calls[0].url.params["sort"] == "7" and api.calls[0].url.params["page"] == "2"


async def test_dk_seller(client, api):
    api["/discovery/api/v1/sellers/CGDG9/products"] = fixture("seller.json")
    args = {"seller_code": "CGDG9", "sort": "cheapest", "page": 2}
    result = await client.call_tool("dk_seller", args)
    assert not result.is_error, result.content[0].text
    data = result.structured_content
    assert data["seller"] == {
        "code": "CGDG9",
        "title": "اسمارت تکنولوژی قشم",
        "rating": 4.4,  # 87 / 20 = 4.35, rounded half-up like the site
        "rating_count": 82197,
        "grade": "عالی",
        "on_time_shipping_pct": 99.9,
        "no_cancellation_pct": 99.9,
        "no_return_pct": 99.9,
        "member_for": "6 سال و 2 ماه",
        "is_trusted": True,
        "is_official": False,
        "url": "https://www.digikala.com/seller/CGDG9/",
    }
    assert data["total"] == 135 and data["products"][0]["price"] == 3820000
    assert len(api.calls) == 1
    assert dict(api.calls[0].url.params) == {"sort": "20", "page": "2", "has_selling_stock": "1"}


@pytest.mark.parametrize(("sort", "sort_id"), [("biggest_discount", 26), ("best_selling", 4), ("most_viewed", 7)])
async def test_dk_deals(client, api, sort, sort_id):
    deals = fixture("deals.json")["data"]
    for product in deals["products"]:
        legacy_price = product.pop("default_variant")["price"]
        product["price"] = {
            key: legacy_price[key] for key in ("selling_price", "rrp_price", "discount_percent", "is_incredible")
        }
        product["price"]["discount_timer"] = 6978
        product["image"] = {"url": product.pop("images")["main"]["url"][0]}
    deals["products"][-1]["status"] = "in_supply"
    api["/amazing/v1/page/0"] = v2({"data": deals})
    args = {"query": "هدفون", "sort": sort, "min_price": 500000, "max_price": 3000000}
    data = (await client.call_tool("dk_deals", args)).structured_content
    assert data["total"] == 1447 and data["page"] == 1 and data["total_pages"] == 73
    assert [p["id"] for p in data["products"]] == [22563640]
    first = data["products"][0]
    assert first["discount_pct"] == 90 and first["price"] == 2399990 and first["price_before_discount"] == 24000000
    assert "deal_ends" not in first and "on this page" in data["note"]
    sent = api.calls[0].url.params
    assert sent["sort"] == str(sort_id) and sent["no_widgets"] == "1" and sent["page"] == "1" and "q" not in sent
    assert sent["price[min]"] == "5000000" and sent["price[max]"] == "30000000"


async def test_dk_deals_supermarket(client, api):
    api["/fresh/v1/incredible-offers/products/"] = fixture("fresh_deals.json")
    fresh = (
        await client.call_tool("dk_deals", {"store": "supermarket", "query": "شیر", "sort": "cheapest"})
    ).structured_content
    assert fresh["total"] == 128 and fresh["products"][0]["price"] == 346500
    assert api.calls[0].url.path == "/fresh/v1/incredible-offers/products/" and api.calls[0].url.params["q"] == "شیر"


async def test_dk_best_sellers(client, api):
    api["/v1/best-selling/"] = fixture("best_selling.json")
    data = (await client.call_tool("dk_best_sellers", {"category_id": 1, "limit": 2})).structured_content
    assert [p["id"] for p in data["products"]] == [15572856, 20109389]
    assert data["categories"][0] == {"id": 1, "code": "mobile", "title": "موبایل"}
    assert api.calls[0].url.params["category_id"] == "1"


async def test_dk_best_sellers_leaf_category(client, api):
    api["/v1/best-selling/"] = lambda r: httpx.Response(400, json={"status": 400, "message": "not main category"})
    result = await client.call_tool("dk_best_sellers", {"category_id": 11})
    assert result.is_error and "dk_categories() with no arguments" in result.content[0].text


async def test_dk_fresh_search(client, api):
    body = fixture("fresh_search.json")
    body["data"]["products"][1].update(status="in_supply", default_variant=[])  # listed but not sellable
    api["/fresh/v1/search/"] = body
    api["/fresh/v1/categories/dairy/search/"] = fixture("fresh_category.json")
    found = (await client.call_tool("dk_fresh_search", {"query": "شیر", "sort": "cheapest"})).structured_content
    assert [p["price"] for p in found["products"]] == [28000, 40600] and found["subcategories"] == []
    assert api.calls[0].url.params["sort"] == "20"

    # category_code wins over query and lists the sub-categories
    browsed = (await client.call_tool("dk_fresh_search", {"query": "شیر", "category_code": "dairy"})).structured_content
    assert browsed["total"] == 2791
    assert browsed["subcategories"][0] == {"code": "breakfast-cheese", "title": "پنیر صبحانه"}
    assert "q" not in api.calls[1].url.params

    # a query lists no sub-categories: on a miss the API sends all ~200 Fresh categories
    api["/fresh/v1/search/"] = fixture("fresh_category.json")
    missed = (await client.call_tool("dk_fresh_search", {"query": "zzqxqzzqxq"})).structured_content
    assert missed["subcategories"] == []

    empty = await client.call_tool("dk_fresh_search", {})
    assert empty.is_error and "category_code" in empty.content[0].text


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("dk_category_products", {"category_code": "../x"}),
        ("dk_category_products", {"category_code": "a/b"}),
        ("dk_seller", {"seller_code": "a/b"}),
        ("dk_search", {"query": "x"}),
        ("dk_search", {"query": "phone", "page": 0}),
        ("dk_search", {"query": "phone", "brand_ids": [1, 2, 3, 4, 5, 6]}),
        ("dk_search", {"query": "phone", "sort": "random"}),
        ("dk_find_cheapest", {"query": "phone", "pages": 9}),
    ],
)
async def test_bad_input_rejected_before_any_call(client, api, name, args):
    result = await client.call_tool(name, args)
    assert result.is_error and not api.calls


async def test_dk_categories_cut_by_the_budget_still_loads_the_tree(client, monkeypatch):
    import asyncio

    from digikala_mcp import http

    calls = []

    async def slow_tree(request):
        calls.append(request)
        await asyncio.sleep(0.3)
        return httpx.Response(200, json=fixture("category_tree.json"))

    monkeypatch.setattr(http, "CALL_BUDGET", 0.1)
    http.set_transport(httpx.MockTransport(slow_tree))
    assert (await client.call_tool("dk_categories", {"query": "هدفون"})).is_error
    await asyncio.sleep(0.4)  # the shielded download finishes in the background
    found = (await client.call_tool("dk_categories", {"query": "هدفون"})).structured_content
    assert {c["code"] for c in found["categories"]} == {"headphone", "monitor-headphones"} and len(calls) == 1
