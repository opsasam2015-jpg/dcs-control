import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.conftest import FLIGHT, MONGO_DB, MONGO_URI

DOC_DUPONT = {"last_name": "DUPONT", "first_name": "JEAN<PIERRE", "passport_number": "18AB12345",
              "nationality": "FRA", "expiry": "2031-05-20"}

pytestmark = pytest.mark.integration


def seat_status(mongo, seat):
    return mongo.flights.find_one({"_id": FLIGHT})["seat_map"][seat]["status"]


def pax_doc(mongo, pax_id):
    f = mongo.flights.find_one({"_id": FLIGHT})
    return next(p for p in f["passengers"] if p["pax_id"] == pax_id)


# ---------- lecture ----------
def test_get_flight(client):
    r = client.get(f"/flights/{FLIGHT}")
    assert r.status_code == 200
    assert r.json()["flight_number"] == "AA123"


def test_get_unknown_flight_404(client):
    assert client.get("/flights/NOPE").status_code == 404


def test_search_passenger_by_name_and_pnr(client):
    r = client.get(f"/flights/{FLIGHT}/passengers", params={"q": "dupont"})
    assert [p["pax_id"] for p in r.json()] == ["PAX_9812"]
    r = client.get(f"/flights/{FLIGHT}/passengers", params={"q": "ABC123"})
    assert [p["pax_id"] for p in r.json()] == ["PAX_9813"]


# ---------- check-in nominal ----------
def test_checkin_nominal(client, checkin, mongo):
    r = checkin("PAX_9812", "12B")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "CHECKED_IN" and body["seat"] == "12B"
    assert len(body["seq_number"]) == 4
    assert "^XA" in body["pectab"] and "DUPONT/JEAN" in body["pectab"]

    assert seat_status(mongo, "12B") == "OCCUPIED"
    p = pax_doc(mongo, "PAX_9812")
    assert p["acceptance_status"] == "CKIN" and p["seat"] == "12B"
    assert p["apis_verified"] is False  # aucun document lu : APIS non vérifié


def test_checkin_lowercase_seat_is_normalised(checkin):
    assert checkin("PAX_9812", "12b").json()["seat"] == "12B"


# ---------- erreurs ----------
def test_seat_conflict_409(checkin):
    assert checkin("PAX_9812", "12B").status_code == 200
    assert checkin("PAX_9813", "12B").status_code == 409


def test_invalid_seat_422(checkin, mongo):
    assert checkin("PAX_9813", "ZZ").status_code == 422
    assert pax_doc(mongo, "PAX_9813")["acceptance_status"] == "BOOKED"


def test_unknown_seat_or_pax_409(checkin):
    assert checkin("PAX_9813", "99A").status_code == 409
    assert checkin("PAX_UNKNOWN", "11A").status_code == 409


def test_closed_flight_rejected(checkin, mongo):
    mongo.flights.update_one({"_id": FLIGHT}, {"$set": {"status": "CLOSED"}})
    assert checkin("PAX_9812", "11A").status_code == 409


# ---------- rollback Sabre / TIMATIC ----------
def test_sabre_rejection_rolls_back_lock(checkin, mongo):
    mongo.flights.update_one(
        {"_id": FLIGHT, "passengers.pax_id": "PAX_9813"},
        {"$set": {"passengers.$.passport_expiry": "2026-12-31"}},
    )
    r = checkin("PAX_9813", "11A")
    assert r.status_code == 400
    assert "TIMATIC" in r.json()["detail"]
    assert seat_status(mongo, "11A") == "AVAILABLE"
    assert mongo.flights.find_one({"_id": FLIGHT})["seat_map"]["11A"]["pax_id"] is None
    assert pax_doc(mongo, "PAX_9813")["acceptance_status"] == "BOOKED"
    # le siège reste utilisable par un autre passager
    assert checkin("PAX_9812", "11A").status_code == 200


# ---------- changement de siège / annulation ----------
def test_change_seat_frees_previous(checkin, mongo):
    assert checkin("PAX_9812", "12B").status_code == 200
    assert checkin("PAX_9812", "14C").status_code == 200
    assert seat_status(mongo, "12B") == "AVAILABLE"
    assert seat_status(mongo, "14C") == "OCCUPIED"
    assert pax_doc(mongo, "PAX_9812")["seat"] == "14C"


