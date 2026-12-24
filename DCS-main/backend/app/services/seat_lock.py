"""Attribution atomique de siège (MongoDB find_one_and_update).

Chaque écriture sur le plan ou sur l'état d'un passager incrémente `seat_map_version` :
le changement d'appareil s'en sert pour détecter une modification concurrente."""
import re
from datetime import datetime, timedelta, timezone
from pymongo import ReturnDocument

SEAT_RE = re.compile(r"^\d{1,2}[A-K]$")


def validate_seat(seat: str) -> str:
    seat = seat.upper()
    if not SEAT_RE.match(seat):
        raise ValueError(f"Siège invalide: {seat}")
    return seat


VERSION_INC = {"seat_map_version": 1}


async def lock_seat(db, flight_id: str, pax_id: str, seat: str, ttl: int = 60, cabin: str | None = None):
    """Pose un verrou LOCKED si le siège est AVAILABLE (et de la cabine `cabin` si fournie)
    et le pax inscrit sur le vol. Renvoie le document (après update) ou None."""
    seat = validate_seat(seat)
    expires = datetime.now(timezone.utc) + timedelta(seconds=ttl)
    flt = {
        "_id": flight_id,
        "status": {"$in": ["OPEN", "CLOSED"]},  # CLOSED : changement de siège à la porte (contrôlé par la route)
        f"seat_map.{seat}.status": "AVAILABLE",
        "passengers": {"$elemMatch": {"pax_id": pax_id, "acceptance_status": {"$in": ["BOOKED", "CKIN"]}}},
    }
    if cabin:
        flt[f"seat_map.{seat}.cabin"] = cabin
    return await db.flights.find_one_and_update(
        flt,
        {"$set": {
            f"seat_map.{seat}.status": "LOCKED",
            f"seat_map.{seat}.pax_id": pax_id,
            f"seat_map.{seat}.lock_expires": expires,
        }, "$inc": VERSION_INC},
        return_document=ReturnDocument.AFTER,
    )


async def release_seat(db, flight_id: str, pax_id: str, seat: str):
    """Libère le siège seulement s'il est détenu par ce pax (jamais celui d'un autre)."""
    seat = validate_seat(seat)
    await db.flights.update_one(
        {"_id": flight_id, f"seat_map.{seat}.pax_id": pax_id},
        {"$set": {f"seat_map.{seat}.status": "AVAILABLE", f"seat_map.{seat}.pax_id": None},
         "$unset": {f"seat_map.{seat}.lock_expires": ""}, "$inc": VERSION_INC},
    )


async def confirm_seat(db, flight_id: str, pax_id: str, seat: str, seq_number: str,
                       apis: dict | None = None) -> bool:
    """Passe le siège LOCKED -> OCCUPIED et le pax en CKIN.
    Renvoie False si le verrou n'est plus détenu par ce pax (expiré, purgé, repris)."""
    seat = validate_seat(seat)
    fields = {
        f"seat_map.{seat}.status": "OCCUPIED",
        "passengers.$.seat": seat,
        "passengers.$.acceptance_status": "CKIN",
        "passengers.$.seq_number": seq_number,
    }
    if apis:  # APIS vérifié seulement si un document a été lu et contrôlé
        fields["passengers.$.apis_verified"] = True
        fields.update({f"passengers.$.{k}": v for k, v in apis.items()})
    r = await db.flights.update_one(
        {"_id": flight_id, f"seat_map.{seat}.status": "LOCKED", f"seat_map.{seat}.pax_id": pax_id,
         "passengers.pax_id": pax_id},
        {"$set": fields, "$unset": {f"seat_map.{seat}.lock_expires": ""}, "$inc": VERSION_INC},
    )
    return r.matched_count == 1


async def purge_expired_locks(db):
    now = datetime.now(timezone.utc)
    async for f in db.flights.find({"status": "OPEN"}, {"seat_map": 1}):
        for s, v in f.get("seat_map", {}).items():
            if v.get("status") == "LOCKED" and v.get("lock_expires") and v["lock_expires"].replace(tzinfo=timezone.utc) < now:
                await release_seat(db, f["_id"], v["pax_id"], s)
