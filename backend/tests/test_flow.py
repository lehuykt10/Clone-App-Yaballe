import asyncio
import base64
import hashlib
import json

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from jobs.monitor import monitor_due
from tests.conftest import FakeWorld, connect, publish

PID = "1005001234567890"


def sale(sku, order_id="12-345", price="30.00", **extra):
    return {"orderId": order_id, "orderPaymentStatus": "PAID", "buyer": {"username": "bob"},
            "cancelStatus": {"cancelState": "NONE_REQUESTED"},
            "lineItems": [{"lineItemId": f"L{order_id}", "sku": sku, "title": "Cat Brush", "quantity": 1,
                           "lineItemCost": {"value": price, "currency": "USD"}}],
            "fulfillmentStartInstructions": [{"shippingStep": {"shipTo": {
                "fullName": "Bob B", "primaryPhone": {"phoneNumber": "+1 202 555 0123"},
                "contactAddress": {"addressLine1": "1 Main", "city": "Austin", "stateOrProvince": "TX",
                                   "postalCode": "73301", "countryCode": "US"}}}}], **extra}


def test_import_and_publish_multi_variation(client, world):
    lid, item = publish(client)
    assert item["status"] == "active", item["error"]
    assert item["ebay_item_id"] == "1100"
    assert item["title"] == "Cat Brush Tool"
    red = item["variants"][0]
    # cost 10 + 2 shipping; profit 3.60 + 1; (12 + 4.6 + .4) / .864 = 19.68
    assert red["price"] == 19.99 and red["options"] == {"Color": "Red"} and red["quantity"] == 2
    group = world.sent("PUT .*inventory_item_group")[0]
    assert group["variesBy"]["specifications"] == [{"name": "Color", "values": ["Red", "Blue"]}]
    assert len(group["variantSKUs"]) == 2
    assert "title" not in world.sent("PUT .*inventory_item/")[0]["product"]
    offer = world.sent("POST .*/offer$")[0]
    assert offer["pricingSummary"]["price"] == {"value": "19.99", "currency": "USD"}
    assert offer["merchantLocationKey"].startswith("dp-")
    # a second publish of a live listing does nothing
    assert client.post("/api/listings/publish", json={"ids": [lid]}).status_code == 400


def test_single_warehouse_is_used(client, world):
    world.skus = [FakeWorld.sku("1", "Red", "10.00", 9), FakeWorld.sku("9", "Red", "14.00", 9, "United States")]
    _, item = publish(client)
    assert [v["source_price"] for v in item["variants"]] == [14.0]
    assert world.sent("POST .*/offer-0/publish")


def test_unknown_freight_is_never_treated_as_free(client, world):
    world.freight = []
    account = connect(client)
    r = client.post("/api/listings/import", json={"account_id": account, "text": PID})
    item = client.get(f"/api/listings/{r.json()['data']['created'][0]}").json()["data"]
    assert item["status"] == "error" and "vận chuyển" in item["error"]


def test_vero_must_be_acknowledged(client, world):
    client.put("/api/settings", json={**client.get("/api/settings").json()["data"]["prefs"], "blocked_words": ["brush"]})
    _, item = publish(client)
    assert item["status"] == "error" and "VeRO" in item["error"]
    assert not world.sent("PUT .*inventory_item")


def test_monitor_reprices_zeroes_and_restores(client, world):
    lid, _ = publish(client)

    def check():
        r = client.post(f"/api/listings/{lid}/check")
        return r, client.get(f"/api/listings/{lid}").json()["data"]

    check()
    assert not world.sent("bulk_update")  # nothing changed, nothing sent

    world.skus[0]["offer_sale_price"] = "13.00"
    world.skus[1]["sku_available_stock"] = 0
    _, item = check()
    assert [v["quantity"] for v in item["variants"]] == [2, 0]
    assert item["variants"][0]["price"] == 24.99
    assert len(world.sent("bulk_update")[0]["requests"]) == 2

    world.skus.pop(0)  # variation removed at the source
    _, item = check()
    assert item["status"] == "out_of_stock"

    world.skus = [FakeWorld.sku("1", "Red", "13.00", 40)]
    _, item = check()
    assert item["status"] == "active" and item["variants"][0]["quantity"] == 2


