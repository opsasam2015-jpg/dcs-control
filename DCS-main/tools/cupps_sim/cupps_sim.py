"""Simulateur du pont CUPPS (lecteur de passeport + imprimante ATB), pour développer sans matériel.

Lancé par docker compose (service « cupps »), ou à la main :
    pip install -r tools/cupps_sim/requirements.txt
    python tools/cupps_sim/cupps_sim.py            # écoute sur le port 9001

Sur le même port :
    /cupps          WebSocket utilisé par l'interface d'acceptation
    /               page de pilotage (boutons de scan, cartes imprimées)
    /api/state      état en JSON ; /api/scan/<n> envoie le passeport n°n

Avec docker compose, l'interface (port 5173) relaie /cupps et /cupps-sim/ vers ce service :
la page de pilotage s'ouvre sur http://<adresse de l'interface>/cupps-sim/

Commandes au clavier (si lancé dans un terminal) : 1..9 scanner, l liste, p impressions, q quitter.

Messages (même format que frontend/src/hooks/useCuppsBridge.ts) :
    -> navigateur : {"type": "MRZ", "data": {last_name, first_name, passport_number, nationality, expiry}}
    -> navigateur : {"type": "BCBP", "data": "M1DUPONT/JEAN…"}   (carte lue à la porte)
    <- navigateur : {"type": "PRINT_ATB", "payload": "<flux ZPL/PECTAB>"}
    <- navigateur : {"type": "PRINT_BTP", "payload": "<étiquette bagage ZPL>"}
    -> navigateur : {"type": "PRINT_ACK", "data": {"kind": "ATB"|"BTP", "ok": true, "file": ...}}
                    ou {"type": "PRINT_ACK", "data": {"kind": …, "ok": false, "error": "PAPER OUT"}}  (affiché à l'agent)
"""
import argparse
import asyncio
import http
import json
import re
import sys
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from websockets.asyncio.server import ServerConnection, serve
from websockets.http11 import Request, Response

PASSPORTS = [
    # Passagers du vol de démo (backend/app/seed.py)
    {"label": "DUPONT Jean – conforme", "last_name": "DUPONT", "first_name": "JEAN<PIERRE",
     "passport_number": "18AB12345", "nationality": "FRA", "expiry": "2031-05-20"},
    {"label": "MARTIN Léa – conforme", "last_name": "MARTIN", "first_name": "LEA",
     "passport_number": "21CD67890", "nationality": "FRA", "expiry": "2029-09-02"},
    # Cas d'erreur
    {"label": "DUPONT Jean – passeport bientôt expiré (rejet TIMATIC)", "last_name": "DUPONT",
     "first_name": "JEAN", "passport_number": "09ZZ00001", "nationality": "FRA", "expiry": "2026-12-31"},
    {"label": "DURAND Paul – personne absente du vol (doit être refusé)", "last_name": "DURAND",
     "first_name": "PAUL", "passport_number": "17EF24680", "nationality": "BEL", "expiry": "2030-03-15"},
]
MRZ_FIELDS = ("last_name", "first_name", "passport_number", "nationality", "expiry")

clients: set[ServerConnection] = set()
printer_fault: str | None = None  # ex. "PAPER OUT" : les impressions sont refusées (PRINT_ACK ok=false)
prints: list[dict] = []          # cartes imprimées, la plus récente en dernier
events: list[str] = []           # journal affiché sur la page de pilotage
OUT_DIR = Path("prints")


def log(msg: str) -> None:
    line = f"[{datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    events.append(line)
    del events[:-30]


def summarize_zpl(zpl: str) -> list[str]:
    """Extrait les textes lisibles (^FD...^FS) d'un flux ZPL, sans le code-barres."""
    fields = re.findall(r"\^A0[^\^]*\^FD(.*?)\^FS", zpl)
    return fields or ["(aucun champ texte reconnu)"]


