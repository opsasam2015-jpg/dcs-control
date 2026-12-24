"""Bagages : franchise, excédent, étiquette, BSM."""
import time

from tests.conftest import FLIGHT


def pax_doc(mongo, pax_id):
    f = mongo.flights.find_one({"_id": FLIGHT})
    return next(p for p in f["passengers"] if p["pax_id"] == pax_id)


def bags_url(pax_id):
    return f"/flights/{FLIGHT}/passengers/{pax_id}/bags"


def wait_messages(mongo, **flt):
    for _ in range(30):
        msgs = list(mongo.messages.find({"flight_id": FLIGHT, **flt}))
        if msgs:
            return msgs
        time.sleep(0.1)
    return []


def test_bag_within_allowance(client, checkin, mongo):
    checkin("PAX_9813", "14C")  # MARTIN, cabine Y, aucun bagage
    mongo.messages.delete_many({"flight_id": FLIGHT})
    r = client.post(bags_url("PAX_9813"), json={"weight_kg": 20})
    assert r.status_code == 200, r.text
    bag = r.json()["bag"]
    assert len(bag["tag_number"]) == 10 and bag["tag_number"].startswith("0001")
    assert bag["status"] == "TAGGED" and bag["excess_paid"] == 0
    assert bag["tag_number"] in r.json()["btp"] and "JFK" in r.json()["btp"]
    assert pax_doc(mongo, "PAX_9813")["bags"][0]["tag_number"] == bag["tag_number"]
    bsm = wait_messages(mongo, type="BSM")
    assert len(bsm) == 1 and bag["tag_number"] in bsm[0]["body"] and bsm[0]["action"] == "ADD"


def test_extra_piece_requires_confirmation(client, checkin, mongo):
    checkin("PAX_9813", "14C")
    client.post(bags_url("PAX_9813"), json={"weight_kg": 20})
    r = client.post(bags_url("PAX_9813"), json={"weight_kg": 15})
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["code"] == "EXCESS_BAGGAGE" and d["amount"] == 100 and d["charges"][0]["code"] == "EXTRA_PIECE"
    assert len(pax_doc(mongo, "PAX_9813")["bags"]) == 1  # rien ajouté sans confirmation
    r = client.post(bags_url("PAX_9813"), json={"weight_kg": 15, "accept_excess": True})
    assert r.status_code == 200 and r.json()["bag"]["excess_paid"] == 100
    assert r.json()["baggage"]["total"] == 100


def test_overweight_and_too_heavy(client, checkin):
    checkin("PAX_9813", "14C")
    r = client.post(bags_url("PAX_9813"), json={"weight_kg": 25})
    assert r.status_code == 409 and r.json()["detail"]["charges"][0]["code"] == "OVERWEIGHT"
    assert client.post(bags_url("PAX_9813"), json={"weight_kg": 33}).status_code == 422
    checkin("PAX_9814", "2A")  # BERNARD, cabine J : 2 x 32 kg inclus
    assert client.post(bags_url("PAX_9814"), json={"weight_kg": 30}).status_code == 200
    assert client.post(bags_url("PAX_9814"), json={"weight_kg": 31}).status_code == 200


def test_bag_requires_checked_in_passenger(client):
    assert client.post(bags_url("PAX_9813"), json={"weight_kg": 10}).status_code == 409
    assert client.post(bags_url("NOPE"), json={"weight_kg": 10}).status_code == 404
    assert client.post(bags_url("PAX_9813"), json={"weight_kg": 0}).status_code == 422


def test_remove_bag_sends_bsm_delete(client, checkin, mongo):
    checkin("PAX_9813", "14C")
    tag = client.post(bags_url("PAX_9813"), json={"weight_kg": 20}).json()["bag"]["tag_number"]
    time.sleep(0.3)
    mongo.messages.delete_many({"flight_id": FLIGHT})
    r = client.delete(f"{bags_url('PAX_9813')}/{tag}")
    assert r.status_code == 200
    assert pax_doc(mongo, "PAX_9813")["bags"] == []
    bsm = wait_messages(mongo, type="BSM")
    assert bsm[0]["body"].startswith("BSM\nDEL") and tag in bsm[0]["body"]
    assert client.delete(f"{bags_url('PAX_9813')}/{tag}").status_code == 404


def test_loaded_bag_cannot_be_removed(client, checkin, mongo):
    checkin("PAX_9813", "14C")
    tag = client.post(bags_url("PAX_9813"), json={"weight_kg": 20}).json()["bag"]["tag_number"]
    mongo.flights.update_one({"_id": FLIGHT, "passengers.1.pax_id": "PAX_9813"},
                             {"$set": {"passengers.1.bags.0.status": "LOADED"}})
    assert client.delete(f"{bags_url('PAX_9813')}/{tag}").status_code == 409


def test_label_reprint_and_listing(client, checkin):
    checkin("PAX_9813", "14C")
    tag = client.post(bags_url("PAX_9813"), json={"weight_kg": 20}).json()["bag"]["tag_number"]
    assert tag in client.get(f"{bags_url('PAX_9813')}/{tag}/label").json()["btp"]
    listing = client.get(bags_url("PAX_9813")).json()
    assert listing["baggage"]["allowance"] == {"pieces": 1, "max_kg": 23} and listing["baggage"]["pieces"] == 1


def test_tag_numbers_are_unique(client, checkin):
    checkin("PAX_9814", "2A")
    t1 = client.post(bags_url("PAX_9814"), json={"weight_kg": 10}).json()["bag"]["tag_number"]
    t2 = client.post(bags_url("PAX_9814"), json={"weight_kg": 10}).json()["bag"]["tag_number"]
    assert t1 != t2
