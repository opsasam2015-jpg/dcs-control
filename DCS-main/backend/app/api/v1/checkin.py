import logging

from fastapi import APIRouter, BackgroundTasks, HTTPException
from app.db import db
from app.config import settings
from app.core.sabre_client import sabre_checkin_call, sabre_cancel_call
from app.core.iata_parser import generate_pectab, emit_bsm_event, emit_ldm
from app.core import airline_config
from app.core.seatmaps import aircraft_types
from app.models.flight_doc import CheckinRequest, CheckinResponse, EquipmentChangeRequest
from app.services import seat_lock
from app.services.apis import apis_fields, document_matches
from app.services.equipment import EquipmentChangeError, change_equipment
from app.services.audit import audit
from app.services.host_link import enqueue
from fastapi import Depends
from app.api.deps import require

router = APIRouter()
log = logging.getLogger("dcs.checkin")


async def _find_pax(flight_id: str, pax_id: str):
    f = await db.flights.find_one({"_id": flight_id, "passengers.pax_id": pax_id}, {"passengers.$": 1})
    return f["passengers"][0] if f else None


@router.get("/flights/{flight_id}")
async def get_flight(flight_id: str):
    f = await db.flights.find_one({"_id": flight_id})
    if not f:
        raise HTTPException(404, "Vol introuvable")
    return f


@router.get("/flights/{flight_id}/passengers")
async def search_passengers(flight_id: str, q: str = ""):
    f = await db.flights.find_one({"_id": flight_id}, {"passengers": 1})
    if not f:
        raise HTTPException(404, "Vol introuvable")
    q = q.upper()
    return [p for p in f["passengers"]
            if not q or q in p["last_name"].upper() or q == p["pnr"] or q == p["eticket"]]


@router.get("/aircraft-types")
async def list_aircraft_types():
    """Configurations cabine disponibles pour un changement d'appareil."""
    return aircraft_types()


@router.post("/flights/{flight_id}/equipment-change")
async def equipment_change(flight_id: str, body: EquipmentChangeRequest, background_tasks: BackgroundTasks,
                           agent: dict = Depends(require("SUPERVISOR"))):
    """Changement d'appareil. apply=false : simulation (rapport seul) ; apply=true : application.
    Les passagers déplacés doivent recevoir une nouvelle carte ; ceux « UNASSIGNED » restent
    acceptés sans siège et sont à replacer par l'agent."""
    try:
        report = await change_equipment(db, flight_id, body.aircraft_type.upper(), body.apply)
    except EquipmentChangeError as e:
        raise HTTPException(e.status, str(e))
    if report["applied"]:
        background_tasks.add_task(emit_ldm, db, flight_id)
        await audit(db, agent, "EQUIPMENT_CHANGE", flight_id, from_type=report["from_type"],
                    to_type=report["to_type"], summary=report["summary"])
    return report


def not_exit_eligible() -> set[str]:
    """Services spéciaux incompatibles avec un rang d'issue de secours (configuration compagnie)."""
    return set(airline_config.get().exit_row_ineligible_ssr)


@router.post("/flights/{flight_id}/checkin", response_model=CheckinResponse)
async def accept_passenger(flight_id: str, body: CheckinRequest, background_tasks: BackgroundTasks,
                           agent: dict = Depends(require("CHECKIN", "GATE", "SUPERVISOR"))):
    before = await _find_pax(flight_id, body.pax_id)
    if agent["role"] == "GATE" and before and before.get("acceptance_status") == "BOOKED":
        raise HTTPException(403, "À la porte : changement de siège uniquement, pas de nouvelle acceptation")
    r = await accept(flight_id, body, background_tasks)
    action = "ACCEPT" if before and before.get("acceptance_status") == "BOOKED" else "SEAT_CHANGE"
    await audit(db, agent, action, flight_id, body.pax_id, seat=r.seat, seq=r.seq_number,
                previous_seat=(before or {}).get("seat"), apis=bool(body.document))
    return r


