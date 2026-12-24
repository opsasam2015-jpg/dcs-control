"""BCBP (IATA Res. 792), PECTAB et BTP simplifiés, BSM, LDM, PSM et PTM.

Formats SIMPLIFIÉS à des fins de démonstration : à valider contre les spécifications IATA
(AHM pour LDM/PSM/PTM, Rés. 740 pour BSM/BTP) et les exigences de la compagnie."""
from datetime import date, datetime, timezone

_MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()


def _ddmmm(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day:02d}{_MONTHS[d.month - 1]}"


def type_b_envelope(mtype: str, now: datetime | None = None) -> str | None:
    """En-tête Type B (priorité + destinataires, puis .émetteur JJHHMM) si la compagnie l'a configuré."""
    from app.core import airline_config
    m = airline_config.get().messages
    to = m.recipients.get(mtype, [])
    if not m.originator or not to:
        return None
    now = now or datetime.now(timezone.utc)
    return f"{m.priority} {' '.join(to)}\n.{m.originator} {now:%d%H%M}"


async def store_message(db, flight_id: str, mtype: str, body: str, **extra):
    now = datetime.now(timezone.utc)
    env = type_b_envelope(mtype, now)
    await db.messages.insert_one({"flight_id": flight_id, "type": mtype, "body": body,
                                  **({"envelope": env, "telex": f"{env}\n{body}"} if env else {}),
                                  "created_at": now.isoformat(timespec="seconds"), **extra})


def _julian(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.timetuple().tm_yday:03d}"


def generate_bcbp(flight: dict, pax: dict, seat: str, seq: str) -> str:
    """BCBP mandatory items (format M, 1 segment)."""
    name = f"{pax['last_name']}/{pax['first_name']}"[:20].ljust(20)
    pnr = pax["pnr"][:6].ljust(7)
    carrier = flight["flight_number"][:2].ljust(3)
    fno = flight["flight_number"][2:].zfill(5)
    return (
        "M1" + name + "E" + pnr
        + flight["origin"] + flight["destination"] + carrier + fno
        + _julian(flight["departure_date"]) + pax.get("cabin", "Y")
        + seat.zfill(4) + seq.zfill(5) + "1" + "00"
    )


def generate_pectab(flight: dict, pax: dict, seat: str, seq: str) -> str:
    """Flux d'impression texte (à remplacer par le PECTAB réel de la compagnie)."""
    bcbp = generate_bcbp(flight, pax, seat, seq)
    lines = [
        "^XA",
        f"^FO40,40^A0N,40,40^FD{pax['last_name']}/{pax['first_name']}^FS",
        f"^FO40,100^A0N,30,30^FD{flight['flight_number']}  {flight['origin']}-{flight['destination']}  {flight['departure_date']}^FS",
        f"^FO40,150^A0N,60,60^FDSEAT {seat}^FS",
        f"^FO40,230^A0N,30,30^FDSEQ {seq}^FS",
        f"^FO40,280^BXN,6,200^FD{bcbp}^FS",
        "^XZ",
    ]
    return "\n".join(lines)


def generate_btp(flight: dict, pax: dict, bag: dict) -> str:
    """Étiquette bagage (BTP) : destination en gros, plaque à 10 chiffres en code-barres
    entrelacé 2/5 (Résolution IATA 740). Flux ZPL simplifié, à remplacer par le format réel."""
    tag = bag["tag_number"]
    carrier = flight["flight_number"][:2]
    lines = [
        "^XA",
        f"^FO40,30^A0N,120,120^FD{flight['destination']}^FS",
        f"^FO40,160^A0N,35,35^FD{flight['flight_number']} {flight['departure_date']}^FS",
        f"^FO40,205^A0N,30,30^FD{pax['last_name']}/{pax['first_name']}^FS",
        f"^FO40,250^A0N,40,40^FD{carrier} {tag[-6:]}^FS",
        f"^FO40,300^A0N,25,25^FD{bag['weight_kg']:g} KG^FS",
        f"^FO40,340^B2N,120,Y,N,N^FD{tag}^FS",
        "^XZ",
    ]
    return "\n".join(lines)


def build_bsm(flight: dict, pax: dict, delete: bool = False, bags: list[dict] | None = None) -> str:
    """Baggage Source Message (IATA 740) simplifié, un message par bagage.
    delete=True : BSM de suppression (indicateur DEL). bags : limiter à ces bagages."""
    msgs = []
    for bag in (pax.get("bags", []) if bags is None else bags):
        msgs.append("\n".join([
            "BSM", *(["DEL"] if delete else []), ".V1/1" + flight["destination"],
            ".I/" + flight["flight_number"] + "/" + _julian(flight["departure_date"]) + flight["origin"],
            ".N/" + bag["tag_number"] + "001",
            ".P/" + f"{pax['last_name']}/{pax['first_name']}",
            f".W/K/{round(bag['weight_kg'])}/1", "ENDBSM",
        ]))
    return "\n".join(msgs)


