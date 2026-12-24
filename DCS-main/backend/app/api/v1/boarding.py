"""Embarquement : scan de la carte (BCBP) ou embarquement manuel, débarquement, situation porte."""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core.iata_parser import BcbpError, _julian, parse_bcbp
from app.db import db
from app.services.seat_lock import VERSION_INC
from app.services.audit import audit
from fastapi import Depends
from app.api.deps import require

router = APIRouter()


class BoardRequest(BaseModel):
    bcbp: Optional[str] = None     # données lues par le lecteur de la porte
    pax_id: Optional[str] = None   # embarquement manuel (lecteur en panne, carte illisible)


class DeboardRequest(BaseModel):
    pax_id: str


def _name(p: dict) -> str:
    return f"{p['last_name']}/{p['first_name']}"


def _summary(p: dict) -> dict:
    return {"pax_id": p["pax_id"], "name": _name(p), "pnr": p["pnr"], "cabin": p.get("cabin", "Y"),
            "seat": p.get("seat"), "seq_number": p.get("seq_number"), "boarded_at": p.get("boarded_at"),
            "bags": sum(1 for b in p.get("bags", []) if b.get("status") != "OFFLOADED"), "ssr": p.get("ssr", [])}


def gate_status(flight: dict) -> dict:
    pax = flight.get("passengers", [])
    boarded = [p for p in pax if p.get("acceptance_status") == "BOARDED"]
    missing = [p for p in pax if p.get("acceptance_status") == "CKIN"]
    return {
        "flight_status": flight.get("status"), "accepted": len(boarded) + len(missing), "boarded": len(boarded),
        "missing": [_summary(p) for p in sorted(missing, key=lambda p: p.get("seat") or "")],
        "boarded_list": [_summary(p) for p in sorted(boarded, key=lambda p: p.get("boarded_at") or "", reverse=True)],
    }


async def _flight(flight_id: str) -> dict:
    f = await db.flights.find_one({"_id": flight_id})
    if not f:
        raise HTTPException(404, "Vol introuvable")
    return f


@router.get("/flights/{flight_id}/boarding")
async def boarding_status(flight_id: str):
    return gate_status(await _flight(flight_id))


@router.post("/flights/{flight_id}/boarding")
async def board(flight_id: str, body: BoardRequest, agent: dict = Depends(require("GATE", "SUPERVISOR"))):
    flight = await _flight(flight_id)
    if flight.get("status") == "DEPARTED":
        raise HTTPException(409, "Vol parti : embarquement terminé")
    if not body.bcbp and not body.pax_id:
        raise HTTPException(422, "Carte (bcbp) ou passager (pax_id) requis")

    card = None
    if body.bcbp:
        try:
            card = parse_bcbp(body.bcbp)
        except BcbpError as e:
            raise HTTPException(422, str(e))
        same_flight = (card["flight_number"] == flight["flight_number"] and card["origin"] == flight["origin"]
                       and card["julian"] == _julian(flight["departure_date"]))
        if not same_flight:
            raise HTTPException(409, f"Carte d'un autre vol : {card['flight_number']} {card['origin']}-"
                                     f"{card['destination']} (jour {card['julian']}). Mauvaise porte ?")
        # séquence + PNR + nom : la séquence seule ne suffit pas (doublons possibles en mode simulé)
        pax = next((p for p in flight["passengers"] if p.get("seq_number")
                    and int(p["seq_number"]) == card["seq"] and p["pnr"] == card["pnr"]
                    and p["last_name"].upper() == card["last_name"].upper()), None)
        if not pax:
            raise HTTPException(404, f"Aucun passager accepté pour cette carte ({card['last_name']}, séquence "
                                     f"{card['seq']}) : enregistrement annulé ?")
    else:
        pax = next((p for p in flight["passengers"] if p["pax_id"] == body.pax_id), None)
        if not pax:
            raise HTTPException(404, "Passager introuvable")

    status = pax.get("acceptance_status")
    if status == "BOARDED":
        raise HTTPException(409, f"{_name(pax)} est DÉJÀ EMBARQUÉ ({(pax.get('boarded_at') or '')[11:16]} UTC) : "
                                 f"carte scannée deux fois ?")
    if status != "CKIN":
        raise HTTPException(409, f"{_name(pax)} n'est pas accepté (statut {status})")
    if not pax.get("seat"):
        raise HTTPException(409, f"{_name(pax)} n'a pas de siège : à placer au guichet avant l'embarquement")
    if card and card["seat"] != pax["seat"]:
        raise HTTPException(409, f"Carte périmée : siège {card['seat']} sur la carte, {pax['seat']} au dossier. "
                                 f"Réimprimez la carte.")

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    r = await db.flights.update_one(
        {"_id": flight_id, "status": {"$ne": "DEPARTED"},
         "passengers": {"$elemMatch": {"pax_id": pax["pax_id"], "acceptance_status": "CKIN"}}},
        {"$set": {"passengers.$.acceptance_status": "BOARDED", "passengers.$.boarded_at": now}, "$inc": VERSION_INC})
    if r.matched_count == 0:
        raise HTTPException(409, "Statut modifié entre-temps : rescannez la carte")
    warnings = [] if pax.get("apis_verified") else ["APIS non vérifié"]
    await audit(db, agent, "BOARD", flight_id, pax["pax_id"], method="scan" if card else "manual")
    return {"status": "BOARDED", "passenger": {**_summary(pax), "boarded_at": now}, "warnings": warnings,
            "gate": gate_status(await _flight(flight_id))}


@router.post("/flights/{flight_id}/deboard")
async def deboard(flight_id: str, body: DeboardRequest, agent: dict = Depends(require("GATE", "SUPERVISOR"))):
    flight = await _flight(flight_id)
    if flight.get("status") == "DEPARTED":
        raise HTTPException(409, "Vol parti : débarquement impossible ici")
    r = await db.flights.update_one(
        {"_id": flight_id, "passengers": {"$elemMatch": {"pax_id": body.pax_id, "acceptance_status": "BOARDED"}}},
        {"$set": {"passengers.$.acceptance_status": "CKIN", "passengers.$.boarded_at": None}, "$inc": VERSION_INC})
    if r.matched_count == 0:
        raise HTTPException(409, "Passager non embarqué")
    await audit(db, agent, "DEBOARD", flight_id, body.pax_id)
    return {"status": "DEBOARDED", "gate": gate_status(await _flight(flight_id))}