async def accept(flight_id: str, body: CheckinRequest, background_tasks: BackgroundTasks) -> CheckinResponse:
    """Acceptation (ou changement de siège) d'un passager. Lève HTTPException en cas de refus."""
    try:
        seat = seat_lock.validate_seat(body.requested_seat)
    except ValueError as e:
        raise HTTPException(422, str(e))

    current = await _find_pax(flight_id, body.pax_id)

    # 0. Contrôle du document lu (MRZ) contre la réservation
    apis = None
    if body.document:
        if current and not document_matches(current, body.document):
            raise HTTPException(422, "Le document scanné ne correspond pas au passager sélectionné")
        apis = apis_fields(body.document)

    # 0bis. Passager déjà accepté sur ce siège : réponse idempotente (réimpression)
    if current and current.get("acceptance_status") == "CKIN" and current.get("seat") == seat:
        if apis:
            await db.flights.update_one(
                {"_id": flight_id, "passengers.pax_id": body.pax_id},
                {"$set": {"passengers.$.apis_verified": True,
                          **{f"passengers.$.{k}": v for k, v in apis.items()}},
                 "$inc": seat_lock.VERSION_INC})
        flight = await db.flights.find_one({"_id": flight_id})
        return CheckinResponse(status="CHECKED_IN", seat=seat, seq_number=current["seq_number"],
                               pectab=generate_pectab(flight, current, seat, current["seq_number"]))

    # 0ter. Statut du vol, cabine du siège = cabine du billet
    pax_cabin = (current or {}).get("cabin", "Y")
    if current:
        f = await db.flights.find_one({"_id": flight_id}, {f"seat_map.{seat}": 1, "status": 1})
        fstatus = (f or {}).get("status")
        if fstatus == "CLOSED" and current.get("acceptance_status") == "BOOKED":
            raise HTTPException(409, "Enregistrement fermé : plus de nouvelle acceptation (rouvrir le vol si nécessaire)")
        if fstatus == "DEPARTED":
            raise HTTPException(409, "Vol parti")
        seat_info = (f or {}).get("seat_map", {}).get(seat)
        if seat_info and seat_info.get("cabin", "Y") != pax_cabin:
            raise HTTPException(409, f"Le siège {seat} est en cabine {seat_info.get('cabin')}, "
                                     f"le passager voyage en cabine {pax_cabin}")
        blocking = sorted(set(current.get("ssr", [])) & not_exit_eligible())
        if seat_info and seat_info.get("exit_row") and blocking:
            raise HTTPException(409, f"{seat} est en rang d'issue de secours : passager non éligible "
                                     f"({', '.join(blocking)})")

    # 1. Verrou atomique
    flight = await seat_lock.lock_seat(db, flight_id, body.pax_id, seat, settings.lock_ttl_seconds,
                                       cabin=pax_cabin if current else None)
    if not flight:
        raise HTTPException(409, "Siège déjà occupé, vol fermé, ou passager introuvable")
    pax = next(p for p in flight["passengers"] if p["pax_id"] == body.pax_id)
    previous_seat = pax.get("seat")
    pax_for_host = {**pax, **(apis or {})}  # le document scanné prime sur les données du dossier

    # 2. Hôte central
    resp = await sabre_checkin_call(flight_id, body.pax_id, seat, pax_for_host)
    if not resp.success:
        await seat_lock.release_seat(db, flight_id, body.pax_id, seat)  # rollback du verrou
        raise HTTPException(400, resp.error_message)

    # 3. Confirmation (le verrou doit toujours être à nous)
    if not await seat_lock.confirm_seat(db, flight_id, body.pax_id, seat, resp.seq_number, apis):
        undo = await sabre_cancel_call(flight_id, body.pax_id, resp.seq_number)
        await seat_lock.release_seat(db, flight_id, body.pax_id, seat)
        if not undo.success:
            await enqueue(db, "CANCEL", {"flight_id": flight_id, "pax_id": body.pax_id, "seq_number": resp.seq_number},
                          f"verrou du siège {seat} perdu, annulation immédiate refusée : {undo.error_message}")
            raise HTTPException(503, f"Verrou du siège perdu et annulation Sabre momentanément impossible "
                                     f"({undo.error_message}) : annulation programmée en reprise automatique "
                                     f"(séquence {resp.seq_number}). Recommencez l'acceptation.")
        raise HTTPException(409, "Le verrou du siège a expiré pendant l'appel à l'hôte ; "
                                 "enregistrement annulé, recommencez")

    # 3bis. Changement de siège : libération de l'ancien, une fois le nouveau confirmé
    if previous_seat and previous_seat != seat:
        await seat_lock.release_seat(db, flight_id, body.pax_id, previous_seat)

    # 4. Messages IATA asynchrones
    background_tasks.add_task(emit_bsm_event, db, flight_id, body.pax_id)

    # 5. Flux d'impression
    pectab = generate_pectab(flight, {**pax, **(apis or {})}, seat, resp.seq_number)
    return CheckinResponse(status="CHECKED_IN", seat=seat, seq_number=resp.seq_number, pectab=pectab)


