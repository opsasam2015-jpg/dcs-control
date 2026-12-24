"""Plusieurs vols : liste, création, import PNL/ADL par l'API, tableau de bord."""
from datetime import datetime, timedelta, timezone

from tests.conftest import FLIGHT

NEW = {"flight_number": "AA200", "departure_date": "2026-12-21", "std": "09:50",
       "origin": "DFW", "destination": "LAX", "aircraft_type": "A320"}
PNL = ("PNL\nAA200/21DEC DFW PART1\n-LAX002Y\n1SMITH/JOHNMR .L/LAX201\n1KOWALSKI/ANNAMS .L/LAX202\n"
       "-LAX001C\n1TANAKA/YUKIMS .L/LAX203\nENDPNL")


def test_create_and_list_flights(client, as_agent):
    r = client.post("/flights", json=NEW)
    assert r.status_code == 201 and r.json()["id"] == "AA200_20261221_LAX" and r.json()["seats"] == 148
    assert client.post("/flights", json=NEW).status_code == 409
    assert client.post("/flights", json={**NEW, "aircraft_type": "B747"}).status_code == 422
    assert client.post("/flights", json={**NEW, "destination": "DFW"}).status_code == 422
    assert as_agent("COMPTOIR1").post("/flights", json={**NEW, "flight_number": "AA201"}).status_code == 403
    day = as_agent("COMPTOIR1").get("/flights", params={"date": "2026-12-21"}).json()
    assert [f["id"] for f in day] == ["AA200_20261221_LAX"]
    assert client.get("/flights", params={"date": "2026-12-11"}).json()[0]["id"] == FLIGHT
    assert "2026-12-21" in client.get("/flight-dates").json()


def test_import_dry_run_then_apply(client, mongo):
    client.post("/flights", json=NEW)
    url = "/flights/AA200_20261221_LAX/passenger-list"
    r = client.post(url, json={"text": PNL, "dry_run": True})
    assert r.status_code == 200 and len(r.json()["added"]) == 3 and r.json()["dry_run"]
    assert mongo.flights.find_one({"_id": "AA200_20261221_LAX"})["passengers"] == []
    r = client.post(url, json={"text": PNL})
    assert r.status_code == 200 and r.json()["total"] == 3
    f = mongo.flights.find_one({"_id": "AA200_20261221_LAX"})
    assert {p["last_name"]: p["cabin"] for p in f["passengers"]} == {"SMITH": "Y", "KOWALSKI": "Y", "TANAKA": "J"}
    assert client.post(url, json={"text": "PNL\nnope\nENDPNL"}).status_code == 422
    assert client.post(f"/flights/{FLIGHT}/passenger-list", json={"text": PNL}).status_code == 422  # autre vol


def test_imported_passenger_can_be_checked_in(client):
    client.post("/flights", json=NEW)
    client.post("/flights/AA200_20261221_LAX/passenger-list", json={"text": PNL})
    pax = client.get("/flights/AA200_20261221_LAX/passengers", params={"q": "TANAKA"}).json()[0]
    r = client.post("/flights/AA200_20261221_LAX/checkin", json={"pax_id": pax["pax_id"], "requested_seat": "2A"})
    assert r.status_code == 200, r.text


def test_import_refused_after_closing(client):
    client.post("/flights", json=NEW)
    client.post("/flights/AA200_20261221_LAX/close")
    assert client.post("/flights/AA200_20261221_LAX/passenger-list", json={"text": PNL}).status_code == 409


def test_dashboard_alerts(client, as_agent):
    soon = datetime.now(timezone.utc) + timedelta(minutes=15)
    body = {**NEW, "departure_date": soon.date().isoformat(), "std": f"{soon:%H:%M}"}
    fid = client.post("/flights", json=body).json()["id"]
    client.post(f"/flights/{fid}/passenger-list", json={"text": PNL.replace("21DEC", f"{soon.day:02d}{soon:%b}".upper())})
    pax = client.get(f"/flights/{fid}/passengers").json()[0]
    client.post(f"/flights/{fid}/checkin", json={"pax_id": pax["pax_id"], "requested_seat": "12A"})
    d = client.get("/dashboard", params={"date": soon.date().isoformat()}).json()
    f = next(x for x in d["flights"] if x["id"] == fid)
    texts = " | ".join(a["text"] for a in f["alerts"])
    assert "Enregistrement encore ouvert" in texts and "non embarqué" in texts and "APIS" in texts
    assert f["accepted"] == 1 and d["totals"]["alerts"] >= 1
    assert as_agent("PORTE1").get("/dashboard").status_code == 403
