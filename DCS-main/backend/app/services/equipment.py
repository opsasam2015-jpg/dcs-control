"""Changement d'appareil : nouveau plan cabine et réaffectation des passagers déjà placés.

Règles de réaffectation, dans l'ordre de priorité des passagers (embarqués, puis acceptés par
numéro de séquence) :
1. garder le même siège s'il existe dans la nouvelle configuration, dans la même cabine ;
2. sinon, le siège libre le plus proche dans la même cabine : rang le plus proche, puis même
   type de siège (hublot, couloir, milieu), puis lettre la plus proche ;
   un passager n'est jamais placé d'office en rang d'issue de secours (critères d'éligibilité
   à vérifier par l'agent), sauf s'il y était déjà ;
3. sinon, le passager reste accepté mais SANS siège : à replacer par l'agent.

Si une cabine n'a pas assez de sièges, ce sont les passagers les moins prioritaires qui restent
sans siège (décidé avant toute réaffectation), quel que soit le siège qu'ils occupaient.
"""
from datetime import datetime, timezone

import logging

from app.core.sabre_client import sabre_equipment_change
from app.core.seatmaps import build_seat_map, known_types
from app.services.seat_lock import VERSION_INC

SEATED = ("BOARDED", "CKIN")


class EquipmentChangeError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _split(seat: str) -> tuple[int, str]:
    return int(seat[:-1]), seat[-1]


def _priority(p: dict):
    seq = p.get("seq_number") or "99999"
    return (0 if p.get("acceptance_status") == "BOARDED" else 1, int(seq) if seq.isdigit() else 99999, p["pax_id"])


def plan_reassignment(passengers: list[dict], old_map: dict, new_map: dict) -> list[dict]:
    """Calcule la réaffectation sans rien modifier. Renvoie une ligne par passager placé :
    {pax_id, name, cabin, old_seat, new_seat, action: KEPT|MOVED|UNASSIGNED, reason}."""
    seated = sorted((p for p in passengers if p.get("seat") and p.get("acceptance_status") in SEATED),
                    key=_priority)
    taken: set[str] = set()

    def free(seat: str, cabin: str) -> bool:
        s = new_map.get(seat)
        return bool(s) and s["status"] == "AVAILABLE" and s["cabin"] == cabin and seat not in taken

    result: dict[str, dict] = {}
    # 0. capacité insuffisante dans une cabine : les moins prioritaires restent sans siège
    for cabin in {p.get("cabin", "Y") for p in seated}:
        in_cabin = [p for p in seated if p.get("cabin", "Y") == cabin]
        capacity = sum(1 for s in new_map.values() if s["cabin"] == cabin and s["status"] == "AVAILABLE")
        for p in in_cabin[capacity:]:
            result[p["pax_id"]] = {"new_seat": None, "action": "UNASSIGNED",
                                   "reason": f"Cabine {cabin} pleine sur le nouvel appareil : à replacer par l'agent"}

    def was_exit(p: dict) -> bool:
        return bool(old_map.get(p["seat"], {}).get("exit_row"))

    # 1. même siège (sauf s'il devient un siège d'issue de secours pour un passager qui n'y était pas)
    for p in seated:
        cabin = p.get("cabin", "Y")
        if p["pax_id"] not in result and free(p["seat"], cabin) and (was_exit(p) or not new_map[p["seat"]]["exit_row"]):
            taken.add(p["seat"])
            result[p["pax_id"]] = {"new_seat": p["seat"], "action": "KEPT", "reason": "Même siège disponible"}

    # rangs déjà attribués à chaque dossier (pour rapprocher les membres d'un même PNR)
    pnr_rows: dict[str, set[int]] = {}
    for p in seated:
        if p["pax_id"] in result and result[p["pax_id"]]["new_seat"]:
            pnr_rows.setdefault(p.get("pnr", ""), set()).add(_split(result[p["pax_id"]]["new_seat"])[0])

    # 2. siège le plus proche dans la même cabine
    for p in seated:
        if p["pax_id"] in result:
            continue
        cabin = p.get("cabin", "Y")
        old_row, old_letter = _split(p["seat"])
        old_info = old_map.get(p["seat"], {})
        kind = old_info.get("kind")
        candidates = [s for s in new_map if free(s, cabin) and (was_exit(p) or not new_map[s]["exit_row"])]
        if not candidates:
            result[p["pax_id"]] = {"new_seat": None, "action": "UNASSIGNED",
                                   "reason": f"Plus de siège libre en cabine {cabin} : à replacer par l'agent"}
            continue

        companions = pnr_rows.get(p.get("pnr", ""), set())

        def score(s: str):
            row, letter = _split(s)
            return (abs(row - old_row), 0 if not companions or row in companions else 1,
                    0 if new_map[s].get("kind") == kind else 1, abs(ord(letter) - ord(old_letter)), row, letter)

        best = min(candidates, key=score)
        taken.add(best)
        pnr_rows.setdefault(p.get("pnr", ""), set()).add(_split(best)[0])
        target = new_map.get(p["seat"])
        why = ("Siège absent de la nouvelle configuration" if not target
               else "Siège d'une autre cabine dans la nouvelle configuration" if target["cabin"] != cabin
               else "Siège devenu issue de secours (éligibilité non vérifiée)" if target["exit_row"]
               and not was_exit(p) else "Siège bloqué ou déjà réattribué")
        result[p["pax_id"]] = {"new_seat": best, "action": "MOVED", "reason": why}

    return [{"pax_id": p["pax_id"], "name": f"{p['last_name']}/{p['first_name']}",
             "cabin": p.get("cabin", "Y"), "status": p["acceptance_status"], "old_seat": p["seat"],
             **result[p["pax_id"]]} for p in seated]


