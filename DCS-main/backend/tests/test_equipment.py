"""Règles du changement d'appareil (fonctions pures, sans base)."""
from app.core.seatmaps import aircraft_types, build_seat_map
from app.services.equipment import plan_reassignment


def pax(pax_id, seat, cabin="Y", status="CKIN", seq="0042"):
    return {"pax_id": pax_id, "last_name": pax_id, "first_name": "X", "cabin": cabin,
            "seat": seat, "acceptance_status": status, "seq_number": seq}


def plan(passengers, old="B738", new="E190"):
    return {c["pax_id"]: c for c in plan_reassignment(passengers, build_seat_map(old), build_seat_map(new))}


def test_configurations():
    types = {t["code"]: t["seats"] for t in aircraft_types()}
    assert types["B738"] == {"J": 16, "Y": 150}
    assert types["A320"] == {"J": 12, "Y": 136}  # 2 sièges bloqués
    e190 = build_seat_map("E190")
    assert "12B" not in e190 and e190["12A"]["kind"] == "window" and e190["12C"]["kind"] == "aisle"
    assert e190["11A"]["exit_row"] and build_seat_map("A320")["28E"]["status"] == "BLOCKED"


def test_same_seat_is_kept():
    r = plan([pax("P1", "12A")], new="A320")
    assert r["P1"]["action"] == "KEPT" and r["P1"]["new_seat"] == "12A"


def test_missing_seat_moves_to_closest_same_row():
    r = plan([pax("P1", "12B")])  # pas de colonne B sur E190
    assert r["P1"]["action"] == "MOVED" and r["P1"]["new_seat"] == "12A"


def test_never_moved_into_exit_row_unless_already_there():
    r = plan([pax("P1", "11A")])  # 11 devient un rang d'issue sur E190
    assert r["P1"]["action"] == "MOVED" and r["P1"]["new_seat"] in ("10A", "12A")
    assert "issue de secours" in r["P1"]["reason"]
    r = plan([pax("P2", "14A")], new="E190")  # était en issue (B738 rangs 14-15) : peut y rester
    assert r["P2"]["new_seat"] in ("11A", "14A")


def test_cabin_is_preserved():
    r = plan([pax("J1", "4A", cabin="J")], new="A320")  # rang 4 absent en J sur A320
    assert r["J1"]["new_seat"] == "3A"
    assert build_seat_map("A320")[r["J1"]["new_seat"]]["cabin"] == "J"


def test_overflow_left_unassigned_by_priority():
    j_seats = [f"{r}{l}" for r in range(1, 5) for l in "ACDF"][:7]
    pxs = [pax(f"J{i}", s, cabin="J", seq=f"{i:04d}") for i, s in enumerate(j_seats, 1)]
    pxs[6]["acceptance_status"] = "BOARDED"  # embarqué : prioritaire malgré son n° de séquence
    r = plan(pxs)  # E190 : 6 sièges J seulement
    unassigned = [k for k, c in r.items() if c["action"] == "UNASSIGNED"]
    assert unassigned == ["J6"]
    assert r["J7"]["new_seat"] is not None
    assert len({c["new_seat"] for c in r.values() if c["new_seat"]}) == 6  # aucun doublon


def test_booked_passengers_untouched():
    assert plan([pax("P1", None, status="BOOKED"), pax("P2", "12A", status="BOOKED")]) == {}


def test_pnr_members_kept_close():
    """Deux passagers d'un même dossier déplacés : le second rejoint le rang du premier si possible."""
    a = {**pax("A", "12B", seq="0001"), "pnr": "FAM"}
    b = {**pax("B", "12E", seq="0002"), "pnr": "FAM"}
    r = plan([a, b])                              # ni B ni E sur E190
    assert r["A"]["new_seat"][:-1] == r["B"]["new_seat"][:-1] == "12"


