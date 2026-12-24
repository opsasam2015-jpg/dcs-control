"""Vols du jour, création d'un vol, import des listes passagers (PNL/ADL), tableau de bord."""
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import require
from app.core.pnl import PnlError, parse
from app.db import db
from app.services.audit import audit
from app.services.flights import FlightError, apply_list, new_flight, summarize
from app.services.seat_lock import VERSION_INC

router = APIRouter()


class NewFlight(BaseModel):
    flight_number: str
    departure_date: str
    std: str = Field(description="heure de départ prévue, UTC, HH:MM")
    origin: str
    destination: str
    aircraft_type: str


class PassengerListRequest(BaseModel):
    text: str = Field(min_length=10, max_length=500_000)
    dry_run: bool = False  # true : rapport seulement, rien n'est modifié


def _day(d: str | None) -> str:
    if not d:
        return datetime.now(timezone.utc).date().isoformat()
    try:
        return date.fromisoformat(d).isoformat()
    except ValueError:
        raise HTTPException(422, "Date attendue au format AAAA-MM-JJ")


async def _flights_of(day: str) -> list[dict]:
    return [f async for f in db.flights.find({"departure_date": day})]


@router.get("/flights")
async def list_flights(date: str | None = None):
    """Vols d'une journée (défaut : aujourd'hui, UTC), par heure de départ."""
    flights = [summarize(f) for f in await _flights_of(_day(date))]
    return sorted(flights, key=lambda f: (f["std"] or "99:99", f["flight_number"]))


@router.get("/flight-dates")
async def flight_dates():
    """Dates ayant des vols, pour le sélecteur de l'interface."""
    return sorted(await db.flights.distinct("departure_date"))


@router.post("/flights", status_code=201)
async def create_flight(body: NewFlight, agent: dict = Depends(require("SUPERVISOR"))):
    try:
        doc = new_flight(body.flight_number, body.departure_date, body.origin, body.destination,
                         body.std, body.aircraft_type)
    except FlightError as e:
        raise HTTPException(e.status, str(e))
    if await db.flights.find_one({"_id": doc["_id"]}, {"_id": 1}):
        raise HTTPException(409, f"Le vol {doc['flight_number']} du {doc['departure_date']} existe déjà")
    await db.flights.insert_one(doc)
    await audit(db, agent, "FLIGHT_CREATE", doc["_id"], aircraft=doc["aircraft_type"], std=doc["std"])
    return summarize(doc)


@router.post("/flights/{flight_id}/passenger-list")
async def import_passenger_list(flight_id: str, body: PassengerListRequest,
                                agent: dict = Depends(require("SUPERVISOR"))):
    """Applique une PNL (liste complète) ou une ADL (ajouts / suppressions / modifications)."""
    flight = await db.flights.find_one({"_id": flight_id})
    if not flight:
        raise HTTPException(404, "Vol introuvable")
    if flight.get("status") != "OPEN":
        raise HTTPException(409, "Listes passagers acceptées seulement avant la fermeture de l'enregistrement")
    try:
        plist = parse(body.text)
        passengers, report = apply_list(flight, plist)
    except PnlError as e:
        raise HTTPException(422, f"Liste illisible : {e}")
    except FlightError as e:
        raise HTTPException(e.status, str(e))
    report["dry_run"] = body.dry_run
    report["total"] = len(passengers)
    if body.dry_run:
        return report
    version = flight.get("seat_map_version")
    r = await db.flights.update_one(
        {"_id": flight_id, "seat_map_version": version if version is not None else {"$exists": False}},
        {"$set": {"passengers": passengers}, "$inc": VERSION_INC})
    if r.matched_count == 0:
        raise HTTPException(409, "Le vol a été modifié pendant l'import (acceptation en cours ?) : relancez")
    await audit(db, agent, f"{plist.kind}_IMPORT", flight_id, added=len(report["added"]),
                removed=len(report["removed"]), updated=len(report["updated"]), errors=len(report["errors"]))
    return report


@router.get("/dashboard", dependencies=[Depends(require("SUPERVISOR"))])
async def dashboard(date: str | None = None):
    day = _day(date)
    flights = sorted((summarize(f) for f in await _flights_of(day)),
                     key=lambda f: (f["std"] or "99:99", f["flight_number"]))
    totals = {k: sum(f[k] for f in flights) for k in ("booked", "accepted", "boarded", "bags")}
    totals.update(flights=len(flights), alerts=sum(1 for f in flights for a in f["alerts"] if a["level"] == "error"))
    return {"date": day, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "totals": totals, "flights": flights}
