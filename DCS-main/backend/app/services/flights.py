"""Vols : création, application des listes passagers (PNL/ADL), synthèse et alertes."""
import re
from datetime import date, datetime, timezone

from app.core import airline_config
from app.core.pnl import ListPax, PassengerList
from app.core.seatmaps import build_seat_map, known_types

ACCEPTED = ("CKIN", "BOARDED")


class FlightError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def flight_id(flight_number: str, departure_date: str, destination: str) -> str:
    return f"{flight_number}_{departure_date.replace('-', '')}_{destination}"


def new_flight(flight_number: str, departure_date: str, origin: str, destination: str,
               std: str, aircraft_type: str) -> dict:
    fno, org, dst, ac = flight_number.upper(), origin.upper(), destination.upper(), aircraft_type.upper()
    if not re.fullmatch(r"[A-Z0-9]{2}\d{1,4}", fno):
        raise FlightError(422, "Numéro de vol attendu : compagnie + 1 à 4 chiffres (ex. AA123)")
    if not (re.fullmatch(r"[A-Z]{3}", org) and re.fullmatch(r"[A-Z]{3}", dst)) or org == dst:
        raise FlightError(422, "Escales : deux codes IATA de 3 lettres, différents")
    try:
        date.fromisoformat(departure_date)
    except ValueError:
        raise FlightError(422, "Date de départ attendue au format AAAA-MM-JJ")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", std or ""):
        raise FlightError(422, "Heure de départ (STD, UTC) attendue au format HH:MM")
    if ac not in known_types():
        raise FlightError(422, f"Appareil inconnu : {ac} (configurés : {', '.join(known_types())})")
    return {"_id": flight_id(fno, departure_date, dst), "flight_number": fno, "departure_date": departure_date,
            "std": std, "origin": org, "destination": dst, "aircraft_type": ac, "status": "OPEN",
            "seat_map": build_seat_map(ac), "seat_map_version": 0, "passengers": []}


def cabin_of(booking_class: str) -> str | None:
    return airline_config.get().booking_classes.get(booking_class)


def _name(p) -> str:
    return f"{p['last_name']}/{p['first_name']}" if isinstance(p, dict) else f"{p.last_name}/{p.first_name}"


def _new_pax(lp: ListPax, cabin: str) -> dict:
    return {"pax_id": lp.pax_id, "pnr": lp.pnr, "last_name": lp.last_name, "first_name": lp.first_name,
            "eticket": lp.eticket, "cabin": cabin, "booking_class": lp.booking_class, "seat": None,
            "acceptance_status": "BOOKED", "seq_number": None, "apis_verified": False, "bags": [], "ssr": lp.ssr}


def apply_list(flight: dict, plist: PassengerList) -> tuple[list[dict], dict]:
    """Nouvelle liste de passagers du vol + rapport. Un passager déjà accepté n'est jamais supprimé
    ni changé de cabine par une liste : l'agent doit d'abord annuler son enregistrement."""
    d = date.fromisoformat(flight["departure_date"])
    if (plist.flight_number != flight["flight_number"] or plist.origin != flight["origin"]
            or (plist.day, plist.month) != (d.day, d.month)):
        raise FlightError(422, f"La liste concerne {plist.flight_number}/{plist.day:02d}-{plist.month:02d} "
                               f"{plist.origin}, pas ce vol ({flight['flight_number']} du {d:%d/%m} {flight['origin']})")
    report = {"kind": plist.kind, "added": [], "removed": [], "updated": [], "warnings": [], "errors": list(plist.errors)}
    by_key = {(p["pnr"], p["last_name"], p["first_name"]): p for p in flight["passengers"]}
    result = {k: dict(p) for k, p in by_key.items()}
    listed = set()

    for lp in plist.passengers:
        if lp.destination != flight["destination"]:
            report["errors"].append(f"{_name(lp)} : destination {lp.destination}, ce vol va à {flight['destination']}")
            continue
        cabin = cabin_of(lp.booking_class)
        if not cabin:
            report["errors"].append(f"{_name(lp)} : classe {lp.booking_class} absente de booking_classes")
            continue
        listed.add(lp.key)
        cur = result.get(lp.key)
        accepted = cur is not None and cur.get("acceptance_status") in ACCEPTED

        if lp.action == "DEL":
            if cur is None:
                report["warnings"].append(f"{_name(lp)} : à supprimer mais absent du vol")
            elif accepted:
                report["warnings"].append(f"{_name(lp)} : supprimé par la réservation mais déjà ACCEPTÉ — "
                                          f"annulez son enregistrement si nécessaire")
            else:
                del result[lp.key]
                report["removed"].append(_name(lp))
            continue
        if cur is None:
            if lp.action == "CHG":
                report["warnings"].append(f"{_name(lp)} : modification d'un passager absent : ajouté")
            result[lp.key] = _new_pax(lp, cabin)
            report["added"].append(_name(lp))
            continue
        # passager existant : mise à jour (ADD sur un existant = rien de nouveau, CHG ou PNL = mise à jour)
        changes = {}
        if lp.eticket and lp.eticket != cur.get("eticket"):
            changes["eticket"] = lp.eticket
        if sorted(lp.ssr) != sorted(cur.get("ssr", [])) and (lp.action == "CHG" or plist.kind == "PNL"):
            changes["ssr"] = lp.ssr
        if cabin != cur.get("cabin", "Y"):
            if accepted:
                report["warnings"].append(f"{_name(lp)} : passe en cabine {cabin} mais déjà accepté en "
                                          f"{cur.get('cabin')} — à traiter au guichet")
            else:
                changes.update(cabin=cabin, booking_class=lp.booking_class)
        if changes:
            cur.update(changes)
            report["updated"].append(f"{_name(lp)} ({', '.join(changes)})")

    if plist.kind == "PNL":  # liste complète : les non-acceptés absents de la liste ont été annulés
        for k, p in list(result.items()):
            if k not in listed:
                if p.get("acceptance_status") in ACCEPTED:
                    report["warnings"].append(f"{_name(p)} : absent de la PNL mais déjà accepté — conservé")
                elif p.get("acceptance_status") == "BOOKED":
                    del result[k]
                    report["removed"].append(_name(p))
    return list(result.values()), report


