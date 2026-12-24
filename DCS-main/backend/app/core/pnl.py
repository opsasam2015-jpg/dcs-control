"""Lecture des listes passagers envoyées par la réservation : PNL (liste complète) et ADL (modifications).

Format SIMPLIFIÉ inspiré de l'IATA (AHM / Résolution 1708), à valider avec la compagnie :

    PNL                                  ou ADL
    AA123/11DEC DFW PART1                vol / jour+mois, escale de départ
    -JFK003Y                             destination, nombre, classe de réservation
    1DUPONT/JEANMR .L/XYZ789             nom(s) : 1 passager ; .L/ = dossier (PNR)
    .R/TKNE HK1 0012345678901            billet électronique (/2 = 2e nom du groupe)
    2PETIT/MARCMR/LUCASMSTR .L/FAM001    2 passagers, même nom de famille
    .R/CHLD HK1/2                        service spécial pour le 2e nom
    ADD | DEL | CHG                      (ADL) section des lignes suivantes
    ENDPNL / ENDADL
"""
import hashlib
import re
from dataclasses import dataclass, field

MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
TITLES = ("MSTR", "MISS", "MRS", "MR", "MS", "CHD", "DR")
CHILD_TITLES = {"MSTR", "MISS", "CHD"}

_FLIGHT = re.compile(r"^([A-Z0-9]{2}\d{1,4})/(\d{2})([A-Z]{3})\s+([A-Z]{3})(?:\s+PART(\d+))?$")
_CLASS = re.compile(r"^-([A-Z]{3})(\d{1,3})([A-Z])$")
_NAME = re.compile(r"^(\d{1,2})([A-Z][A-Z' -]*?)/(\S+?)(?=\s|$)(.*)$")
_PNR = re.compile(r"\.L/([A-Z0-9]{5,7})")
_TKNE = re.compile(r"^\.R/TKNE HK1 (\d{13})(?:/(\d+))?")
_SSR = re.compile(r"^\.R/([A-Z]{4}) HK1(?:/(\d+))?")


@dataclass
class ListPax:
    pnr: str
    last_name: str
    first_name: str
    booking_class: str
    destination: str
    title: str = ""
    eticket: str = ""
    ssr: list[str] = field(default_factory=list)
    action: str = "ADD"          # ADL : ADD, DEL ou CHG ; PNL : ADD

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.pnr, self.last_name, self.first_name)

    @property
    def pax_id(self) -> str:
        """Identifiant stable dérivé du dossier et du nom (même passager = même id d'un import à l'autre)."""
        return "P" + hashlib.sha1("|".join(self.key).encode()).hexdigest()[:10].upper()


@dataclass
class PassengerList:
    kind: str                     # PNL ou ADL
    flight_number: str
    day: int
    month: int
    origin: str
    passengers: list[ListPax]
    errors: list[str]             # lignes illisibles (numéro de ligne + raison)


class PnlError(ValueError):
    pass


def _split_title(first: str) -> tuple[str, str]:
    for t in TITLES:
        if first.endswith(t) and len(first) > len(t):
            return first[: -len(t)], t
    return first, ""


def parse(text: str) -> PassengerList:
    lines = [l.strip().upper() for l in (text or "").replace("\r", "").split("\n") if l.strip()]
    if not lines or lines[0] not in ("PNL", "ADL"):
        raise PnlError("La première ligne doit être PNL ou ADL")
    kind = lines[0]
    m = _FLIGHT.match(lines[1]) if len(lines) > 1 else None
    if not m:
        raise PnlError("Ligne 2 : vol attendu au format AA123/11DEC DFW")
    fno, day, mon, origin = m.group(1), int(m.group(2)), m.group(3), m.group(4)
    if mon not in MONTHS:
        raise PnlError(f"Ligne 2 : mois inconnu « {mon} »")
    if lines[-1] != f"END{kind}":
        raise PnlError(f"Dernière ligne attendue : END{kind} (liste incomplète ?)")

    pax: list[ListPax] = []
    errors: list[str] = []
    dest = bclass = None
    action = "ADD"
    group: list[ListPax] = []       # passagers de la dernière ligne de noms (pour les .R/ qui suivent)
    for n, line in enumerate(lines[2:-1], start=3):
        if kind == "ADL" and line in ("ADD", "DEL", "CHG"):
            action, group = line, []
            continue
        cm = _CLASS.match(line)
        if cm:
            dest, bclass, group = cm.group(1), cm.group(3), []
            continue
        if line.startswith(".R/"):
            tm, sm = _TKNE.match(line), _SSR.match(line)
            hit = tm or sm
            if not hit or not group:
                errors.append(f"Ligne {n} : remarque non reconnue ou sans passager « {line} »")
                continue
            idx = int(hit.group(2) or 1) - 1
            if not 0 <= idx < len(group):
                errors.append(f"Ligne {n} : passager n°{idx + 1} absent du groupe précédent")
                continue
            if tm:
                group[idx].eticket = tm.group(1)
            elif sm.group(1) not in group[idx].ssr:
                group[idx].ssr.append(sm.group(1))
            continue
        nm = _NAME.match(line)
        if not nm:
            errors.append(f"Ligne {n} : ligne illisible « {line} »")
            group = []
            continue
        if dest is None:
            errors.append(f"Ligne {n} : nom avant toute ligne destination/classe (-JFK012Y)")
            continue
        count, last, firsts, rest = int(nm.group(1)), nm.group(2).strip(), nm.group(3).split("/"), nm.group(4)
        pnr = _PNR.search(rest)
        if not pnr:
            errors.append(f"Ligne {n} : dossier .L/ manquant pour {last}")
            group = []
            continue
        if count != len(firsts):
            errors.append(f"Ligne {n} : {count} passager(s) annoncé(s), {len(firsts)} prénom(s) lu(s)")
            group = []
            continue
        group = []
        for f in firsts:
            first, title = _split_title(f)
            p = ListPax(pnr=pnr.group(1), last_name=last, first_name=first, booking_class=bclass,
                        destination=dest, title=title, action=action,
                        ssr=["CHLD"] if title in CHILD_TITLES else [])
            group.append(p)
            pax.append(p)
    return PassengerList(kind, fno, day, MONTHS.index(mon) + 1, origin, pax, errors)
