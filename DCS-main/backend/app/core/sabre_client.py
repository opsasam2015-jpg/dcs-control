"""Connecteur asynchrone Sabre. Mode mock par défaut (SABRE_MOCK=true)."""
import itertools
import httpx
from dataclasses import dataclass
from typing import Optional
from app.config import settings
from app.services.host_link import journaled

_seq = itertools.count(42)


@dataclass
class SabreResponse:
    success: bool
    seq_number: Optional[str] = None
    error_message: Optional[str] = None


@journaled("CHECKIN")
async def sabre_checkin_call(flight_id: str, pax_id: str, seat: str, pax: dict | None = None) -> SabreResponse:
    if settings.sabre_mock:
        # Règle de démo : passeport expiré => rejet TIMATIC
        if pax and pax.get("passport_expiry") and pax["passport_expiry"] < "2027-01-01":
            return SabreResponse(False, error_message="TIMATIC: passeport expire dans moins de 6 mois")
        return SabreResponse(True, seq_number=f"{next(_seq):04d}")

    # NOTE: adapter au contrat réel (ACS_PassengerCheckInRQ / REST) de votre contrat Sabre.
    payload = {"flightId": flight_id, "paxId": pax_id, "seat": seat}
    if pax and pax.get("passport_number"):
        payload["travelDocument"] = {
            "number": pax["passport_number"], "nationality": pax.get("nationality"),
            "expiry": pax.get("passport_expiry"),
            "surname": pax.get("last_name"), "givenName": pax.get("first_name"),
        }
    try:
        async with httpx.AsyncClient(timeout=3.0) as c:
            r = await c.post(f"{settings.sabre_base_url}/v1/checkin",
                             json=payload, headers={"Authorization": f"Bearer {settings.sabre_token}"})
        if r.status_code != 200:
            return SabreResponse(False, error_message=f"Sabre HTTP {r.status_code}")
        d = r.json()
        return SabreResponse(True, seq_number=str(d.get("sequenceNumber", "0000")).zfill(4))
    except httpx.HTTPError as e:
        return SabreResponse(False, error_message=f"Sabre indisponible: {e}")


@journaled("CANCEL")
async def sabre_cancel_call(flight_id: str, pax_id: str, seq_number: str | None = None) -> SabreResponse:
    """Annule l'enregistrement côté hôte (rollback ou annulation agent)."""
    if settings.sabre_mock:
        return SabreResponse(True, seq_number=seq_number)

    # NOTE: adapter au contrat réel (ACS_PassengerCancelRQ / REST) de votre contrat Sabre.
    payload = {"flightId": flight_id, "paxId": pax_id, "sequenceNumber": seq_number}
    try:
        async with httpx.AsyncClient(timeout=3.0) as c:
            r = await c.post(f"{settings.sabre_base_url}/v1/checkin/cancel",
                             json=payload, headers={"Authorization": f"Bearer {settings.sabre_token}"})
        if r.status_code != 200:
            return SabreResponse(False, error_message=f"Sabre HTTP {r.status_code}")
        return SabreResponse(True, seq_number=seq_number)
    except httpx.HTTPError as e:
        return SabreResponse(False, error_message=f"Sabre indisponible: {e}")


@journaled("EQUIPMENT")
async def sabre_equipment_change(flight_id: str, from_type: str | None, to_type: str,
                                 reseats: list[dict]) -> SabreResponse:
    """Transmet un changement d'appareil et les réaffectations de sièges à l'hôte.
    reseats : [{"pax_id", "old_seat", "new_seat" (None = sans siège)}]."""
    if settings.sabre_mock:
        return SabreResponse(True)

    # NOTE: adapter au contrat réel (changement d'équipement / ACS) de votre contrat Sabre.
    payload = {"flightId": flight_id, "fromEquipment": from_type, "toEquipment": to_type,
               "reseats": [{"paxId": r["pax_id"], "oldSeat": r["old_seat"], "newSeat": r["new_seat"]} for r in reseats]}
    try:
        async with httpx.AsyncClient(timeout=5.0) as c:
            r = await c.post(f"{settings.sabre_base_url}/v1/flights/equipment-change",
                             json=payload, headers={"Authorization": f"Bearer {settings.sabre_token}"})
        if r.status_code != 200:
            return SabreResponse(False, error_message=f"Sabre HTTP {r.status_code}")
        return SabreResponse(True)
    except httpx.HTTPError as e:
        return SabreResponse(False, error_message=f"Sabre indisponible: {e}")
