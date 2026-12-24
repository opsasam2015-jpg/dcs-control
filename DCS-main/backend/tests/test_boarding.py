"""Embarquement : scan BCBP, contrôles de la porte, débarquement."""
from app.core.iata_parser import generate_bcbp
from tests.conftest import FLIGHT

FLT = {"flight_number": "AA123", "origin": "DFW", "destination": "JFK", "departure_date": "2026-12-11"}


def pax_doc(mongo, pax_id):
    f = mongo.flights.find_one({"_id": FLIGHT})
    return next(p for p in f["passengers"] if p["pax_id"] == pax_id)


def card(mongo, pax_id, seat=None, flight=FLT):
    p = pax_doc(mongo, pax_id)
    return generate_bcbp(flight, p, seat or p["seat"], p["seq_number"])


def board(client, **body):
    return client.post(f"/flights/{FLIGHT}/boarding", json=body)


def test_scan_boards_passenger(client, checkin, mongo):
    checkin("PAX_9812", "12B")
    r = board(client, bcbp=card(mongo, "PAX_9812"))
    assert r.status_code == 200, r.text
    assert r.json()["passenger"]["seat"] == "12B" and r.json()["gate"]["boarded"] == 1
    p = pax_doc(mongo, "PAX_9812")
    assert p["acceptance_status"] == "BOARDED" and p["boarded_at"]


def test_double_scan_rejected(client, checkin, mongo):
    checkin("PAX_9812", "12B")
    bc = card(mongo, "PAX_9812")
    assert board(client, bcbp=bc).status_code == 200
    r = board(client, bcbp=bc)
    assert r.status_code == 409 and "DÉJÀ EMBARQUÉ" in r.json()["detail"]


def test_stale_card_after_seat_change(client, checkin, mongo):
    checkin("PAX_9812", "12B")
    old = card(mongo, "PAX_9812")
    p = pax_doc(mongo, "PAX_9812")
    # changement de siège : nouvelle séquence en mode simulé, on garde l'ancienne pour simuler la vieille carte
    checkin("PAX_9812", "13A")
    stale = generate_bcbp(FLT, pax_doc(mongo, "PAX_9812"), "12B", pax_doc(mongo, "PAX_9812")["seq_number"])
    r = board(client, bcbp=stale)
    assert r.status_code == 409 and "Carte périmée" in r.json()["detail"]
    assert p["seq_number"] and old  # la carte d'origine existe bien


def test_wrong_flight_and_garbage(client, checkin, mongo):
    checkin("PAX_9812", "12B")
    other = card(mongo, "PAX_9812", flight={**FLT, "flight_number": "AA456"})
    r = board(client, bcbp=other)
    assert r.status_code == 409 and "autre vol" in r.json()["detail"]
    assert board(client, bcbp="hello").status_code == 422
    assert board(client).status_code == 422


def test_cancelled_passenger_card_refused(client, checkin, mongo):
    checkin("PAX_9812", "12B")
    bc = card(mongo, "PAX_9812")
    client.post(f"/flights/{FLIGHT}/cancel", params={"pax_id": "PAX_9812"})
    assert board(client, bcbp=bc).status_code == 404


def test_manual_boarding_and_deboard(client, checkin, mongo):
    checkin("PAX_9813", "20C")
    assert board(client, pax_id="PAX_9813").status_code == 200
    assert board(client, pax_id="PAX_9812").status_code == 409  # non accepté
    r = client.post(f"/flights/{FLIGHT}/deboard", json={"pax_id": "PAX_9813"})
    assert r.status_code == 200 and pax_doc(mongo, "PAX_9813")["acceptance_status"] == "CKIN"
    assert client.post(f"/flights/{FLIGHT}/deboard", json={"pax_id": "PAX_9813"}).status_code == 409


def test_gate_status_lists_missing(client, checkin, mongo):
    checkin("PAX_9812", "12B")
    checkin("PAX_9813", "20C")
    board(client, bcbp=card(mongo, "PAX_9812"))
    g = client.get(f"/flights/{FLIGHT}/boarding").json()
    assert g["accepted"] == 2 and g["boarded"] == 1
    assert [m["name"] for m in g["missing"]] == ["MARTIN/LEA"]


def test_boarded_passenger_cannot_change_seat_or_be_cancelled(client, checkin, mongo):
    checkin("PAX_9812", "12B")
    board(client, bcbp=card(mongo, "PAX_9812"))
    assert checkin("PAX_9812", "13A").status_code == 409
    assert client.post(f"/flights/{FLIGHT}/cancel", params={"pax_id": "PAX_9812"}).status_code == 409


def test_unseated_passenger_cannot_board(client, mongo):
    mongo.flights.update_one({"_id": FLIGHT, "passengers.pax_id": "PAX_9813"},
                             {"$set": {"passengers.$.acceptance_status": "CKIN", "passengers.$.seq_number": "0099"}})
    r = board(client, pax_id="PAX_9813")
    assert r.status_code == 409 and "pas de siège" in r.json()["detail"]