def build_ldm(flight: dict) -> str:
    """Load Message simplifié : passagers acceptés ou embarqués, par cabine, et leurs bagages."""
    pax = [p for p in flight.get("passengers", []) if p.get("acceptance_status") in ("CKIN", "BOARDED")]
    by_cabin: dict[str, int] = {}
    for p in pax:
        by_cabin[p.get("cabin", "Y")] = by_cabin.get(p.get("cabin", "Y"), 0) + 1
    pax_str = "/".join(f"{c}{n}" for c, n in sorted(by_cabin.items())) or "0"
    bags = sum(1 for p in pax for b in p.get("bags", []) if b.get("status") != "OFFLOADED")
    return f"LDM\n{flight['flight_number']}/{_julian(flight['departure_date'])}.{flight['aircraft_type']}\n-{flight['destination']}.{pax_str}\nPAX/{len(pax)} BAG/{bags}\nENDLDM"


async def emit_bsm_event(db, flight_id: str, pax_id: str, delete: bool = False,
                         bags: list[dict] | None = None):
    flight = await db.flights.find_one({"_id": flight_id})
    if not flight:
        return
    pax = next((p for p in flight["passengers"] if p["pax_id"] == pax_id), None)
    if not pax:
        return
    bsm = build_bsm(flight, pax, delete=delete, bags=bags)
    if bsm:  # pas de BSM pour un passager sans bagage
        await store_message(db, flight_id, "BSM", bsm, pax_id=pax_id, action="DEL" if delete else "ADD")
    await store_message(db, flight_id, "LDM", build_ldm(flight))


async def emit_ldm(db, flight_id: str):
    """LDM recalculé seul (ex. après un changement d'appareil)."""
    flight = await db.flights.find_one({"_id": flight_id})
    if flight:
        await store_message(db, flight_id, "LDM", build_ldm(flight))


def _header(flight: dict) -> str:
    return f"{flight['flight_number']}/{_ddmmm(flight['departure_date'])} {flight['origin']}"


def build_psm(flight: dict) -> str:
    """Passenger Service Message simplifié : passagers embarqués avec un service spécial (SSR)."""
    by_code: dict[str, list[dict]] = {}
    for p in flight.get("passengers", []):
        if p.get("acceptance_status") == "BOARDED":
            for code in p.get("ssr", []):
                by_code.setdefault(code, []).append(p)
    lines = ["PSM", _header(flight)]
    if not by_code:
        lines.append(f"{flight['destination']} NIL")
    for code, pxs in sorted(by_code.items()):
        lines.append(f"{flight['destination']} {code} {len(pxs)}")
        lines += [f"-{p['last_name']}/{p['first_name']} {p.get('seat') or ''}".rstrip() for p in pxs]
    return "\n".join(lines + ["ENDPSM"])


def build_ptm(flight: dict) -> str:
    """Passenger Transfer Message simplifié : passagers embarqués avec une correspondance."""
    groups: dict[tuple, list[dict]] = {}
    for p in flight.get("passengers", []):
        o = p.get("onward")
        if p.get("acceptance_status") == "BOARDED" and o:
            groups.setdefault((o["flight"], o["date"], o["destination"]), []).append(p)
    lines = ["PTM", _header(flight)]
    if not groups:
        lines.append("NIL")
    for (fno, day, dest), pxs in sorted(groups.items()):
        bags = sum(1 for p in pxs for b in p.get("bags", []) if b.get("status") != "OFFLOADED")
        names = " ".join(f"{p['last_name']}/{p['first_name']}" for p in pxs)
        lines.append(f"{fno}/{_ddmmm(day)[:2]} {dest} {len(pxs)}/{bags} {names}")
    return "\n".join(lines + ["ENDPTM"])


class BcbpError(ValueError):
    pass


def parse_bcbp(data: str) -> dict:
    """Lit les champs obligatoires d'un BCBP format M (1 segment), tel que généré par generate_bcbp :
    nom(20) E PNR(7) départ(3) arrivée(3) compagnie(3) vol(5) jour julien(3) cabine(1) siège(4) séquence(5)."""
    s = (data or "").rstrip("\r\n")
    if len(s) < 58 or not s.startswith("M1"):
        raise BcbpError("Code-barres illisible : ce n'est pas une carte d'embarquement BCBP")
    try:
        name = s[2:22].strip()
        last, _, first = name.partition("/")
        carrier = s[36:39].strip()
        return {
            "last_name": last, "first_name": first, "pnr": s[23:30].strip(),
            "origin": s[30:33], "destination": s[33:36],
            "flight_number": carrier + str(int(s[39:44])), "julian": s[44:47], "cabin": s[47],
            "seat": s[48:52].lstrip("0"), "seq": int(s[52:57]),
        }
    except ValueError as e:
        raise BcbpError(f"Code-barres BCBP invalide : {e}") from e
