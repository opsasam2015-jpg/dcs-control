"""Listes passagers PNL/ADL : lecture et application à un vol."""
import pytest

from app.core.pnl import PnlError, parse
from app.services.flights import FlightError, apply_list, new_flight

PNL = """PNL
AA200/21DEC DFW PART1
-LAX003Y
1SMITH/JOHNMR .L/LAX201
.R/TKNE HK1 0012345600001
2PETIT/MARCMR/LUCASMSTR .L/FAM001
.R/TKNE HK1 0012345600002/1
.R/WCHR HK1/1
-LAX001C
1TANAKA/YUKIMS .L/LAX203
ENDPNL"""


def flight():
    return new_flight("AA200", "2026-12-21", "DFW", "LAX", "09:50", "A320")


def names(f):
    return sorted(f"{p['last_name']}/{p['first_name']}" for p in f["passengers"])


def test_parse_pnl():
    pl = parse(PNL)
    assert (pl.kind, pl.flight_number, pl.day, pl.month, pl.origin) == ("PNL", "AA200", 21, 12, "DFW")
    assert pl.errors == []
    by = {p.first_name: p for p in pl.passengers}
    assert set(by) == {"JOHN", "MARC", "LUCAS", "YUKI"}
    assert by["JOHN"].eticket == "0012345600001" and by["JOHN"].title == "MR"
    assert by["MARC"].ssr == ["WCHR"] and by["MARC"].eticket == "0012345600002"
    assert by["LUCAS"].ssr == ["CHLD"] and by["LUCAS"].pnr == "FAM001"   # MSTR = enfant
    assert by["YUKI"].booking_class == "C"
    assert by["MARC"].pax_id == parse(PNL).passengers[1].pax_id         # identifiant stable


@pytest.mark.parametrize("text, msg", [
    ("HELLO\nAA200/21DEC DFW\nENDPNL", "PNL ou ADL"),
    ("PNL\nAA200 21DEC\nENDPNL", "Ligne 2"),
    ("PNL\nAA200/21XXX DFW\nENDPNL", "mois"),
    ("PNL\nAA200/21DEC DFW\n-LAX001Y\n1A/BMR .L/ABC123", "ENDPNL"),
])
def test_parse_rejects_bad_headers(text, msg):
    with pytest.raises(PnlError, match=msg):
        parse(text)


def test_parse_reports_bad_lines():
    pl = parse("PNL\nAA200/21DEC DFW\n1EARLY/BIRDMR .L/ABC123\n-LAX002Y\n2DOE/JANEMS .L/ABC124\n"
               "1NOPNR/BOBMR\n.R/TKNE HK1 0012345600009/3\nGARBAGE\nENDPNL")
    assert len(pl.errors) == 5 and pl.passengers == []


def test_apply_pnl_maps_cabins():
    f = flight()
    pax, rep = apply_list(f, parse(PNL))
    cabins = {p["first_name"]: p["cabin"] for p in pax}
    assert cabins == {"JOHN": "Y", "MARC": "Y", "LUCAS": "Y", "YUKI": "J"}
    assert len(rep["added"]) == 4 and rep["errors"] == []
    assert all(p["acceptance_status"] == "BOOKED" for p in pax)


def test_pnl_replaces_booked_but_keeps_accepted():
    f = flight()
    f["passengers"], _ = apply_list(f, parse(PNL))
    smith = next(p for p in f["passengers"] if p["last_name"] == "SMITH")
    smith.update(acceptance_status="CKIN", seat="10A")
    second = PNL.replace("1SMITH/JOHNMR .L/LAX201\n.R/TKNE HK1 0012345600001\n", "") \
                .replace("1TANAKA/YUKIMS .L/LAX203", "1TANAKA/YUKIMS .L/LAX203\n.R/VGML HK1").replace("-LAX003Y", "-LAX002Y")
    pax, rep = apply_list(f, parse(second))
    assert "SMITH/JOHN" in [f"{p['last_name']}/{p['first_name']}" for p in pax]   # accepté : conservé
    assert any("SMITH" in w and "conservé" in w for w in rep["warnings"])
    assert any("TANAKA" in u and "ssr" in u for u in rep["updated"])


def test_adl_add_delete_change():
    f = flight()
    f["passengers"], _ = apply_list(f, parse(PNL))
    next(p for p in f["passengers"] if p["first_name"] == "JOHN").update(acceptance_status="CKIN", seat="10A")
    adl = ("ADL\nAA200/21DEC DFW PART1\n-LAX001Y\nADD\n1MOREAU/PAULMR .L/LAX299\nDEL\n1SMITH/JOHNMR .L/LAX201\n"
           "2PETIT/MARCMR/LUCASMSTR .L/FAM001\n-LAX001J\nCHG\n1TANAKA/YUKIMS .L/LAX203\nENDADL")
    pax, rep = apply_list(f, parse(adl))
    assert rep["added"] == ["MOREAU/PAUL"] and sorted(rep["removed"]) == ["PETIT/LUCAS", "PETIT/MARC"]
    assert any("SMITH" in w and "ACCEPTÉ" in w for w in rep["warnings"])   # accepté : pas supprimé
    assert "SMITH/JOHN" in [f"{p['last_name']}/{p['first_name']}" for p in pax]


def test_list_for_another_flight_or_destination():
    with pytest.raises(FlightError, match="pas ce vol"):
        apply_list(flight(), parse(PNL.replace("AA200/21DEC", "AA201/21DEC")))
    pax, rep = apply_list(flight(), parse(PNL.replace("-LAX001C", "-SFO001C")))
    assert any("destination SFO" in e for e in rep["errors"]) and len(pax) == 3


def test_unknown_booking_class():
    pax, rep = apply_list(flight(), parse(PNL.replace("-LAX001C", "-LAX001X")))
    assert any("classe X" in e for e in rep["errors"])