def validate_doc(doc: dict) -> str | None:
    if not all(doc.get(k) for k in ("last_name", "passport_number", "nationality", "expiry")):
        return "nom, numéro, nationalité et date d'expiration sont obligatoires"
    if not re.fullmatch(r"[A-Z]{3}", doc["nationality"]):
        return "nationalité : 3 lettres (ex. FRA)"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", doc["expiry"]):
        return "date d'expiration au format AAAA-MM-JJ"
    return None


async def broadcast_mrz(doc: dict) -> int:
    data = {k: doc.get(k, "") for k in MRZ_FIELDS}
    if not clients:
        log("Aucun poste connecté : ouvrez l'interface d'acceptation puis réessayez.")
        return 0
    msg = json.dumps({"type": "MRZ", "data": data})
    for ws in list(clients):
        try:
            await ws.send(msg)
        except Exception:
            clients.discard(ws)
    log(f"Passeport scanné envoyé à {len(clients)} poste(s) : {data['last_name']}/{data['first_name']} "
        f"{data['nationality']} exp. {data['expiry']}")
    return len(clients)


def bcbp_of(zpl: str) -> str | None:
    """Données du code-barres 2D (^BX…^FD…^FS) d'une carte d'embarquement."""
    m = re.search(r"\^BX[^\^]*\^FD(.*?)\^FS", zpl)
    return m.group(1) if m else None


async def broadcast_bcbp(data: str) -> int:
    if not clients:
        log("Aucun poste connecté : ouvrez l'interface (onglet Porte) puis réessayez.")
        return 0
    msg = json.dumps({"type": "BCBP", "data": data})
    for ws in list(clients):
        try:
            await ws.send(msg)
        except Exception:
            clients.discard(ws)
    log(f"Carte lue à la porte : {data[2:22].strip()} siège {data[48:52].lstrip('0')}")
    return len(clients)


async def handle_print(ws: ServerConnection, payload: str, kind: str = "ATB") -> None:
    if printer_fault:
        log(f"Impression {kind} REFUSÉE : {printer_fault}")
        await ws.send(json.dumps({"type": "PRINT_ACK", "data": {"kind": kind, "ok": False, "error": printer_fault}}))
        return
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    if kind == "BTP":
        tag = re.search(r"\^B2[^\^]*\^FD(\d{10})", payload)
        suffix = f"_tag{tag.group(1)}" if tag else ""
    else:
        seq = re.search(r"SEQ (\d+)", payload)
        suffix = f"_seq{seq.group(1)}" if seq else ""
    name = f"{kind}_{now:%Y%m%d_%H%M%S_%f}{suffix}.zpl"
    path = OUT_DIR / name
    path.write_text(payload, encoding="utf-8")
    lines = summarize_zpl(payload)
    prints.append({"time": f"{now:%H:%M:%S}", "file": name, "kind": kind, "lines": lines, "zpl": payload,
                   "bcbp": bcbp_of(payload) if kind == "ATB" else None})
    del prints[:-50]
    log(f"Impression {kind} -> {path}")
    for line in lines:
        print(f"           │ {line}", flush=True)
    await ws.send(json.dumps({"type": "PRINT_ACK", "data": {"kind": kind, "file": str(path), "ok": True}}))


async def ws_handler(ws: ServerConnection) -> None:
    clients.add(ws)
    log(f"Poste connecté, {len(clients)} au total")
    try:
        async for raw in ws:
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                log(f"Message non JSON ignoré : {raw[:80]!r}")
                continue
            if msg.get("type") in ("PRINT_ATB", "PRINT_BTP") and isinstance(msg.get("payload"), str):
                await handle_print(ws, msg["payload"], msg["type"][-3:])
            else:
                log(f"Message ignoré : type={msg.get('type')!r}")
    finally:
        clients.discard(ws)
        log(f"Poste déconnecté, {len(clients)} restant(s)")


# ---------- page de pilotage (HTTP sur le même port) ----------

def _respond(conn: ServerConnection, status: int, body: str, ctype: str) -> Response:
    resp = conn.respond(http.HTTPStatus(status), body)
    del resp.headers["Content-Type"]
    resp.headers["Content-Type"] = ctype
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _json(conn: ServerConnection, data: dict, status: int = 200) -> Response:
    return _respond(conn, status, json.dumps(data, ensure_ascii=False), "application/json; charset=utf-8")


