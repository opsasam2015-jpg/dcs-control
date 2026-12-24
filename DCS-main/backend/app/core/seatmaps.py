"""Plans cabine (LOPA) par type d'appareil, lus dans la configuration compagnie (config/airline.json)."""
from app.core import airline_config


def known_types() -> list[str]:
    return list(airline_config.get().aircraft)


def aircraft_types() -> list[dict]:
    out = []
    for code, ac in airline_config.get().aircraft.items():
        seats: dict[str, int] = {}
        for sec in ac.sections:
            n = len(sec.row_numbers()) * len(sec.letters) - len(sec.blocked)
            seats[sec.cabin] = seats.get(sec.cabin, 0) + n
        out.append({"code": code, "label": ac.label, "seats": seats})
    return out


def seat_kind(letter: str, letters: str, aisle_after: str) -> str:
    """window / aisle / middle, d'après la position dans le rang et l'allée."""
    i = letters.index(letter)
    if i in (0, len(letters) - 1):
        return "window"
    a = letters.index(aisle_after)
    if i in (a, a + 1):
        return "aisle"
    return "middle"


def build_seat_map(aircraft_type: str) -> dict[str, dict]:
    """Plan vierge : chaque siège AVAILABLE (ou BLOCKED), avec sa cabine et ses attributs."""
    ac = airline_config.get().aircraft.get(aircraft_type)
    if ac is None:
        raise KeyError(aircraft_type)
    seats: dict[str, dict] = {}
    for sec in ac.sections:
        for row in sec.row_numbers():
            for letter in sec.letters:
                sid = f"{row}{letter}"
                seats[sid] = {
                    "zone": "0B", "cabin": sec.cabin,
                    "status": "BLOCKED" if sid in sec.blocked else "AVAILABLE",
                    "pax_id": None,
                    "exit_row": row in sec.exit_rows,
                    "kind": seat_kind(letter, sec.letters, sec.aisle_after),
                    "aisle_after": sec.aisle_after,
                }
    return seats