@router.get("/flights/{flight_id}/passengers/{pax_id}/boarding-pass")
async def boarding_pass(flight_id: str, pax_id: str):
    """Réimpression de la carte d'accès à bord d'un passager déjà accepté."""
    flight = await db.flights.find_one({"_id": flight_id})
    pax = next((p for p in (flight or {}).get("passengers", []) if p["pax_id"] == pax_id), None)
    if not pax:
        raise HTTPException(404, "Passager introuvable")
    if pax.get("acceptance_status") not in ("CKIN", "BOARDED") or not pax.get("seat"):
        raise HTTPException(409, "Passager non enregistré : aucune carte à imprimer")
    return {"seat": pax["seat"], "seq_number": pax["seq_number"],
            "pectab": generate_pectab(flight, pax, pax["seat"], pax["seq_number"])}


@router.post("/flights/{flight_id}/cancel")
async def cancel_checkin(flight_id: str, pax_id: str, background_tasks: BackgroundTasks,
                         agent: dict = Depends(require("CHECKIN", "SUPERVISOR"))):
    pax = await _find_pax(flight_id, pax_id)
    if not pax:
        raise HTTPException(404, "Passager introuvable")
    status = pax.get("acceptance_status")
    flight_status = (await db.flights.find_one({"_id": flight_id}, {"status": 1}) or {}).get("status")
    if flight_status == "DEPARTED":
        raise HTTPException(409, "Vol parti : annulation impossible")
    if status == "BOARDED":
        raise HTTPException(409, "Passager déjà embarqué : un débarquement est nécessaire avant l'annulation")
    if status != "CKIN":
        raise HTTPException(409, f"Passager non enregistré (statut {status}) : rien à annuler")

    # 1. Hôte central d'abord : en cas d'échec, l'état local reste inchangé
    resp = await sabre_cancel_call(flight_id, pax_id, pax.get("seq_number"))
    if not resp.success:
        raise HTTPException(400, resp.error_message)

    # 2. Retour à BOOKED, seulement si le passager est toujours CKIN (pas embarqué entre-temps)
    r = await db.flights.update_one(
        {"_id": flight_id, "passengers": {"$elemMatch": {"pax_id": pax_id, "acceptance_status": "CKIN"}}},
        {"$set": {"passengers.$.acceptance_status": "BOOKED", "passengers.$.seat": None,
                  "passengers.$.seq_number": None}, "$inc": seat_lock.VERSION_INC})
    if r.matched_count == 0:
        log.error("Annulation Sabre faite mais statut local modifié entre-temps : %s/%s", flight_id, pax_id)
        raise HTTPException(409, "Le statut du passager a changé pendant l'annulation : vérifiez le dossier")

    # 3. Libération du siège
    if pax.get("seat"):
        await seat_lock.release_seat(db, flight_id, pax_id, pax["seat"])

    # 4. BSM de suppression + LDM recalculé
    background_tasks.add_task(emit_bsm_event, db, flight_id, pax_id, True)
    await audit(db, agent, "CANCEL", flight_id, pax_id, seat=pax.get("seat"))
    return {"status": "CANCELLED"}
