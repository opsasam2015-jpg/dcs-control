"""Données de démo : python -m app.seed"""
import asyncio
from app.core.seatmaps import build_seat_map


def build():
    seats = build_seat_map("B738")
    return {
        "_id": "AA123_20261211_JFK", "flight_number": "AA123", "departure_date": "2026-12-11",
        "origin": "DFW", "destination": "JFK", "aircraft_type": "B738", "status": "OPEN",
        "seat_map": seats, "seat_map_version": 0,
        "passengers": [
            {"pax_id": "PAX_9812", "pnr": "XYZ789", "last_name": "DUPONT", "first_name": "JEAN",
             "eticket": "0012345678901", "cabin": "Y", "seat": None, "acceptance_status": "BOOKED",
             "seq_number": None, "apis_verified": False,
             "bags": [{"tag_number": "0001458921", "weight_kg": 18.5, "status": "TAGGED"}]},
            {"pax_id": "PAX_9813", "pnr": "ABC123", "last_name": "MARTIN", "first_name": "LEA",
             "eticket": "0012345678902", "cabin": "Y", "seat": None, "acceptance_status": "BOOKED",
             "seq_number": None, "apis_verified": False, "bags": [],
             "onward": {"flight": "AA456", "date": "2026-12-11", "destination": "BOS"}},
            {"pax_id": "PAX_9814", "pnr": "DEF456", "last_name": "BERNARD", "first_name": "CLAIRE",
             "eticket": "0012345678903", "cabin": "J", "seat": None, "acceptance_status": "BOOKED",
             "seq_number": None, "apis_verified": False, "bags": [], "ssr": ["WCHR"]},
            # Famille sur un même dossier (PNR FAM001)
            *[{"pax_id": pid, "pnr": "FAM001", "last_name": "PETIT", "first_name": first,
               "eticket": et, "cabin": "Y", "seat": None, "acceptance_status": "BOOKED",
               "seq_number": None, "apis_verified": False, "bags": [], "ssr": ssr}
              for pid, first, et, ssr in [("PAX_9820", "MARC", "0012345678910", []),
                                          ("PAX_9821", "ANNE", "0012345678911", []),
                                          ("PAX_9822", "LUCAS", "0012345678912", ["CHLD"])]],
        ],
    }


# Agents de DÉMONSTRATION : PIN connus, à remplacer avant tout usage réel
DEMO_AGENTS = [
    ("COMPTOIR1", "Agent guichet 1", "CHECKIN", "1111"),
    ("PORTE1", "Agent porte 1", "GATE", "2222"),
    ("SUPER1", "Superviseur", "SUPERVISOR", "9999"),
]


def build_agents():
    from app.core.security import hash_pin
    return [{"_id": a, "name": n, "role": r, "pin_hash": hash_pin(pin), "active": True, "failed_attempts": 0, "token_version": 0}
            for a, n, r, pin in DEMO_AGENTS]


async def main():
    from app.db import db
    f = build()
    await db.flights.replace_one({"_id": f["_id"]}, f, upsert=True)
    from app.config import settings
    if settings.app_env.lower() == "production":
        print("Seed OK:", f["_id"], "· APP_ENV=production : aucun agent de démo créé "
              "(créez les vôtres : python -m app.admin add …)")
        return
    for a in build_agents():
        await db.agents.replace_one({"_id": a["_id"]}, a, upsert=True)
    print("Seed OK:", f["_id"], "· agents :", ", ".join(f"{a}/{pin}" for a, _, _, pin in DEMO_AGENTS))


if __name__ == "__main__":
    asyncio.run(main())