# ---------- transmission à l'hôte (Sabre) ----------
def _run_change(host, apply=True):
    """change_equipment contre la base de test, avec un faux hôte."""
    import asyncio
    from motor.motor_asyncio import AsyncIOMotorClient
    from app.services.equipment import EquipmentChangeError, change_equipment
    from tests.conftest import FLIGHT, MONGO_DB, MONGO_URI

    async def go():
        db = AsyncIOMotorClient(MONGO_URI)[MONGO_DB]
        try:
            return await change_equipment(db, FLIGHT, "E190", apply, host=host)
        except EquipmentChangeError as e:
            return e
    return asyncio.run(go())


def _seat_dupont(mongo):
    from tests.conftest import FLIGHT
    mongo.flights.update_one({"_id": FLIGHT, "passengers.pax_id": "PAX_9812"},
                             {"$set": {"passengers.$.acceptance_status": "CKIN", "passengers.$.seat": "12B",
                                       "passengers.$.seq_number": "0042", "seat_map.12B.status": "OCCUPIED",
                                       "seat_map.12B.pax_id": "PAX_9812"}})


def test_host_receives_reseats_before_local_change(mongo):
    from app.core.sabre_client import SabreResponse
    from tests.conftest import FLIGHT
    _seat_dupont(mongo)
    calls = []

    async def host(flight_id, from_type, to_type, reseats):
        calls.append((from_type, to_type, reseats))
        assert mongo.flights.find_one({"_id": FLIGHT})["aircraft_type"] == "B738"  # pas encore appliqué
        return SabreResponse(True)

    r = _run_change(host)
    assert r["applied"] and r["host_confirmed"]
    assert calls == [("B738", "E190", [{"pax_id": "PAX_9812", "old_seat": "12B", "new_seat": "12A"}])]
    assert mongo.flights.find_one({"_id": FLIGHT})["aircraft_type"] == "E190"


def test_host_refusal_changes_nothing(mongo):
    from app.core.sabre_client import SabreResponse
    from tests.conftest import FLIGHT
    _seat_dupont(mongo)

    async def host(*a):
        return SabreResponse(False, error_message="EQUIPMENT NOT ALLOWED")

    e = _run_change(host)
    assert e.status == 502 and "EQUIPMENT NOT ALLOWED" in str(e)
    f = mongo.flights.find_one({"_id": FLIGHT})
    assert f["aircraft_type"] == "B738" and f["seat_map"]["12B"]["pax_id"] == "PAX_9812"


def test_local_conflict_compensates_host(mongo):
    from app.core.sabre_client import SabreResponse
    from tests.conftest import FLIGHT
    _seat_dupont(mongo)
    calls = []

    async def host(flight_id, from_type, to_type, reseats):
        calls.append((from_type, to_type, reseats))
        if len(calls) == 1:  # pendant l'appel, un agent modifie le vol
            mongo.flights.update_one({"_id": FLIGHT}, {"$inc": {"seat_map_version": 1}})
        return SabreResponse(True)

    e = _run_change(host)
    assert e.status == 409
    assert calls[1] == ("E190", "B738", [{"pax_id": "PAX_9812", "old_seat": "12A", "new_seat": "12B"}])
    assert mongo.flights.find_one({"_id": FLIGHT})["aircraft_type"] == "B738"


def test_failed_compensation_asks_for_manual_fix(mongo):
    from app.core.sabre_client import SabreResponse
    from tests.conftest import FLIGHT
    calls = []

    async def host(*a):
        calls.append(a)
        if len(calls) == 1:
            mongo.flights.update_one({"_id": FLIGHT}, {"$inc": {"seat_map_version": 1}})
            return SabreResponse(True)
        return SabreResponse(False, error_message="TIMEOUT")

    mongo.host_outbox.delete_many({})
    e = _run_change(host)
    assert e.status == 503 and "reprise automatique" in str(e)
    item = mongo.host_outbox.find_one({"op": "EQUIPMENT"})
    assert item["status"] == "PENDING" and item["args"]["to_type"] == "B738" and item["args"]["from_type"] == "E190"


def test_simulation_does_not_call_host(mongo):
    calls = []

    async def host(*a):
        calls.append(a)

    r = _run_change(host, apply=False)
    assert r["applied"] is False and calls == []
