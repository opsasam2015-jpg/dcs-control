"""Cycle de vie du vol : fermeture de l'enregistrement, réouverture, départ, messages."""
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.iata_parser import build_bsm, build_ldm, build_psm, build_ptm, store_message
from app.db import db
from app.services.seat_lock import VERSION_INC
from app.services.audit import audit
from fastapi import Depends
from app.api.deps import require

router = APIRouter()


class DepartRequest(BaseModel):
    offload_missing: bool = False  # débarquer les passagers acceptés mais non embarqués


async def _flight(flight_id: str) -> dict:
    f = await db.flights.find_one({"_id": flight_id})
    if not f:
        raise HTTPException(404, "Vol introuvable")
    return f


async def _set_status(flight_id: str, expected: str, new: str, error: str) -> dict:
    r = await db.flights.update_one({"_id": flight_id, "status": expected},
                                    {"$set": {"status": new}, "$inc": VERSION_INC})
    if r.matched_count == 0:
        f = await _flight(flight_id)
        raise HTTPException(409, f"{error} (statut actuel : {f.get('status')})")
    return {"status": new}


@router.post("/flights/{flight_id}/close")
async def close_checkin(flight_id: str, agent: dict = Depends(require("SUPERVISOR"))):
    """Fin de l'enregistrement : plus de nouvelle acceptation. Changements de siège et embarquement restent possibles."""
    r = await _set_status(flight_id, "OPEN", "CLOSED", "Seul un vol ouvert peut être fermé")
    await audit(db, agent, "CLOSE", flight_id)
    return r


@router.post("/flights/{flight_id}/reopen")
async def reopen_checkin(flight_id: str, agent: dict = Depends(require("SUPERVISOR"))):
    r = await _set_status(flight_id, "CLOSED", "OPEN", "Seul un vol fermé (non parti) peut être rouvert")
    await audit(db, agent, "REOPEN", flight_id)
    return r


@router.post("/flights/{flight_id}/depart")
async def depart(flight_id: str, body: DepartRequest | None = None,
                 agent: dict = Depends(require("SUPERVISOR"))):
    body = body or DepartRequest()
    flight = await _flight(flight_id)
    if flight.get("status") != "CLOSED":
        raise HTTPException(409, f"Fermez d'abord l'enregistrement (statut actuel : {flight.get('status')})")
    missing = [p for p in flight["passengers"] if p.get("acceptance_status") == "CKIN"]
    if missing and not body.offload_missing:
        raise HTTPException(409, {
            "code": "MISSING_PASSENGERS",
            "message": f"{len(missing)} passager(s) accepté(s) non embarqué(s) : à débarquer avec leurs bagages",
            "missing": [{"pax_id": p["pax_id"], "name": f"{p['last_name']}/{p['first_name']}", "seat": p.get("seat"),
                         "bags": len(p.get("bags", []))} for p in missing],
        })

    seat_map = flight["seat_map"]
    passengers, offloaded, offloaded_bags = [], [], []
    loaded = 0
    for p in flight["passengers"]:
        status = p.get("acceptance_status")
        if status == "CKIN":  # non présenté à la porte : débarqué, siège libéré, bagages déchargés
            if p.get("seat") in seat_map:
                seat_map[p["seat"]].update(status="AVAILABLE", pax_id=None)
            bags = [{**b, "status": "OFFLOADED"} for b in p.get("bags", [])]
            offloaded.append(p)
            offloaded_bags.append((p, [b for b in p.get("bags", []) if b.get("status") != "OFFLOADED"]))
            p = {**p, "acceptance_status": "OFFLOADED", "seat": None, "bags": bags}
        elif status == "BOARDED":
            bags = [{**b, "status": "LOADED"} if b.get("status") == "TAGGED" else b for b in p.get("bags", [])]
            loaded += sum(1 for b in bags if b["status"] == "LOADED")
            p = {**p, "bags": bags}
        passengers.append(p)

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    version = flight.get("seat_map_version")
    r = await db.flights.update_one(
        {"_id": flight_id, "status": "CLOSED",
         "seat_map_version": version if version is not None else {"$exists": False}},
        {"$set": {"status": "DEPARTED", "departed_at": now, "seat_map": seat_map, "passengers": passengers},
         "$inc": VERSION_INC})
    if r.matched_count == 0:
        raise HTTPException(409, "Le vol a été modifié pendant la clôture (embarquement en cours ?) : relancez")

    final = {**flight, "passengers": passengers, "status": "DEPARTED"}
    for p, bags in offloaded_bags:
        if bags:
            await store_message(db, flight_id, "BSM", build_bsm(final, p, delete=True, bags=bags),
                                pax_id=p["pax_id"], action="DEL")
    msgs = {"LDM": build_ldm(final), "PSM": build_psm(final), "PTM": build_ptm(final)}
    await audit(db, agent, "DEPART", flight_id, offloaded=[p["pax_id"] for p in offloaded])
    for mtype, text in msgs.items():
        await store_message(db, flight_id, mtype, text, final=True)
    return {
        "status": "DEPARTED", "departed_at": now,
        "boarded": sum(1 for p in passengers if p.get("acceptance_status") == "BOARDED"),
        "offloaded": [f"{p['last_name']}/{p['first_name']}" for p in offloaded],
        "bags_loaded": loaded, "bags_offloaded": sum(len(b) for _, b in offloaded_bags),
        "messages": msgs,
    }


@router.get("/flights/{flight_id}/messages")
async def list_messages(flight_id: str, type: str | None = None, limit: int = 50):
    flt = {"flight_id": flight_id, **({"type": type.upper()} if type else {})}
    cur = db.messages.find(flt, {"_id": 0}).sort([("_id", -1)]).limit(min(max(limit, 1), 200))
    return [m async for m in cur]
