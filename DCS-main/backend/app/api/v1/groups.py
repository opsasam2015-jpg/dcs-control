"""Dossiers (PNR) à plusieurs passagers : proposition de sièges côte à côte et acceptation groupée."""
from typing import Dict, Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel

from app.api.v1.checkin import accept
from app.db import db
from app.models.flight_doc import CheckinRequest
from app.services.groups import suggest_block
from app.services.audit import audit
from fastapi import Depends
from app.api.deps import require

router = APIRouter()

LABELS = {"SIDE": "côte à côte", "ROW": "dans le même rang (de part et d'autre de l'allée)",
          "ADJACENT_ROWS": "sur deux rangs qui se suivent", "SPLIT": "séparés (pas assez de place groupée)",
          "NONE": "impossible : cabine pleine"}


class GroupCheckinRequest(BaseModel):
    seats: Optional[Dict[str, str]] = None  # pax_id -> siège ; absent : proposition automatique


async def _group(flight_id: str, pnr: str):
    flight = await db.flights.find_one({"_id": flight_id})
    if not flight:
        raise HTTPException(404, "Vol introuvable")
    members = [p for p in flight["passengers"] if p["pnr"] == pnr.upper()]
    if not members:
        raise HTTPException(404, f"Aucun passager sur le dossier {pnr}")
    # à placer : non acceptés, ou acceptés sans siège (après un changement d'appareil)
    todo = [p for p in members if p.get("acceptance_status") == "BOOKED"
            or (p.get("acceptance_status") == "CKIN" and not p.get("seat"))]
    return flight, members, todo


def _proposal(flight: dict, todo: list[dict]) -> dict:
    by_cabin: Dict[str, list] = {}
    for p in todo:
        by_cabin.setdefault(p.get("cabin", "Y"), []).append(p)
    assignment, quality = {}, []
    for cabin, pxs in by_cabin.items():
        avoid_exit = True  # un groupe n'est jamais placé d'office en issue de secours
        seats, how = suggest_block(flight["seat_map"], len(pxs), cabin, avoid_exit)
        quality.append(how)
        for p, s in zip(pxs, seats):
            assignment[p["pax_id"]] = s
    worst = max(quality, key=["SIDE", "ROW", "ADJACENT_ROWS", "SPLIT", "NONE"].index) if quality else "SIDE"
    return {"seats": assignment, "together": worst, "label": LABELS[worst]}


@router.get("/flights/{flight_id}/groups/{pnr}")
async def group_info(flight_id: str, pnr: str):
    flight, members, todo = await _group(flight_id, pnr)
    return {
        "pnr": pnr.upper(),
        "members": [{"pax_id": p["pax_id"], "name": f"{p['last_name']}/{p['first_name']}", "cabin": p.get("cabin", "Y"),
                     "status": p.get("acceptance_status"), "seat": p.get("seat"), "ssr": p.get("ssr", [])}
                    for p in members],
        "proposal": _proposal(flight, todo) if todo else None,
    }


@router.post("/flights/{flight_id}/groups/{pnr}/checkin")
async def group_checkin(flight_id: str, pnr: str, background_tasks: BackgroundTasks,
                        body: GroupCheckinRequest | None = None,
                        agent: dict = Depends(require("CHECKIN", "SUPERVISOR"))):
    """Accepte, l'un après l'autre, les passagers du dossier encore à placer. Chaque acceptation est
    indépendante : un refus (TIMATIC, siège pris…) n'annule pas celles déjà faites."""
    flight, members, todo = await _group(flight_id, pnr)
    if not todo:
        raise HTTPException(409, "Tous les passagers du dossier sont déjà placés")
    seats = (body.seats if body and body.seats else None) or _proposal(flight, todo)["seats"]
    results = []
    for p in todo:
        name = f"{p['last_name']}/{p['first_name']}"
        seat = seats.get(p["pax_id"])
        if not seat:
            results.append({"pax_id": p["pax_id"], "name": name, "ok": False, "error": "Aucun siège disponible"})
            continue
        try:
            r = await accept(flight_id, CheckinRequest(pax_id=p["pax_id"], requested_seat=seat), background_tasks)
            results.append({"pax_id": p["pax_id"], "name": name, "ok": True, "seat": r.seat,
                            "seq_number": r.seq_number, "pectab": r.pectab})
        except HTTPException as e:
            results.append({"pax_id": p["pax_id"], "name": name, "ok": False, "seat": seat, "error": str(e.detail)})
    for r in results:
        await audit(db, agent, "ACCEPT" if r["ok"] else "ACCEPT_FAILED", flight_id, r["pax_id"],
                    seat=r.get("seat"), group=pnr.upper(), **({"error": r["error"]} if not r["ok"] else {}))
    return {"pnr": pnr.upper(), "accepted": sum(r["ok"] for r in results), "results": results}
