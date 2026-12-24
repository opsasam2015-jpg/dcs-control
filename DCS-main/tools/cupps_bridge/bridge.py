"""Pont CUPPS générique : protocole de l'interface (PROTOCOLE.md) + un backend matériel interchangeable.

    python bridge.py --backend console          # essai : saisie au clavier, impressions dans ./prints
    python bridge.py --backend cupps_platform   # production : plateforme CUPPS de l'aéroport (à compléter)
"""
import argparse
import asyncio
import importlib
import json
import logging
from abc import ABC, abstractmethod
from typing import Awaitable, Callable

from websockets.asyncio.server import ServerConnection, serve

log = logging.getLogger("cupps.bridge")
Emit = Callable[[str, object], Awaitable[None]]   # emit("MRZ", {...}) ou emit("BCBP", "M1…")


class DeviceBackend(ABC):
    """Ce qu'un backend matériel doit fournir au pont."""

    @abstractmethod
    async def start(self, emit: Emit) -> None:
        """Ouvre les périphériques ; appelle emit("MRZ", données) / emit("BCBP", chaîne) à chaque lecture."""

    @abstractmethod
    async def print(self, kind: str, payload: str) -> tuple[bool, str | None]:
        """Imprime une carte (ATB) ou une étiquette (BTP). Renvoie (True, None) ou (False, "PAPER OUT")."""

    async def stop(self) -> None:
        """Libère les périphériques."""


class Bridge:
    def __init__(self, backend: DeviceBackend):
        self.backend = backend
        self.clients: set[ServerConnection] = set()

    async def emit(self, mtype: str, data) -> None:
        msg = json.dumps({"type": mtype, "data": data})
        for ws in list(self.clients):
            try:
                await ws.send(msg)
            except Exception:
                self.clients.discard(ws)

    async def handler(self, ws: ServerConnection) -> None:
        if ws.request.path != "/cupps":
            await ws.close(code=1008, reason="chemin attendu : /cupps")
            return
        self.clients.add(ws)
        try:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if msg.get("type") in ("PRINT_ATB", "PRINT_BTP") and isinstance(msg.get("payload"), str):
                    kind = msg["type"][-3:]
                    try:
                        ok, err = await asyncio.wait_for(self.backend.print(kind, msg["payload"]), timeout=4.5)
                    except asyncio.TimeoutError:
                        ok, err = False, "PRINTER TIMEOUT"
                    except Exception as e:  # un backend qui plante ne doit pas laisser l'agent sans réponse
                        ok, err = False, f"DEVICE ERROR: {e}"
                    await ws.send(json.dumps({"type": "PRINT_ACK", "data": {"kind": kind, "ok": ok, **({"error": err} if not ok else {})}}))
        finally:
            self.clients.discard(ws)

    async def run(self, host: str, port: int) -> None:
        await self.backend.start(self.emit)
        try:
            async with serve(self.handler, host, port):
                log.info("Pont CUPPS sur ws://%s:%d/cupps (backend %s)", host, port, type(self.backend).__name__)
                await asyncio.Future()
        finally:
            await self.backend.stop()


def load_backend(name: str) -> DeviceBackend:
    mod = importlib.import_module(f"backends.{name}")
    return mod.Backend()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    ap = argparse.ArgumentParser(description="Pont CUPPS")
    ap.add_argument("--backend", default="console")
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=9001)
    a = ap.parse_args()
    try:
        asyncio.run(Bridge(load_backend(a.backend)).run(a.host, a.port))
    except KeyboardInterrupt:
        pass
