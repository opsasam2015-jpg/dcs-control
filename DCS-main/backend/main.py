import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi import Depends
from app.api.deps import get_agent
from app.api.v1 import auth, bags, boarding, checkin, flight_ops, flights, groups, host, ws_gate
from app.config import settings
from app.services.seat_lock import purge_expired_locks
from app.db import db


async def _lock_janitor():
    while True:
        await asyncio.sleep(15)
        try:
            await purge_expired_locks(db)
        except Exception as e:
            print("janitor error:", e)


async def _host_retry_worker():
    """Rejoue les opérations hôte en attente (file de reprise), toutes les 30 s."""
    from app.services.host_link import process_due
    while True:
        await asyncio.sleep(30)
        try:
            await process_due(db)
        except Exception as e:
            print("host retry error:", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    tasks = [asyncio.create_task(ws_gate.watch_seat_changes()), asyncio.create_task(_lock_janitor()),
             asyncio.create_task(_host_retry_worker())]
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title="DCS Acceptance Module", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://localhost:3000"],
                   allow_methods=["*"], allow_headers=["*"])
# Toutes les routes métier exigent un agent connecté ; les rôles sont contrôlés route par route.
_agent_only = [Depends(get_agent)]
app.include_router(auth.router, prefix="/api/v1")
for r in (flights.router, checkin.router, bags.router, boarding.router, flight_ops.router, groups.router, host.router):
    app.include_router(r, prefix="/api/v1", dependencies=_agent_only)
app.include_router(ws_gate.router)

from app.core.startup_checks import problems  # noqa: E402

_errors, _warnings = problems(settings)
for w in _warnings:
    print("ATTENTION :", w)
if _errors:
    raise SystemExit("Démarrage refusé :\n- " + "\n- ".join(_errors))


@app.get("/health")
async def health():
    return {"ok": True}
