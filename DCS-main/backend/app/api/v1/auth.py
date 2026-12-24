"""Connexion des agents (identifiant + PIN), verrouillage après échecs répétés, journal."""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import ROLES, get_agent, require
from app.core.security import make_token, verify_pin
from app.db import db
from app.services.audit import audit

router = APIRouter()
MAX_FAILURES = 5
LOCK_MINUTES = 5


class LoginRequest(BaseModel):
    agent_id: str = Field(min_length=1, max_length=32)
    pin: str = Field(min_length=4, max_length=12)


@router.post("/auth/login")
async def login(body: LoginRequest):
    agent_id = body.agent_id.strip().upper()
    agent = await db.agents.find_one({"_id": agent_id})
    now = datetime.now(timezone.utc)
    if agent and agent.get("locked_until") and agent["locked_until"] > now.isoformat():
        raise HTTPException(423, f"Compte verrouillé après {MAX_FAILURES} échecs : réessayez dans quelques minutes")
    if not agent or not agent.get("active", True) or not verify_pin(body.pin, agent.get("pin_hash", "")):
        if agent:
            fails = agent.get("failed_attempts", 0) + 1
            upd = {"failed_attempts": fails}
            if fails >= MAX_FAILURES:
                upd = {"failed_attempts": 0, "locked_until": (now + timedelta(minutes=LOCK_MINUTES)).isoformat()}
            await db.agents.update_one({"_id": agent_id}, {"$set": upd})
        await audit(db, {"id": agent_id}, "LOGIN_FAILED")
        raise HTTPException(401, "Identifiant ou PIN incorrect")  # même message : ne révèle pas si l'agent existe
    await db.agents.update_one({"_id": agent_id}, {"$set": {"failed_attempts": 0, "locked_until": None,
                                                             "last_login": now.isoformat()}})
    info = {"id": agent["_id"], "name": agent["name"], "role": agent["role"]}
    await audit(db, info, "LOGIN")
    return {"token": make_token(agent), "agent": {**info, "role_label": ROLES.get(agent["role"], agent["role"])}}


@router.get("/auth/me")
async def me(agent: dict = Depends(get_agent)):
    return {**agent, "role_label": ROLES.get(agent["role"], agent["role"])}


@router.get("/flights/{flight_id}/audit", dependencies=[Depends(require("SUPERVISOR"))])
async def flight_audit(flight_id: str, limit: int = 100):
    cur = db.audit.find({"flight_id": flight_id}, {"_id": 0}).sort([("_id", -1)]).limit(min(max(limit, 1), 500))
    return [a async for a in cur]