def test_cancel_frees_seat(client, checkin, mongo):
    checkin("PAX_9812", "12B")
    r = client.post(f"/flights/{FLIGHT}/cancel", params={"pax_id": "PAX_9812"})
    assert r.status_code == 200
    assert seat_status(mongo, "12B") == "AVAILABLE"
    p = pax_doc(mongo, "PAX_9812")
    assert p["acceptance_status"] == "BOOKED" and p["seat"] is None


def test_cancel_unknown_pax_404(client):
    assert client.post(f"/flights/{FLIGHT}/cancel", params={"pax_id": "NOPE"}).status_code == 404


# ---------- concurrence ----------
def test_concurrent_same_seat_only_one_wins(checkin, mongo):
    def go(pax):
        return checkin(pax, "15F").status_code

    for _ in range(3):  # répété pour augmenter la chance de collision
        with ThreadPoolExecutor(max_workers=2) as ex:
            codes = sorted(ex.map(go, ["PAX_9812", "PAX_9813"]))
        assert codes == [200, 409]
        # remise à zéro entre deux tours
        mongo.flights.update_one({"_id": FLIGHT}, {"$set": {
            "seat_map.15F.status": "AVAILABLE", "seat_map.15F.pax_id": None,
            "passengers.0.acceptance_status": "BOOKED", "passengers.1.acceptance_status": "BOOKED"}})


# ---------- messages IATA ----------
def test_bsm_and_ldm_emitted(checkin, mongo):
    checkin("PAX_9812", "12B")
    msgs = []
    for _ in range(30):  # BackgroundTasks : on attend jusqu'à 3 s
        msgs = list(mongo.messages.find({"flight_id": FLIGHT}))
        if len(msgs) >= 2:
            break
        time.sleep(0.1)
    by_type = {m["type"]: m["body"] for m in msgs}
    assert "0001458921" in by_type["BSM"]
    assert "PAX/1" in by_type["LDM"] and "BAG/1" in by_type["LDM"]


# ---------- WebSocket (Change Stream) ----------
def test_websocket_snapshot_then_update(checkin, agents):
    import json
    from websockets.sync.client import connect
    from tests.conftest import API_URL

    url = API_URL.replace("http", "ws") + f"/ws/flights/{FLIGHT}?token={agents['COMPTOIR1']}"
    with connect(url, open_timeout=5) as ws:
        first = json.loads(ws.recv(timeout=5))
        assert first["type"] == "snapshot" and first["seat_map"]["12B"]["status"] == "AVAILABLE"

        checkin("PAX_9812", "12B")
        seen = set()
        deadline = time.time() + 5
        while time.time() < deadline and "OCCUPIED" not in seen:
            m = json.loads(ws.recv(timeout=5))
            seen.add(m["seat_map"]["12B"]["status"])
        assert "OCCUPIED" in seen


# ---------- document de voyage (MRZ) ----------
def test_checkin_with_matching_document_sets_apis(client, mongo):
    r = client.post(f"/flights/{FLIGHT}/checkin",
                    json={"pax_id": "PAX_9812", "requested_seat": "12B", "document": DOC_DUPONT})
    assert r.status_code == 200
    p = pax_doc(mongo, "PAX_9812")
    assert p["apis_verified"] is True
    assert p["passport_number"] == "18AB12345" and p["nationality"] == "FRA"
    assert p["passport_expiry"] == "2031-05-20"


def test_checkin_with_other_persons_document_422(client, mongo):
    doc = {**DOC_DUPONT, "last_name": "MARTIN", "first_name": "LEA"}
    r = client.post(f"/flights/{FLIGHT}/checkin",
                    json={"pax_id": "PAX_9812", "requested_seat": "12B", "document": doc})
    assert r.status_code == 422
    assert seat_status(mongo, "12B") == "AVAILABLE"
    assert pax_doc(mongo, "PAX_9812")["acceptance_status"] == "BOOKED"


def test_scanned_expiry_is_checked_by_timatic(client, mongo):
    doc = {**DOC_DUPONT, "expiry": "2026-12-31"}
    r = client.post(f"/flights/{FLIGHT}/checkin",
                    json={"pax_id": "PAX_9812", "requested_seat": "12B", "document": doc})
    assert r.status_code == 400 and "TIMATIC" in r.json()["detail"]
    assert seat_status(mongo, "12B") == "AVAILABLE"