def test_monitor_ignores_suspicious_drop_and_retries_ebay_failures(client, world):
    lid, before = publish(client)
    world.skus[0]["offer_sale_price"] = "0.10"
    client.post(f"/api/listings/{lid}/check")
    item = client.get(f"/api/listings/{lid}").json()["data"]
    assert item["variants"][0]["price"] == before["variants"][0]["price"]
    assert "suspicious_price" in [e["kind"] for e in item["events"]]

    world.skus[0]["offer_sale_price"] = "20.00"
    red = world.sent("POST .*/offer$")[0]["sku"]
    world.reject_skus = {red}
    assert client.post(f"/api/listings/{lid}/check").status_code == 502
    item = client.get(f"/api/listings/{lid}").json()["data"]
    assert item["variants"][0]["price"] == before["variants"][0]["price"]  # still what eBay shows
    world.reject_skus = set()
    assert client.post(f"/api/listings/{lid}/check").status_code == 200
    assert client.get(f"/api/listings/{lid}").json()["data"]["variants"][0]["price"] > 29


def test_locked_price_survives_monitor(client, world):
    lid, item = publish(client)
    keep = ("description", "images", "aspects", "category_id", "category_name", "vero_ack", "monitor_enabled")
    body = {k: item[k] for k in keep} | {"title": item["ebay_title"], "variants": [
        {"id": v["id"], "enabled": True, "price": 25.5, "price_locked": True} for v in item["variants"]]}
    assert client.put(f"/api/listings/{lid}", json=body).status_code == 200
    assert world.sent("bulk_update")[0]["requests"][0]["offers"][0]["price"]["value"] == "25.50"
    world.skus[0]["offer_sale_price"] = "40.00"
    client.post(f"/api/listings/{lid}/check")
    item = client.get(f"/api/listings/{lid}").json()["data"]
    assert item["variants"][0]["price"] == 25.5
    assert "loss" in [e["kind"] for e in item["events"]]


def test_monitor_job_respects_interval(client, world):
    publish(client)
    assert asyncio.run(monitor_due()) == 0  # just published


def test_order_to_tracking(client, world):
    lid, _ = publish(client)
    sku = world.sent("POST .*/offer$")[0]["sku"]
    world.ebay_orders = [sale(sku)]
    assert client.post("/api/orders/sync").json()["data"]["new"] == 1
    assert client.post("/api/orders/sync").json()["data"]["new"] == 0
    assert client.get(f"/api/listings/{lid}").json()["data"]["variants"][0]["quantity"] == 1
    order = client.get("/api/orders").json()["data"][0]
    assert order["ship_to"]["city"] == "Austin"

    assert client.post(f"/api/orders/{order['id']}/place", json={}).status_code == 200
    sent = json.loads(world.sent("ALI aliexpress.ds.order.create")[0]["param_place_order_request4_open_api_d_t_o"])
    assert sent["logistics_address"]["mobile_no"] == "2025550123"
    assert sent["product_items"][0] == {"product_id": int(PID), "sku_attr": "14:1#Red", "product_count": 1,
                                        "logistics_service_name": "CAINIAO"}
    # never twice
    assert client.post(f"/api/orders/{order['id']}/place", json={}).status_code == 409
    assert len(world.sent("ALI aliexpress.ds.order.create")) == 1

    assert client.post(f"/api/orders/{order['id']}/tracking", json={}).status_code == 404
    world.logistics = [{"logistics_no": "LP-00123", "logistics_service": "CAINIAO"}]
    assert client.post(f"/api/orders/{order['id']}/tracking", json={}).status_code == 200
    assert world.sent("shipping_fulfillment")[0]["trackingNumber"] == "LP00123"
    order = client.get("/api/orders").json()["data"][0]
    assert order["status"] == "shipped" and order["profit"] == 13.52  # 30 - 12 - 4.08 - 0.40


def test_unclear_order_result_blocks_reordering(client, world):
    publish(client)
    world.ebay_orders = [sale(world.sent("POST .*/offer$")[0]["sku"])]
    client.post("/api/orders/sync")
    oid = client.get("/api/orders").json()["data"][0]["id"]
    world.place_result = httpx.ReadTimeout("slow")
    assert client.post(f"/api/orders/{oid}/place", json={}).status_code == 502
    assert client.get("/api/orders").json()["data"][0]["status"] == "check"
    world.place_result = {"is_success": True, "order_list": [1]}
    assert client.post(f"/api/orders/{oid}/place", json={}).status_code == 409
    assert len(world.sent("ALI aliexpress.ds.order.create")) == 1


