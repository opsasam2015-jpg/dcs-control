"""Administration des agents et des secrets (à lancer sur le serveur).

    python -m app.admin list
    python -m app.admin add DUPONTA "Anne Dupont" CHECKIN      # PIN demandé deux fois (non affiché)
    python -m app.admin set-pin DUPONTA                         # nouveau PIN ; ses sessions sont révoquées
    python -m app.admin disable DUPONTA | enable DUPONTA
    python -m app.admin remove-demo                             # supprime COMPTOIR1, PORTE1, SUPER1
    python -m app.admin gen-secret                              # valeur pour AUTH_SECRET

Avec Docker : docker compose exec backend python -m app.admin …
"""
import argparse
import asyncio
import getpass
import re
import secrets
import sys

from app.api.deps import ROLES
from app.core.security import hash_pin

DEMO_IDS = ("COMPTOIR1", "PORTE1", "SUPER1")
TRIVIAL = {"0000", "1111", "1234", "2222", "4321", "9999", "000000", "111111", "123456", "654321", "123123"}


class AdminError(Exception):
    pass


def check_pin(pin: str, production: bool) -> None:
    minimum = 6 if production else 4
    if not re.fullmatch(r"\d+", pin or ""):
        raise AdminError("Le PIN ne doit contenir que des chiffres")
    if not minimum <= len(pin) <= 12:
        raise AdminError(f"Le PIN doit faire entre {minimum} et 12 chiffres")
    if pin in TRIVIAL or len(set(pin)) == 1:
        raise AdminError("PIN trop facile à deviner")


async def add_agent(db, agent_id: str, name: str, role: str, pin: str, production: bool = False) -> dict:
    agent_id = agent_id.strip().upper()
    if not re.fullmatch(r"[A-Z0-9_]{3,32}", agent_id):
        raise AdminError("Identifiant : 3 à 32 caractères (lettres, chiffres, _)")
    if role not in ROLES:
        raise AdminError(f"Rôle inconnu : {role} (choix : {', '.join(ROLES)})")
    check_pin(pin, production)
    if await db.agents.find_one({"_id": agent_id}):
        raise AdminError(f"L'agent {agent_id} existe déjà (utilisez set-pin, enable ou disable)")
    doc = {"_id": agent_id, "name": name, "role": role, "pin_hash": hash_pin(pin), "active": True,
           "failed_attempts": 0, "token_version": 0}
    await db.agents.insert_one(doc)
    return doc


async def set_pin(db, agent_id: str, pin: str, production: bool = False) -> None:
    check_pin(pin, production)
    r = await db.agents.update_one({"_id": agent_id.upper()},
                                   {"$set": {"pin_hash": hash_pin(pin), "failed_attempts": 0, "locked_until": None},
                                    "$inc": {"token_version": 1}})
    if r.matched_count == 0:
        raise AdminError(f"Agent {agent_id} introuvable")


async def set_active(db, agent_id: str, active: bool) -> None:
    agent_id = agent_id.upper()
    if not active:
        await _keep_a_supervisor(db, exclude={agent_id})
    r = await db.agents.update_one({"_id": agent_id}, {"$set": {"active": active}, "$inc": {"token_version": 1}})
    if r.matched_count == 0:
        raise AdminError(f"Agent {agent_id} introuvable")


async def remove_demo(db) -> list[str]:
    await _keep_a_supervisor(db, exclude=set(DEMO_IDS))
    removed = [a["_id"] async for a in db.agents.find({"_id": {"$in": list(DEMO_IDS)}}, {"_id": 1})]
    await db.agents.delete_many({"_id": {"$in": list(DEMO_IDS)}})
    return removed


async def _keep_a_supervisor(db, exclude: set[str]) -> None:
    """Refuse une opération qui laisserait le système sans superviseur actif."""
    n = await db.agents.count_documents({"role": "SUPERVISOR", "active": {"$ne": False}, "_id": {"$nin": list(exclude)}})
    if n == 0:
        raise AdminError("Opération refusée : il ne resterait aucun superviseur actif. "
                         "Créez d'abord votre propre superviseur (add … SUPERVISOR).")


async def list_agents(db) -> list[dict]:
    return [a async for a in db.agents.find({}, {"pin_hash": 0}).sort("_id")]


def _ask_pin() -> str:
    if not sys.stdin.isatty():  # PIN fourni par un tube (scripts)
        return sys.stdin.readline().strip()
    a, b = getpass.getpass("PIN : "), getpass.getpass("PIN (confirmation) : ")
    if a != b:
        raise AdminError("Les deux saisies ne correspondent pas")
    return a


async def _main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.admin", description="Administration des agents DCS")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="lister les agents")
    a = sub.add_parser("add", help="créer un agent")
    a.add_argument("agent_id"); a.add_argument("name"); a.add_argument("role", choices=list(ROLES))
    for c in ("set-pin", "disable", "enable"):
        sub.add_parser(c).add_argument("agent_id")
    sub.add_parser("remove-demo", help="supprimer les agents de démonstration")
    sub.add_parser("gen-secret", help="générer une valeur pour AUTH_SECRET")
    args = ap.parse_args(argv)

    if args.cmd == "gen-secret":
        print(secrets.token_urlsafe(48))
        return 0

    from app.config import settings
    from app.db import db
    prod = settings.app_env.lower() == "production"
    try:
        if args.cmd == "list":
            for ag in await list_agents(db):
                state = "actif" if ag.get("active", True) else "DÉSACTIVÉ"
                demo = " (démo)" if ag["_id"] in DEMO_IDS else ""
                print(f"{ag['_id']:<12} {ROLES.get(ag['role'], ag['role']):<14} {state:<10} {ag.get('name', '')}{demo}")
        elif args.cmd == "add":
            await add_agent(db, args.agent_id, args.name, args.role, _ask_pin(), prod)
            print(f"Agent {args.agent_id.upper()} créé.")
        elif args.cmd == "set-pin":
            await set_pin(db, args.agent_id, _ask_pin(), prod)
            print(f"PIN de {args.agent_id.upper()} changé ; ses sessions ouvertes sont révoquées.")
        elif args.cmd in ("disable", "enable"):
            await set_active(db, args.agent_id, args.cmd == "enable")
            print(f"Agent {args.agent_id.upper()} {'réactivé' if args.cmd == 'enable' else 'désactivé (sessions révoquées)'}.")
        elif args.cmd == "remove-demo":
            removed = await remove_demo(db)
            print("Supprimés :", ", ".join(removed) if removed else "aucun (déjà fait)")
    except AdminError as e:
        print("Erreur :", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_main(sys.argv[1:])))