def state() -> dict:
    return {"clients": len(clients), "printer_fault": printer_fault, "passports": [{"n": i, "label": p["label"]} for i, p in enumerate(PASSPORTS, 1)],
            "prints": list(reversed(prints)), "events": list(reversed(events))}


async def process_request(conn: ServerConnection, request: Request) -> Response | None:
    url = urlsplit(request.path)
    path = url.path
    if path == "/cupps":
        return None  # poignée de main WebSocket normale
    if request.headers.get("Upgrade", "").lower() == "websocket":
        return conn.respond(http.HTTPStatus.NOT_FOUND, "WebSocket attendu sur /cupps\n")
    if path in ("/", "/index.html"):
        return _respond(conn, 200, PANEL_HTML, "text/html; charset=utf-8")
    if path == "/api/state":
        return _json(conn, state())
    m = re.fullmatch(r"/api/scan/(\d+)", path)
    if m:
        n = int(m.group(1))
        if not 1 <= n <= len(PASSPORTS):
            return _json(conn, {"ok": False, "error": "passeport inconnu"}, 404)
        sent = await broadcast_mrz(PASSPORTS[n - 1])
        return _json(conn, {"ok": sent > 0, "sent_to": sent})
    if path == "/api/printer-fault":  # ?mode=PAPER_OUT | JAM | off
        global printer_fault
        mode = (parse_qs(url.query).get("mode") or ["off"])[0].upper()
        printer_fault = None if mode == "OFF" else {"PAPER_OUT": "PAPER OUT", "JAM": "PAPER JAM"}.get(mode, mode)
        log(f"Imprimante : {printer_fault or 'réparée'}")
        return _json(conn, {"ok": True, "printer_fault": printer_fault})
    if path == "/api/gate-scan":  # lecteur de la porte : ?file=<carte imprimée> ou ?bcbp=<données>
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        data = q.get("bcbp") or next((p["bcbp"] for p in prints if p["file"] == q.get("file")), None)
        if q.get("other_flight") and data:  # pour tester : même carte, autre numéro de vol
            data = data[:36] + "AA 00999" + data[44:]
        if not data:
            return _json(conn, {"ok": False, "error": "carte introuvable"}, 404)
        sent = await broadcast_bcbp(data)
        return _json(conn, {"ok": sent > 0, "sent_to": sent})
    if path == "/api/scan":  # passeport personnalisé : ?last_name=..&first_name=..&...
        q = {k: v[0].strip().upper() for k, v in parse_qs(url.query).items()}
        doc = {k: q.get(k, "") for k in MRZ_FIELDS}
        err = validate_doc(doc)
        if err:
            return _json(conn, {"ok": False, "error": err}, 400)
        sent = await broadcast_mrz(doc)
        return _json(conn, {"ok": sent > 0, "sent_to": sent})
    return conn.respond(http.HTTPStatus.NOT_FOUND, "Introuvable\n")