def test_loss_and_cancelled_orders_are_stopped(client, world):
    publish(client)
    sku = world.sent("POST .*/offer$")[0]["sku"]
    world.ebay_orders = [sale(sku, "A", "5.00"), sale(sku, "B")]
    client.post("/api/orders/sync")
    ids = {o["ebay_order_id"]: o["id"] for o in client.get("/api/orders").json()["data"]}
    assert client.post(f"/api/orders/{ids['A']}/place", json={}).status_code == 422
    world.ebay_orders[1]["cancelStatus"]["cancelState"] = "IN_PROGRESS"
    assert client.post(f"/api/orders/{ids['B']}/place", json={"accept_loss": True}).status_code == 409
    assert not world.sent("ALI aliexpress.ds.order.create")


def test_users_cannot_touch_each_other(client, world):
    lid, _ = publish(client)
    client.post("/api/auth/register", json={"email": "other@example.com", "password": "password123"})
    assert client.get(f"/api/listings/{lid}").status_code == 404
    assert client.delete(f"/api/listings/{lid}").status_code == 404
    assert client.post("/api/listings/publish", json={"ids": [lid]}).status_code == 400
    client.post("/api/auth/logout")
    assert client.get("/api/listings").status_code == 401


def test_demo_flow_and_csv_guard(client, world):
    client.post("/api/ebay/demo")
    account = client.get("/api/connections").json()["data"]["ebay_accounts"][0]["id"]
    r = client.post("/api/listings/import", json={"account_id": account, "text": " ".join(f"100500000000{i}" for i in range(4))})
    ids = r.json()["data"]["created"]
    client.post("/api/listings/publish", json={"ids": ids})
    assert client.get("/api/listings?status=active").json()["meta"]["total"] == 4
    assert client.post("/api/listings/export", json={"ids": ids}).status_code == 400
    assert client.post("/api/orders/demo").status_code == 200
    oid = client.get("/api/orders").json()["data"][0]["id"]
    assert client.post(f"/api/orders/{oid}/place", json={"accept_loss": True}).status_code == 200
    assert client.post(f"/api/orders/{oid}/tracking", json={}).status_code == 200
    assert client.get("/api/dashboard").json()["data"]["orders"] == {"shipped": 1}
    assert not world.calls  # demo never talks to the outside


def test_csv_export(client, world):
    lid, _ = publish(client)
    r = client.post("/api/listings/export", json={"ids": [lid]})
    lines = r.text.splitlines()
    assert "SiteID=US" in lines[0] and "Color=Red;Blue" in r.text and "Color=Blue" in lines[-1]


def test_account_deletion(client, world):
    publish(client)
    world.ebay_orders = [sale(world.sent("POST .*/offer$")[0]["sku"])]
    client.post("/api/orders/sync")
    got = client.get("/api/ebay/account-deletion?challenge_code=abc").json()["challengeResponse"]
    assert got == hashlib.sha256(b"abcverify-mehttp://localhost:3000/api/ebay/account-deletion").hexdigest()

    key = ec.generate_private_key(ec.SECP256R1())
    der = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    world.public_key = f"-----BEGIN PUBLIC KEY-----{base64.b64encode(der).decode()}-----END PUBLIC KEY-----"
    body = json.dumps({"notification": {"data": {"username": "bob"}}}).encode()

    def header(signature):
        return {"x-ebay-signature": base64.b64encode(json.dumps(
            {"kid": "k-1", "signature": base64.b64encode(signature).decode()}).encode()).decode()}

    url = "/api/ebay/account-deletion"
    assert client.post(url, content=body, headers=header(b"forged")).status_code == 412
    assert client.post(url, content=body).status_code == 412
    assert client.get("/api/orders").json()["data"][0]["ship_to"]
    assert client.post(url, content=body, headers=header(key.sign(body, ec.ECDSA(hashes.SHA1())))).status_code == 200
    assert client.get("/api/orders").json()["data"][0]["ship_to"] is None


def test_oauth_state_is_bound_to_user(client, world):
    state = httpx.URL(client.get("/api/ebay/connect").json()["data"]["url"]).params["state"]
    client.post("/api/auth/register", json={"email": "victim@example.com", "password": "password123"})
    r = client.get("/api/ebay/callback", params={"code": "x", "state": state}, follow_redirects=False)
    assert "error=ebay" in r.headers["location"]


def test_publish_recovers_an_existing_offer(client, world):
    world.offer_error = True
    lid, item = publish(client)
    assert item["status"] == "error" and "offer refused" in item["error"]
    world.existing_offers = [{"offerId": "old-1"}]
    client.post("/api/listings/publish", json={"ids": [lid]})
    assert client.get(f"/api/listings/{lid}").json()["data"]["status"] == "active"
    assert world.sent("PUT .*/offer/old-1")
