"""Backend d'essai : impressions écrites dans ./prints, lectures saisies au clavier.

Au clavier : une ligne JSON de passeport ({"last_name": …}) ou une chaîne BCBP (M1…).
"""
import asyncio
import json
import sys
import threading
from datetime import datetime
from pathlib import Path

from bridge import DeviceBackend


class Backend(DeviceBackend):
    def __init__(self, out_dir: str = "prints"):
        self.out = Path(out_dir)

    async def start(self, emit) -> None:
        loop = asyncio.get_running_loop()

        def read():
            for line in sys.stdin:
                line = line.strip()
                if line.startswith("{"):
                    loop.call_soon_threadsafe(asyncio.ensure_future, emit("MRZ", json.loads(line)))
                elif line.startswith("M1"):
                    loop.call_soon_threadsafe(asyncio.ensure_future, emit("BCBP", line))
        threading.Thread(target=read, daemon=True).start()

    async def print(self, kind: str, payload: str):
        self.out.mkdir(parents=True, exist_ok=True)
        (self.out / f"{kind}_{datetime.now():%Y%m%d_%H%M%S_%f}.txt").write_text(payload, encoding="utf-8")
        return True, None