PANEL_HTML = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Simulateur CUPPS</title>
<style>
 body{font-family:system-ui,sans-serif;max-width:900px;margin:24px auto;padding:0 16px;color:#1b1b1b}
 h1{margin-bottom:4px} .muted{color:#666;font-size:13px}
 .status{display:inline-block;padding:4px 10px;border-radius:12px;font-size:14px;margin:8px 0}
 .on{background:#e8f5e9;color:#1b5e20} .off{background:#ffebee;color:#b71c1c}
 section{margin-top:24px} .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:8px}
 button.gate{padding:6px 10px;font-size:13px}
 button{padding:10px;font-size:14px;text-align:left;border:1px solid #90a4ae;border-radius:6px;background:#fafafa;cursor:pointer}
 button:hover{background:#eceff1} button:disabled{opacity:.5;cursor:not-allowed}
 form{display:flex;flex-wrap:wrap;gap:6px;align-items:center} input{padding:8px;width:120px}
 #msg{min-height:20px;font-size:14px;margin-top:8px}
 .card{border:1px dashed #607d8b;border-radius:8px;padding:10px 14px;margin-bottom:10px;background:#fffdf5;font-family:ui-monospace,monospace}
 .card .t{font-size:12px;color:#666;font-family:system-ui} .card b{font-size:18px}
 .card.tag{background:#f1f8e9;border-color:#689f38}
 details{font-size:12px;margin-top:6px} pre{white-space:pre-wrap;word-break:break-all;background:#f5f5f5;padding:8px}
 #events{font-family:ui-monospace,monospace;font-size:12px;background:#f5f5f5;padding:8px;max-height:200px;overflow:auto}
</style></head><body>
<h1>Simulateur CUPPS</h1>
<div class="muted">Faux lecteur de passeport, imprimantes (cartes et étiquettes) et lecteur de cartes de la porte.</div>
<div id="status" class="status off">…</div>

<section><h2>1. Scanner un passeport</h2>
<div class="muted">Le passeport est envoyé à l'interface d'acceptation ouverte dans un autre onglet.</div>
<div id="passports" class="grid" style="margin-top:8px"></div>
<details style="margin-top:12px;font-size:14px"><summary>Passeport personnalisé</summary>
<form id="custom" style="margin-top:8px">
 <input name="last_name" placeholder="NOM" required><input name="first_name" placeholder="PRÉNOM">
 <input name="passport_number" placeholder="N° passeport" required>
 <input name="nationality" placeholder="NAT (FRA)" maxlength="3" required>
 <input name="expiry" type="date" required><button type="submit">Scanner</button>
</form></details>
<div id="msg"></div></section>

<section><h2>2. Impressions (cartes et étiquettes)</h2>
<div style="margin:6px 0">Imprimante : <b id="printer">…</b>
 <button class="gate" id="fault">Simuler une panne (plus de papier)</button> <button class="gate" id="repair">Réparer</button></div>
<div class="muted">« Scanner à la porte » envoie la carte au lecteur de l'onglet Porte de l'interface.</div><div id="prints" class="muted">Aucune carte pour l'instant.</div></section>
<section><h2>Journal</h2><div id="events"></div></section>

<script>
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
let built = false;
function say(ok, text){ $("msg").style.color = ok ? "#1b5e20" : "#b71c1c"; $("msg").textContent = text; }
async function scan(url){
  try{ const r = await fetch(url); const d = await r.json();
    if(d.error) say(false, "Erreur : " + d.error);
    else if(d.sent_to) say(true, (url.includes("gate-scan") ? "Carte lue à la porte" : "Passeport envoyé") + " (" + d.sent_to + " poste(s)).");
    else say(false, "Aucune interface connectée : ouvrez l'interface d'acceptation dans un autre onglet.");
    refresh();
  }catch(e){ say(false, "Simulateur injoignable."); }
}
async function refresh(){
  let s; try{ s = await (await fetch("api/state")).json(); }catch(e){ $("status").className="status off"; $("status").textContent="Simulateur injoignable"; return; }
  $("status").className = "status " + (s.clients ? "on" : "off");
  $("status").textContent = s.clients ? "🟢 Interface connectée (" + s.clients + " poste(s))" : "🔴 Aucune interface connectée";
  if(!built){
    $("passports").innerHTML = s.passports.map(p => '<button data-n="'+p.n+'">'+esc(p.label)+'</button>').join("");
    $("passports").querySelectorAll("button").forEach(b => b.onclick = () => scan("api/scan/" + b.dataset.n));
    built = true;
  }
  $("prints").innerHTML = s.prints.length ? s.prints.map(p =>
    '<div class="card'+(p.kind==="BTP"?' tag':'')+'"><div class="t">'+(p.kind==="BTP"?"🧳 Étiquette bagage":"🎫 Carte d'embarquement")+' · '+esc(p.time)+' · '+esc(p.file)+'</div>' +
    p.lines.map((l,i) => (p.kind==="BTP" ? i===0 : i===2) ? '<b>'+esc(l)+'</b>' : esc(l)).join("<br>") +
    (p.bcbp ? '<div style="margin-top:6px;font-family:system-ui"><button data-file="'+esc(p.file)+'" class="gate">🛂 Scanner à la porte</button> '
      + '<button data-file="'+esc(p.file)+'" class="gate other">Scanner comme carte d&#39;un autre vol</button></div>' : '') +
    '<details><summary>Flux ZPL brut</summary><pre>'+esc(p.zpl)+'</pre></details></div>').join("")
    : "Aucune carte pour l'instant.";
  $("prints").querySelectorAll("button.gate").forEach(b => b.onclick = () =>
    scan("api/gate-scan?file=" + encodeURIComponent(b.dataset.file) + (b.classList.contains("other") ? "&other_flight=1" : "")));
  $("printer").textContent = s.printer_fault ? "EN PANNE (" + s.printer_fault + ")" : "prête";
  $("printer").style.color = s.printer_fault ? "#b71c1c" : "#1b5e20";
  $("events").innerHTML = s.events.map(esc).join("<br>") || "—";
}
$("custom").onsubmit = (e) => { e.preventDefault();
  const q = new URLSearchParams(new FormData(e.target)); scan("api/scan?" + q.toString()); };
$("fault").onclick = () => fetch("api/printer-fault?mode=PAPER_OUT").then(refresh);
$("repair").onclick = () => fetch("api/printer-fault?mode=off").then(refresh);
refresh(); setInterval(refresh, 2000);
</script></body></html>
"""


# ---------- console (optionnelle) ----------

def _stdin_reader(loop: asyncio.AbstractEventLoop, q: asyncio.Queue) -> None:
    """Thread démon : un Ctrl+C ne reste pas bloqué sur la lecture du clavier."""
    for line in sys.stdin:
        loop.call_soon_threadsafe(q.put_nowait, line)
    loop.call_soon_threadsafe(q.put_nowait, "")


def show_list() -> None:
    for i, p in enumerate(PASSPORTS, 1):
        print(f"  {i}. {p['label']}")


async def console(stop: asyncio.Event) -> None:
    q: asyncio.Queue[str] = asyncio.Queue()
    threading.Thread(target=_stdin_reader, args=(asyncio.get_running_loop(), q), daemon=True).start()
    show_list()
    print("Commandes : 1-9 scanner · l liste · p impressions · q quitter", flush=True)
    while not stop.is_set():
        line = await q.get()
        if line == "":  # pas de clavier (docker) : on continue à servir
            return
        cmd = line.strip()
        if cmd == "q":
            stop.set()
        elif cmd == "l":
            show_list()
        elif cmd == "p":
            print("\n".join(f"  {p['file']}" for p in prints) or "  (aucune impression)", flush=True)
        elif cmd.isdigit() and 1 <= int(cmd) <= len(PASSPORTS):
            await broadcast_mrz(PASSPORTS[int(cmd) - 1])
        elif cmd:
            print("  Commande inconnue (l pour la liste, q pour quitter)", flush=True)


async def main() -> None:
    global OUT_DIR
    ap = argparse.ArgumentParser(description="Simulateur du pont CUPPS")
    ap.add_argument("--host", default="localhost", help="0.0.0.0 pour accepter les autres conteneurs")
    ap.add_argument("--port", type=int, default=9001)
    ap.add_argument("--out", default="prints", help="dossier des cartes imprimées (défaut : ./prints)")
    ap.add_argument("--no-console", action="store_true", help="pas de commandes au clavier")
    args = ap.parse_args()
    OUT_DIR = Path(args.out)

    stop = asyncio.Event()
    async with serve(ws_handler, args.host, args.port, process_request=process_request):
        log(f"Pont CUPPS simulé sur le port {args.port} : WebSocket /cupps, page de pilotage /")
        if not args.no_console:
            await console(stop)  # rend la main si l'entrée standard se ferme
        await stop.wait()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
