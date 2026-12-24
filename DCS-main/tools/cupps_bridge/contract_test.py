"""Vérifie qu'un démon CUPPS respecte le protocole de l'interface (PROTOCOLE.md).

    python contract_test.py ws://localhost:9001/cupps                         # impressions et robustesse
    python contract_test.py ws://localhost:9001/cupps --sim http://localhost:9001   # + lectures (simulateur)

Code de sortie 0 si tout est conforme, 1 sinon.
"""
import argparse
import asyncio
import json
import re
import sys
import urllib.request

from websockets.asyncio.client import connect

ATB = "^XA\n^FO40,40^A0N,40,40^FDCONTRAT/TEST^FS\n^FO40,220^A0N,40,40^FDSEAT 12A   SEQ 0001^FS\n" \
      "^FO40,300^BXN,6,200^FDM1CONTRAT/TEST         EABC123 DFWJFKAA 00123345Y012A00001 100^FS\n^XZ"
BTP = "^XA\n^FO40,30^A0N,120,120^FDJFK^FS\n^FO40,340^B2N,120,Y,N,N^FD0001000001^FS\n^XZ"
MRZ_FIELDS = {"last_name": r".+", "first_name": r".*", "passport_number": r".+",
              "nationality": r"[A-Z]{3}", "expiry": r"\d{4}-\d{2}-\d{2}"}

results: list[tuple[bool, str]] = []


def check(ok: bool, what: str) -> bool:
    results.append((ok, what))
    print(("  OK   " if ok else "  ÉCHEC ") + what)
    return ok


async def wait_for(ws, mtype: str, timeout: float = 5.0):
    """Prochain message du type demandé (les autres sont ignorés)."""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while (left := end - loop.time()) > 0:
        try:
            m = json.loads(await asyncio.wait_for(ws.recv(), left))
        except (asyncio.TimeoutError, json.JSONDecodeError):
            break
        if m.get("type") == mtype:
            return m
    return None


def get(url: str):
    with urllib.request.urlopen(url, timeout=5) as r:
        return json.loads(r.read())


async def main(url: str, sim: str | None) -> int:
    print(f"Démon : {url}")
    async with connect(url, open_timeout=5) as ws:
        check(True, "connexion WebSocket")
        await ws.send("ceci n'est pas du JSON")
        await ws.send(json.dumps({"type": "INCONNU"}))
        printed_file = None
        for kind, payload in (("ATB", ATB), ("BTP", BTP)):
            await ws.send(json.dumps({"type": f"PRINT_{kind}", "payload": payload}))
            ack = await wait_for(ws, "PRINT_ACK")
            if check(ack is not None, f"PRINT_{kind} : PRINT_ACK reçu en moins de 5 s (messages invalides ignorés avant)"):
                d = ack.get("data") or {}
                check(isinstance(d.get("ok"), bool), f"PRINT_{kind} : ACK.data.ok est un booléen")
                check(d.get("kind") in (None, kind), f"PRINT_{kind} : ACK.data.kind = {kind}")
                if d.get("ok") is False:
                    check(bool(d.get("error")), f"PRINT_{kind} : refus accompagné d'un message (error)")
                if kind == "ATB":
                    printed_file = (d.get("file") or "").split("/")[-1] or None

        if sim:
            print(f"Lectures simulées via {sim}")
            get(f"{sim}/api/printer-fault?mode=off")
            get(f"{sim}/api/scan/1")
            m = await wait_for(ws, "MRZ")
            if check(m is not None, "MRZ reçu après une lecture de passeport"):
                d = m.get("data") or {}
                for k, pat in MRZ_FIELDS.items():
                    check(isinstance(d.get(k), str) and re.fullmatch(pat, d[k]) is not None, f"MRZ.{k} au bon format")
            if printed_file:
                get(f"{sim}/api/gate-scan?file={printed_file}")
                m = await wait_for(ws, "BCBP")
                check(m is not None and isinstance(m.get("data"), str) and m["data"].startswith("M1")
                      and len(m["data"]) >= 58, "BCBP reçu à la porte (format M, ≥ 58 caractères)")
            get(f"{sim}/api/printer-fault?mode=PAPER_OUT")
            await ws.send(json.dumps({"type": "PRINT_ATB", "payload": ATB}))
            ack = await wait_for(ws, "PRINT_ACK")
            check(ack is not None and ack["data"].get("ok") is False and bool(ack["data"].get("error")),
                  "imprimante en panne : refus explicite (ok=false + error)")
            get(f"{sim}/api/printer-fault?mode=off")

    failed = [w for ok, w in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} vérifications conformes")
    return 1 if failed else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Test de conformité d'un démon CUPPS")
    ap.add_argument("url", nargs="?", default="ws://localhost:9001/cupps")
    ap.add_argument("--sim", help="adresse HTTP du simulateur, pour tester aussi les lectures")
    a = ap.parse_args()
    try:
        sys.exit(asyncio.run(main(a.url, a.sim)))
    except OSError as e:
        print(f"Démon injoignable : {e}")
        sys.exit(1)