# ---------- même siège / réimpression ----------
def test_same_seat_again_is_idempotent(checkin, mongo):
    first = checkin("PAX_9812", "12B").json()
    again = checkin("PAX_9812", "12B")
    assert again.status_code == 200
    assert again.json()["seq_number"] == first["seq_number"]
    assert "^XA" in again.json()["pectab"]
    assert seat_status(mongo, "12B") == "OCCUPIED"


def test_boarding_pass_reprint(client, checkin):
    seq = checkin("PAX_9812", "12B").json()["seq_number"]
    r = client.get(f"/flights/{FLIGHT}/passengers/PAX_9812/boarding-pass")
    assert r.status_code == 200
    assert r.json()["seq_number"] == seq and "SEAT 12B" in r.json()["pectab"]


def test_boarding_pass_not_checked_in_409(client):
    assert client.get(f"/flights/{FLIGHT}/passengers/PAX_9813/boarding-pass").status_code == 409


# ---------- annulation ----------
def test_cancel_not_checked_in_409(client):
    assert client.post(f"/flights/{FLIGHT}/cancel", params={"pax_id": "PAX_9813"}).status_code == 409


def test_cancel_boarded_409(client, checkin, mongo):
    checkin("PAX_9812", "12B")
    mongo.flights.update_one({"_id": FLIGHT, "passengers.pax_id": "PAX_9812"},
                             {"$set": {"passengers.$.acceptance_status": "BOARDED"}})
    assert client.post(f"/flights/{FLIGHT}/cancel", params={"pax_id": "PAX_9812"}).status_code == 409
    assert seat_status(mongo, "12B") == "OCCUPIED"


def test_cancel_emits_bsm_delete_and_ldm(client, checkin, mongo):
    checkin("PAX_9812", "12B")
    time.sleep(0.5)
    mongo.messages.delete_many({"flight_id": FLIGHT})
    assert client.post(f"/flights/{FLIGHT}/cancel", params={"pax_id": "PAX_9812"}).status_code == 200
    msgs = []
    for _ in range(30):
        msgs = list(mongo.messages.find({"flight_id": FLIGHT}))
        if len(msgs) >= 2:
            break
        time.sleep(0.1)
    by_type = {m["type"]: m["body"] for m in msgs}
    assert by_type["BSM"].startswith("BSM\nDEL") and "0001458921" in by_type["BSM"]
    assert "PAX/0" in by_type["LDM"]


# ---------- confirmation après perte du verrou ----------
def test_confirm_seat_fails_when_lock_lost(mongo):
    import asyncio
    from motor.motor_asyncio import AsyncIOMotorClient
    from app.services import seat_lock

    async def run():
        db = AsyncIOMotorClient(MONGO_URI)[MONGO_DB]
        assert await seat_lock.lock_seat(db, FLIGHT, "PAX_9812", "12B")
        # le janitor (ou un autre agent) a repris le siège entre-temps
        await seat_lock.release_seat(db, FLIGHT, "PAX_9812", "12B")
        await seat_lock.lock_seat(db, FLIGHT, "PAX_9813", "12B")
        return await seat_lock.confirm_seat(db, FLIGHT, "PAX_9812", "12B", "0099")

    assert asyncio.run(run()) is False
    assert pax_doc(mongo, "PAX_9812")["acceptance_status"] == "BOOKED"
    assert mongo.flights.find_one({"_id": FLIGHT})["seat_map"]["12B"]["pax_id"] == "PAX_9813"


def test_broadcast_with_locked_seat_keeps_client():
    """Un siège LOCKED (lock_expires = datetime) ne doit ni planter la diffusion ni déconnecter le poste."""
    import asyncio
    from datetime import datetime, timezone
    from app.api.v1 import ws_gate

    class FakeWS:
        def __init__(self):
            self.got = []

        async def send_json(self, m):
            self.got.append(json.loads(json.dumps(m)))  # même sérialisation que Starlette

    seat_map = {"12B": {"status": "LOCKED", "pax_id": "PAX_9812", "zone": "0B", "exit_row": True,
                        "lock_expires": datetime.now(timezone.utc)}}
    ws = FakeWS()
    ws_gate._clients["TEST_FLIGHT"].add(ws)
    try:
        asyncio.run(ws_gate.broadcast("TEST_FLIGHT", ws_gate.snapshot(seat_map)))
        assert ws in ws_gate._clients["TEST_FLIGHT"]
        assert ws.got[0]["seat_map"]["12B"]["status"] == "LOCKED"
        assert "lock_expires" not in ws.got[0]["seat_map"]["12B"]
    finally:
        ws_gate._clients.pop("TEST_FLIGHT", None)


