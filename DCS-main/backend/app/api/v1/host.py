"""Suivi du lien avec l'hôte central (superviseur) : journal des échanges, file de reprise."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import require
from app.db import db
from app.services.audit import audit

router = APIRouter(prefix="/host", dependencies=[Depends(require("SUPERVISOR"))])


@router.get("/exchanges")
async def exchanges(flight_id: str | None = None, limit: int = 50):
    flt = {"flight_id": flight_id} if flight_id else {}
    cur = db.host_exchanges.find(flt, {"_id": 0}).sort([("_id", -1)]).limit(min(max(limit, 1), 500))
    return [x async for x in cur]


@router.get("/outbox")
async def outbox(status: str | None = None, flight_id: str | None = None):
    flt = {**({"status": status.upper()} if status else {"status": {"$ne": "DONE"}}),
           **({"flight_id": flight_id} if flight_id else {})}
    return [x async for x in db.host_outbox.find(flt).sort([("created_at", -1)]).limit(200)]


@router.post("/outbox/{item_id}/retry")
async def retry(item_id: str, agent: dict = Depends(require("SUPERVISOR"))):
    """Relance immédiate (au prochain passage, dans les 30 s), y compris après abandon."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    r = await db.host_outbox.update_one({"_id": item_id, "status": {"$in": ["PENDING", "FAILED"]}},
                                        {"$set": {"status": "PENDING", "next_at": now, "attempts": 0}})
    if r.matched_count == 0:
        raise HTTPException(404, "Opération introuvable ou déjà traitée")
    item = await db.host_outbox.find_one({"_id": item_id})
    await audit(db, agent, "HOST_RETRY", item.get("flight_id"), op=item["op"])
    return {"status": "PENDING", "next_at": now}
