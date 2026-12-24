"""Bagages en soute : ajout (avec étiquette et excédent), suppression, réimpression d'étiquette."""
from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, Field
from pymongo import ReturnDocument

from app.core.baggage_rules import airline_numeric, assess, max_bag_kg
from app.core.iata_parser import emit_bsm_event, generate_btp
from app.db import db
from app.services.seat_lock import VERSION_INC
from app.services.audit import audit
from fastapi import Depends
from app.api.deps import require

router = APIRouter()


class AddBagRequest(BaseModel):
    weight_kg: float = Field(gt=0, le=99)
    accept_excess: bool = False  # l'agent confirme que l'excédent a été encaissé


async def _flight_and_pax(flight_id: str, pax_id: str):
    flight = await db.flights.find_one({"_id": flight_id})
    if not flight:
        raise HTTPException(404, "Vol introuvable")
    pax = next((p for p in flight["passengers"] if p["pax_id"] == pax_id), None)
    if not pax:
        raise HTTPException(404, "Passager introuvable")
    return flight, pax


async def _next_tag(carrier: str) -> str:
    """Plaque bagage IATA à 10 chiffres : 0 + code numérique compagnie (3) + numéro de série (6)."""
    c = await db.counters.find_one_and_update(
        {"_id": f"bagtag_{carrier}"}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER)
    return f"0{airline_numeric(carrier)}{c['seq'] % 1_000_000:06d}"


@router.get("/flights/{flight_id}/passengers/{pax_id}/bags")
async def list_bags(flight_id: str, pax_id: str):
    _, pax = await _flight_and_pax(flight_id, pax_id)
    bags = pax.get("bags", [])
    return {"bags": bags, "baggage": assess(pax.get("cabin", "Y"), bags)}


@router.post("/flights/{flight_id}/passengers/{pax_id}/bags")
async def add_bag(flight_id: str, pax_id: str, body: AddBagRequest, background_tasks: BackgroundTasks,
                  agent: dict = Depends(require("CHECKIN", "GATE", "SUPERVISOR"))):
    flight, pax = await _flight_and_pax(flight_id, pax_id)
    if flight.get("status") not in ("OPEN", "CLOSED"):
        raise HTTPException(409, "Vol parti : plus d'ajout de bagage possible")
    if pax.get("acceptance_status") != "CKIN":
        raise HTTPException(409, "Le passager doit être accepté (et pas encore embarqué) pour enregistrer un bagage")
    weight = round(body.weight_kg, 1)
    if weight > max_bag_kg():
        raise HTTPException(422, f"Bagage de {weight:g} kg refusé en soute (maximum {max_bag_kg():g} kg) : à envoyer en fret")

    bags = pax.get("bags", [])
    new = assess(pax.get("cabin", "Y"), bags + [{"weight_kg": weight}])
    due = new["items"][-1]
    if due["amount"] and not body.accept_excess:
        raise HTTPException(409, {
            "code": "EXCESS_BAGGAGE",
            "message": f"Excédent : {due['amount']} {new['currency']} à encaisser "
                       f"({', '.join(c['label'] for c in due['charges'])})",
            "charges": due["charges"], "amount": due["amount"], "currency": new["currency"],
        })

    bag = {"tag_number": await _next_tag(flight["flight_number"][:2]), "weight_kg": weight,
           "status": "TAGGED", "excess_paid": due["amount"]}
    r = await db.flights.update_one(
        {"_id": flight_id, "passengers": {"$elemMatch": {"pax_id": pax_id, "acceptance_status": "CKIN"}}},
        {"$push": {"passengers.$.bags": bag}, "$inc": VERSION_INC})
    if r.matched_count == 0:
        raise HTTPException(409, "Le statut du passager a changé : réessayez")

    background_tasks.add_task(emit_bsm_event, db, flight_id, pax_id, False, [bag])
    await audit(db, agent, "BAG_ADD", flight_id, pax_id, tag=bag["tag_number"], weight_kg=weight,
                excess=due["amount"])
    return {"bag": bag, "btp": generate_btp(flight, pax, bag),
            "baggage": assess(pax.get("cabin", "Y"), bags + [bag])}


@router.delete("/flights/{flight_id}/passengers/{pax_id}/bags/{tag}")
async def remove_bag(flight_id: str, pax_id: str, tag: str, background_tasks: BackgroundTasks,
                     agent: dict = Depends(require("CHECKIN", "SUPERVISOR"))):
    flight, pax = await _flight_and_pax(flight_id, pax_id)
    if flight.get("status") == "DEPARTED":
        raise HTTPException(409, "Vol parti : suppression impossible")
    bag = next((b for b in pax.get("bags", []) if b["tag_number"] == tag), None)
    if not bag:
        raise HTTPException(404, "Bagage introuvable")
    if bag.get("status") != "TAGGED":
        raise HTTPException(409, f"Bagage déjà {bag.get('status')} : à décharger par la piste avant suppression")
    i = next(k for k, p in enumerate(flight["passengers"]) if p["pax_id"] == pax_id)
    current = pax.get("bags", [])
    r = await db.flights.update_one(
        # concurrence optimiste : la liste des bagages ne doit pas avoir changé depuis la lecture
        {"_id": flight_id, f"passengers.{i}.pax_id": pax_id, f"passengers.{i}.bags": current},
        {"$set": {f"passengers.{i}.bags": [b for b in current if b["tag_number"] != tag]}, "$inc": VERSION_INC})
    if r.matched_count == 0:
        raise HTTPException(409, "Bagages modifiés entre-temps : réessayez")
    background_tasks.add_task(emit_bsm_event, db, flight_id, pax_id, True, [bag])
    await audit(db, agent, "BAG_REMOVE", flight_id, pax_id, tag=tag)
    return {"status": "REMOVED", "tag_number": tag,
            "note": "Excédent éventuellement encaissé à rembourser selon la politique de la compagnie"
            if bag.get("excess_paid") else None}


@router.get("/flights/{flight_id}/passengers/{pax_id}/bags/{tag}/label")
async def bag_label(flight_id: str, pax_id: str, tag: str):
    flight, pax = await _flight_and_pax(flight_id, pax_id)
    bag = next((b for b in pax.get("bags", []) if b["tag_number"] == tag), None)
    if not bag:
        raise HTTPException(404, "Bagage introuvable")
    return {"btp": generate_btp(flight, pax, bag)}