# ---------- cabines et changement d'appareil ----------
def test_aircraft_types(client):
    codes = [t["code"] for t in client.get("/aircraft-types").json()]
    assert {"B738", "A320", "E190"} <= set(codes)


def test_economy_passenger_cannot_take_business_seat(checkin, mongo):
    r = checkin("PAX_9812", "2A")
    assert r.status_code == 409 and "cabine J" in r.json()["detail"]
    assert seat_status(mongo, "2A") == "AVAILABLE"
    assert checkin("PAX_9814", "2A").status_code == 200  # BERNARD voyage en J


def test_version_increments_on_checkin(checkin, mongo):
    v0 = mongo.flights.find_one({"_id": FLIGHT})["seat_map_version"]
    checkin("PAX_9812", "12B")
    assert mongo.flights.find_one({"_id": FLIGHT})["seat_map_version"] > v0


def test_equipment_change_dry_run_changes_nothing(client, checkin, mongo):
    checkin("PAX_9812", "12B")
    r = client.post(f"/flights/{FLIGHT}/equipment-change", json={"aircraft_type": "E190"})
    assert r.status_code == 200
    body = r.json()
    assert body["applied"] is False and body["summary"] == {"kept": 0, "moved": 1, "unassigned": 0}
    assert body["changes"][0]["new_seat"] == "12A"
    f = mongo.flights.find_one({"_id": FLIGHT})
    assert f["aircraft_type"] == "B738" and f["seat_map"]["12B"]["status"] == "OCCUPIED"


def test_equipment_change_apply(client, checkin, mongo):
    checkin("PAX_9812", "12B")
    checkin("PAX_9813", "20A")
    r = client.post(f"/flights/{FLIGHT}/equipment-change", json={"aircraft_type": "e190", "apply": True})
    assert r.status_code == 200 and r.json()["applied"] is True
    f = mongo.flights.find_one({"_id": FLIGHT})
    assert f["aircraft_type"] == "E190" and "12B" not in f["seat_map"]
    assert f["seat_map"]["12A"]["status"] == "OCCUPIED" and f["seat_map"]["12A"]["pax_id"] == "PAX_9812"
    assert f["seat_map"]["20A"]["pax_id"] == "PAX_9813"  # même siège conservé
    assert pax_doc(mongo, "PAX_9812")["seat"] == "12A"
    assert pax_doc(mongo, "PAX_9812")["acceptance_status"] == "CKIN"
    assert f["last_equipment_change"]["to_type"] == "E190"
    # la carte réimprimée porte le nouveau siège
    assert "SEAT 12A" in client.get(f"/flights/{FLIGHT}/passengers/PAX_9812/boarding-pass").json()["pectab"]
    # LDM recalculé avec le nouvel appareil
    for _ in range(30):
        ldm = [m["body"] for m in mongo.messages.find({"flight_id": FLIGHT, "type": "LDM"})]
        if any(".E190" in b for b in ldm):
            break
        time.sleep(0.1)
    assert any(".E190" in b for b in ldm)


def test_equipment_change_errors(client, mongo):
    url = f"/flights/{FLIGHT}/equipment-change"
    assert client.post(url, json={"aircraft_type": "B738"}).status_code == 422  # déjà sur ce type
    assert client.post(url, json={"aircraft_type": "B747"}).status_code == 422
    assert client.post("/flights/NOPE/equipment-change", json={"aircraft_type": "E190"}).status_code == 404
    mongo.flights.update_one({"_id": FLIGHT}, {"$set": {"status": "DEPARTED"}})
    assert client.post(url, json={"aircraft_type": "E190", "apply": True}).status_code == 409


def test_unassigned_passenger_can_be_reseated(checkin, mongo):
    """Passager resté accepté sans siège après un changement d'appareil : l'agent le replace."""
    mongo.flights.update_one({"_id": FLIGHT, "passengers.pax_id": "PAX_9812"},
                             {"$set": {"passengers.$.acceptance_status": "CKIN",
                                       "passengers.$.seq_number": "0042"}})
    assert checkin("PAX_9812", "9C").status_code == 200
    assert pax_doc(mongo, "PAX_9812")["seat"] == "9C"