def _summary(changes: list[dict]) -> dict:
    return {a.lower(): sum(1 for c in changes if c["action"] == a) for a in ("KEPT", "MOVED", "UNASSIGNED")}


log = logging.getLogger("dcs.equipment")


async def change_equipment(db, flight_id: str, aircraft_type: str, apply: bool, host=sabre_equipment_change) -> dict:
    """host : appel à l'hôte central (Sabre), remplaçable pour les tests."""
    if aircraft_type not in known_types():
        raise EquipmentChangeError(422, f"Type d'appareil inconnu : {aircraft_type} "
                                        f"(disponibles : {', '.join(known_types())})")
    flight = await db.flights.find_one({"_id": flight_id})
    if not flight:
        raise EquipmentChangeError(404, "Vol introuvable")
    if flight.get("status") == "DEPARTED":
        raise EquipmentChangeError(409, "Vol parti : changement d'appareil impossible")
    if flight.get("aircraft_type") == aircraft_type:
        raise EquipmentChangeError(422, f"Le vol est déjà sur {aircraft_type}")

    new_map = build_seat_map(aircraft_type)
    changes = plan_reassignment(flight["passengers"], flight.get("seat_map", {}), new_map)
    report = {
        "flight_id": flight_id, "from_type": flight.get("aircraft_type"), "to_type": aircraft_type,
        "applied": False, "summary": _summary(changes), "changes": changes,
    }
    if not apply:
        return report

    by_pax = {c["pax_id"]: c for c in changes}
    for c in changes:
        if c["new_seat"]:
            new_map[c["new_seat"]].update(status="OCCUPIED", pax_id=c["pax_id"])
    passengers = []
    for p in flight["passengers"]:
        if p["pax_id"] in by_pax:
            p = {**p, "seat": by_pax[p["pax_id"]]["new_seat"]}
        passengers.append(p)

    # 1. L'hôte d'abord : s'il refuse, rien n'est modifié localement
    reseats = [{"pax_id": c["pax_id"], "old_seat": c["old_seat"], "new_seat": c["new_seat"]}
               for c in changes if c["action"] != "KEPT"]
    resp = await host(flight_id, flight.get("aircraft_type"), aircraft_type, reseats)
    if not resp.success:
        raise EquipmentChangeError(502, f"Changement refusé par l'hôte (Sabre) : {resp.error_message}. Rien n'a été modifié.")

    # 2. Application locale, à condition que rien n'ait bougé depuis la lecture
    report.update(applied=True, host_confirmed=True,
                  applied_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    version = flight.get("seat_map_version")
    r = await db.flights.update_one(
        {"_id": flight_id, "seat_map_version": version if version is not None else {"$exists": False}},
        {"$set": {"aircraft_type": aircraft_type, "seat_map": new_map, "passengers": passengers,
                  "last_equipment_change": report},
         "$inc": VERSION_INC},
    )
    if r.matched_count == 0:
        # 3. Compensation : remettre l'hôte sur l'ancien appareil et les anciens sièges
        undo = await host(flight_id, aircraft_type, flight.get("aircraft_type"),
                          [{"pax_id": x["pax_id"], "old_seat": x["new_seat"], "new_seat": x["old_seat"]} for x in reseats])
        if not undo.success:
            from app.services.host_link import enqueue
            await enqueue(db, "EQUIPMENT",
                          {"flight_id": flight_id, "from_type": aircraft_type, "to_type": flight.get("aircraft_type"),
                           "reseats": [{"pax_id": x["pax_id"], "old_seat": x["new_seat"], "new_seat": x["old_seat"]}
                                       for x in reseats]},
                          f"retour de {aircraft_type} à {flight.get('aircraft_type')} refusé : {undo.error_message}")
            raise EquipmentChangeError(503, f"Le vol a été modifié pendant le changement et le retour arrière côté Sabre "
                                            f"a échoué ({undo.error_message}) : il est programmé en reprise automatique "
                                            f"(suivi : onglet Vol, « Échanges avec l'hôte »). Relancez ensuite le changement.")
        raise EquipmentChangeError(409, "Le plan a été modifié pendant le calcul (acceptation en cours ?) : "
                                        "rien n'a été changé, relancez le changement d'appareil")
    return report
