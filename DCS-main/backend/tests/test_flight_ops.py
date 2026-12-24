"""Fermeture, départ, messages de fin de vol, verrouillage après départ."""
from app.core.iata_parser import generate_bcbp
from tests.conftest import FLIGHT

FLT = {"flight_number": "AA123", "origin": "DFW", "destination": "JFK", "departure_date": "2026-12-11"}


def flight(mongo):
    return mongo.flights.find_one({"_id": FLIGHT})


def pax_doc(mongo, pax_id):
    return next(p for p in flight(mongo)["passengers"] if p["pax_id"] == pax_id)


def post(client, path, **body):
    return client.post(f"/flights/{FLIGHT}/{path}", json=body or None)


def board_by_card(client, mongo, pax_id):
    p = pax_doc(mongo, pax_id)
    return post(client, "boarding", bcbp=generate_bcbp(FLT, p, p["seat"], p["seq_number"]))


def test_close_and_reopen(client, checkin, mongo):
    assert post(client, "close").status_code == 200 and flight(mongo)["status"] == "CLOSED"
    assert post(client, "close").status_code == 409
    r = checkin("PAX_9813", "20C")
    assert r.status_code == 409 and "Enregistrement fermé" in r.json()["detail"]
    assert post(client, "reopen").status_code == 200 and flight(mongo)["status"] == "OPEN"
    assert post(client, "reopen").status_code == 409


def test_seat_change_allowed_at_gate_when_closed(client, checkin, mongo):
    checkin("PAX_9812", "12B")
    post(client, "close")
    assert checkin("PAX_9812", "13A").status_code == 200
    assert pax_doc(mongo, "PAX_9812")["seat"] == "13A"


def test_depart_requires_closed_flight(client):
    r = post(client, "depart")
    assert r.status_code == 409 and "Fermez" in r.json()["detail"]


def test_depart_with_missing_passengers(client, checkin, mongo):
    checkin("PAX_9812", "12B")          # DUPONT : 1 bagage, embarquera
    checkin("PAX_9813", "20C")          # MARTIN : ne se présente pas
    client.post(f"/flights/{FLIGHT}/passengers/PAX_9813/bags", json={"weight_kg": 20})
    board_by_card(client, mongo, "PAX_9812")
    post(client, "close")

    r = post(client, "depart")
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["code"] == "MISSING_PASSENGERS" and [m["name"] for m in d["missing"]] == ["MARTIN/LEA"]
    assert flight(mongo)["status"] == "CLOSED"

    mongo.messages.delete_many({"flight_id": FLIGHT})
    r = post(client, "depart", offload_missing=True)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["offloaded"] == ["MARTIN/LEA"] and body["boarded"] == 1
    assert body["bags_loaded"] == 1 and body["bags_offloaded"] == 1
    f = flight(mongo)
    assert f["status"] == "DEPARTED" and f["seat_map"]["20C"]["status"] == "AVAILABLE"
    martin = pax_doc(mongo, "PAX_9813")
    assert martin["acceptance_status"] == "OFFLOADED" and martin["seat"] is None
    assert martin["bags"][0]["status"] == "OFFLOADED"
    assert pax_doc(mongo, "PAX_9812")["bags"][0]["status"] == "LOADED"
    types = [m["type"] for m in mongo.messages.find({"flight_id": FLIGHT})]
    assert types.count("BSM") == 1 and {"LDM", "PSM", "PTM"} <= set(types)
    assert "PAX/1 BAG/1" in body["messages"]["LDM"]
    assert "NIL" in body["messages"]["PTM"]  # MARTIN (correspondance) a été débarquée


def test_final_messages_content(client, checkin, mongo):
    checkin("PAX_9813", "20C")
    checkin("PAX_9814", "2A")
    board_by_card(client, mongo, "PAX_9813")
    board_by_card(client, mongo, "PAX_9814")
    post(client, "close")
    m = post(client, "depart").json()["messages"]
    assert "JFK WCHR 1" in m["PSM"] and "BERNARD/CLAIRE 2A" in m["PSM"]
    assert "AA456/11 BOS 1/0 MARTIN/LEA" in m["PTM"]
    assert "J1/Y1" in m["LDM"]


def test_everything_locked_after_departure(client, checkin, mongo):
    checkin("PAX_9812", "12B")
    board_by_card(client, mongo, "PAX_9812")
    post(client, "close")
    post(client, "depart")
    assert checkin("PAX_9813", "20C").status_code == 409
    assert checkin("PAX_9812", "13A").status_code == 409
    assert client.post(f"/flights/{FLIGHT}/cancel", params={"pax_id": "PAX_9812"}).status_code == 409
    assert client.post(f"/flights/{FLIGHT}/passengers/PAX_9812/bags", json={"weight_kg": 5}).status_code == 409
    assert post(client, "boarding", pax_id="PAX_9812").status_code == 409
    assert post(client, "deboard", pax_id="PAX_9812").status_code == 409
    assert post(client, "reopen").status_code == 409
    assert post(client, "equipment-change", aircraft_type="E190", apply=True).status_code == 409


def test_messages_endpoint(client, checkin):
    checkin("PAX_9812", "12B")
    msgs = client.get(f"/flights/{FLIGHT}/messages").json()
    assert msgs and all("_id" not in m for m in msgs) and msgs[0]["created_at"]
    assert all(m["type"] == "LDM" for m in client.get(f"/flights/{FLIGHT}/messages", params={"type": "ldm"}).json())