def departure_dt(flight: dict) -> datetime | None:
    if not flight.get("std"):
        return None
    return datetime.fromisoformat(f"{flight['departure_date']}T{flight['std']}:00+00:00")


def summarize(flight: dict, now: datetime | None = None) -> dict:
    """Synthèse d'un vol pour la liste et le tableau de bord, avec ses alertes."""
    now = now or datetime.now(timezone.utc)
    pax = flight.get("passengers", [])
    count = lambda *s: sum(1 for p in pax if p.get("acceptance_status") in s)  # noqa: E731
    seats = flight.get("seat_map", {})
    sellable = sum(1 for s in seats.values() if s.get("status") != "BLOCKED")
    accepted, boarded = count(*ACCEPTED), count("BOARDED")
    bags = sum(1 for p in pax if p.get("acceptance_status") in ACCEPTED
               for b in p.get("bags", []) if b.get("status") != "OFFLOADED")
    dep = departure_dt(flight)
    minutes = int((dep - now).total_seconds() // 60) if dep else None
    alerts = []
    if flight.get("status") != "DEPARTED":
        unseated = sum(1 for p in pax if p.get("acceptance_status") == "CKIN" and not p.get("seat"))
        no_apis = sum(1 for p in pax if p.get("acceptance_status") in ACCEPTED and not p.get("apis_verified"))
        missing = count("CKIN")
        if unseated:
            alerts.append({"level": "error", "text": f"{unseated} passager(s) accepté(s) sans siège"})
        if minutes is not None:
            if minutes < 0:
                alerts.append({"level": "error", "text": f"Heure de départ dépassée de {-minutes} min"})
            if flight.get("status") == "OPEN" and minutes <= 45:
                alerts.append({"level": "warning", "text": f"Enregistrement encore ouvert à {max(minutes, 0)} min du départ"})
            if missing and minutes <= 20:
                alerts.append({"level": "error", "text": f"{missing} passager(s) non embarqué(s) à {max(minutes, 0)} min du départ"})
        if no_apis:
            alerts.append({"level": "info", "text": f"{no_apis} passager(s) sans APIS vérifié"})
    return {
        "id": flight["_id"], "flight_number": flight["flight_number"], "departure_date": flight["departure_date"],
        "std": flight.get("std"), "origin": flight["origin"], "destination": flight["destination"],
        "aircraft_type": flight.get("aircraft_type"), "status": flight.get("status"),
        "minutes_to_departure": minutes, "seats": sellable,
        "booked": count("BOOKED") + accepted, "accepted": accepted, "boarded": boarded,
        "load_factor": round(100 * accepted / sellable) if sellable else 0, "bags": bags, "alerts": alerts,
    }
