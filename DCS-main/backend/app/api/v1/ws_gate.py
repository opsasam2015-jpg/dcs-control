import asyncio
import logging
from collections import defaultdict
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from app.core.security import read_token
from app.db import db

router = APIRouter()
log = logging.getLogger("dcs.ws")
_clients: dict[str, set[WebSocket]] = defaultdict(set)
_INTERNAL_SEAT_FIELDS = {"lock_expires"}  # détail serveur (datetime) : non diffusé aux postes


def public_seat_map(seat_map: dict | None) -> dict:
    """Plan de cabine diffusable : champs internes retirés, valeurs sérialisables en JSON."""
    return jsonable_encoder({s: {k: v for k, v in seat.items() if k not in _INTERNAL_SEAT_FIELDS}
                             for s, seat in (seat_map or {}).items()})


def snapshot(seat_map: dict | None) -> dict:
    return {"type": "snapshot", "seat_map": public_seat_map(seat_map)}


async def broadcast(flight_id: str, message: dict):
    message = jsonable_encoder(message)  # une erreur de format ne doit jamais déconnecter un poste
    dead = []
    for ws in list(_clients[flight_id]):
        try:
            await ws.send_json(message)
        except Exception as e:  # connexion fermée ou rompue
            log.info("poste WebSocket retiré (%s)", e)
            dead.append(ws)
    for ws in dead:
        _clients[flight_id].discard(ws)


@router.websocket("/ws/flights/{flight_id}")
async def ws_flight(ws: WebSocket, flight_id: str, token: str | None = None):
    claims = read_token(token) if token else None  # ?token=<jeton de l'agent>
    agent = await db.agents.find_one({"_id": claims["sub"]}) if claims else None
    if not agent or not agent.get("active", True) or agent.get("token_version", 0) != claims.get("tv", 0):
        await ws.close(code=1008, reason="Connexion requise")
        return
    await ws.accept()
    _clients[flight_id].add(ws)
    f = await db.flights.find_one({"_id": flight_id}, {"seat_map": 1})
    await ws.send_json(snapshot((f or {}).get("seat_map")))
    try:
        while True:
            await ws.receive_text()  # keep-alive
    except WebSocketDisconnect:
        _clients[flight_id].discard(ws)


async def watch_seat_changes():
    """Change Stream MongoDB -> diffusion WebSocket (nécessite un replica set)."""
    pipeline = [{"$match": {"operationType": {"$in": ["update", "replace"]}}}]
    while True:
        try:
            async with db.flights.watch(pipeline, full_document="updateLookup") as stream:
                async for ev in stream:
                    doc = ev.get("fullDocument") or {}
                    await broadcast(doc.get("_id", ""), snapshot(doc.get("seat_map")))
        except Exception as e:
            print("change stream error, retry in 3s:", e)
            await asyncio.sleep(3)
