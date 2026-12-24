"""Lien avec l'hôte central (Sabre) : journal des échanges et file de reprise des envois échoués.

- Chaque appel à l'hôte est journalisé (collection host_exchanges), sans données personnelles
  (pas de numéro de passeport : seulement s'il y en avait un).
- Une compensation qui échoue (annulation après perte de verrou, retour à l'ancien appareil…)
  n'est plus laissée en « régularisation manuelle » : elle entre dans une file (host_outbox)
  rejouée automatiquement, avec des délais croissants, puis signalée au superviseur si elle échoue toujours.
"""
import functools
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone

log = logging.getLogger("dcs.host")
BACKOFF_MIN = [1, 2, 5, 10, 30, 60, 120, 240, 480, 960]   # délai avant chaque nouvel essai
MAX_ATTEMPTS = len(BACKOFF_MIN)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _safe(value):
    """Paramètres journalisés : le dossier passager est résumé, jamais recopié."""
    if isinstance(value, dict) and "pax_id" in value and "last_name" in value:
        return {"pax_id": value["pax_id"], "has_document": bool(value.get("passport_number"))}
    if isinstance(value, list):
        return [_safe(v) for v in value]
    return value


def journaled(op: str):
    """Décorateur des appels à l'hôte : enregistre l'opération, la durée et le résultat."""
    def deco(fn):
        names = fn.__code__.co_varnames[: fn.__code__.co_argcount]

        @functools.wraps(fn)
        async def wrapper(*args, **kwargs):
            t0 = time.perf_counter()
            resp = await fn(*args, **kwargs)
            params = {**dict(zip(names, args)), **kwargs}
            try:
                from app.db import db
                await db.host_exchanges.insert_one({
                    "at": _now().isoformat(timespec="seconds"), "op": op,
                    "flight_id": params.get("flight_id"), "pax_id": params.get("pax_id"),
                    "request": {k: _safe(v) for k, v in params.items() if k not in ("flight_id",)},
                    "ok": resp.success, "error": resp.error_message, "seq_number": resp.seq_number,
                    "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
                })
            except Exception as e:  # le journal ne doit jamais bloquer une opération
                log.warning("journal hôte indisponible : %s", e)
            return resp
        return wrapper
    return deco


async def enqueue(db, op: str, args: dict, reason: str, flight_id: str | None = None) -> str:
    """Programme une opération hôte à rejouer (premier essai dans 1 min)."""
    oid = uuid.uuid4().hex
    await db.host_outbox.insert_one({
        "_id": oid, "op": op, "args": args, "flight_id": flight_id or args.get("flight_id"), "reason": reason,
        "status": "PENDING", "attempts": 0, "created_at": _now().isoformat(timespec="seconds"),
        "next_at": (_now() + timedelta(minutes=BACKOFF_MIN[0])).isoformat(timespec="seconds"), "last_error": None,
    })
    log.error("Opération hôte %s mise en file de reprise (%s) : %s", op, oid, reason)
    return oid


async def _execute(op: str, args: dict):
    from app.core import sabre_client
    if op == "CANCEL":
        return await sabre_client.sabre_cancel_call(args["flight_id"], args["pax_id"], args.get("seq_number"))
    if op == "EQUIPMENT":
        return await sabre_client.sabre_equipment_change(args["flight_id"], args["from_type"], args["to_type"], args["reseats"])
    raise ValueError(f"opération inconnue : {op}")


async def process_due(db, now: datetime | None = None) -> int:
    """Rejoue les opérations dues. Renvoie le nombre traité."""
    now = now or _now()
    done = 0
    async for item in db.host_outbox.find({"status": "PENDING", "next_at": {"$lte": now.isoformat(timespec="seconds")}}):
        # réservation de l'élément (un seul serveur le rejoue, même à plusieurs instances)
        claimed = await db.host_outbox.update_one({"_id": item["_id"], "status": "PENDING", "attempts": item["attempts"]},
                                                  {"$set": {"status": "RUNNING"}})
        if claimed.modified_count == 0:
            continue
        try:
            resp = await _execute(item["op"], item["args"])
            ok, err = resp.success, resp.error_message
        except Exception as e:
            ok, err = False, str(e)
        attempts = item["attempts"] + 1
        if ok:
            upd = {"status": "DONE", "attempts": attempts, "done_at": now.isoformat(timespec="seconds"), "last_error": None}
        elif attempts >= MAX_ATTEMPTS:
            upd = {"status": "FAILED", "attempts": attempts, "last_error": err}
            log.error("Opération hôte %s abandonnée après %d essais : %s", item["_id"], attempts, err)
        else:
            upd = {"status": "PENDING", "attempts": attempts, "last_error": err,
                   "next_at": (now + timedelta(minutes=BACKOFF_MIN[attempts])).isoformat(timespec="seconds")}
        await db.host_outbox.update_one({"_id": item["_id"]}, {"$set": upd})
        done += 1
    return done
