"""Authentification des agents et contrôle des rôles."""
from fastapi import Depends, Header, HTTPException

from app.core.security import read_token
from app.db import db

ROLES = {"CHECKIN": "Agent guichet", "GATE": "Agent porte", "SUPERVISOR": "Superviseur"}


async def get_agent(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Connexion requise", headers={"WWW-Authenticate": "Bearer"})
    claims = read_token(authorization[7:].strip())
    if not claims:
        raise HTTPException(401, "Session expirée ou invalide : reconnectez-vous", headers={"WWW-Authenticate": "Bearer"})
    # le compte doit toujours exister, être actif, et le jeton être de la version courante
    agent = await db.agents.find_one({"_id": claims["sub"]}, {"active": 1, "token_version": 1, "role": 1, "name": 1})
    if not agent or not agent.get("active", True) or agent.get("token_version", 0) != claims.get("tv", 0):
        raise HTTPException(401, "Session révoquée (compte désactivé ou PIN changé) : reconnectez-vous",
                            headers={"WWW-Authenticate": "Bearer"})
    return {"id": claims["sub"], "name": agent["name"], "role": agent["role"]}


def require(*roles: str):
    async def dep(agent: dict = Depends(get_agent)) -> dict:
        if agent["role"] not in roles:
            allowed = ", ".join(ROLES.get(r, r) for r in roles)
            raise HTTPException(403, f"Action réservée : {allowed} (vous êtes {ROLES.get(agent['role'], agent['role'])})")
        return agent
    return dep
