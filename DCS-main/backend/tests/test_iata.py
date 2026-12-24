from app.core.iata_parser import generate_bcbp, build_bsm, build_ldm
from app.models.flight_doc import TravelDocument
from app.services.apis import document_matches

F = {"flight_number": "AA123", "departure_date": "2026-12-11", "origin": "DFW",
     "destination": "JFK", "aircraft_type": "B738", "passengers": []}
P = {"last_name": "DUPONT", "first_name": "JEAN", "pnr": "XYZ789", "cabin": "Y"}


def test_bcbp_starts_with_format_and_name():
    s = generate_bcbp(F, P, "12B", "0042")
    assert s.startswith("M1DUPONT/JEAN")
    assert "DFWJFK" in s and "00123" not in s[:5]


def test_ldm_counts_checked_in():
    f = {**F, "passengers": [{"acceptance_status": "CKIN", "cabin": "Y", "bags": []}]}
    assert "PAX/1" in build_ldm(f)


def test_bsm_delete_indicator():
    pax = {**P, "bags": [{"tag_number": "0001458921", "weight_kg": 18.5}]}
    assert build_bsm(F, pax).startswith("BSM\n.V1/")
    assert build_bsm(F, pax, delete=True).startswith("BSM\nDEL\n.V1/")


def _doc(last, first):
    return TravelDocument(last_name=last, first_name=first, passport_number="X1",
                          nationality="FRA", expiry="2030-01-01")


def test_document_matches_names():
    pax = {"last_name": "Dupont", "first_name": "Jean"}
    assert document_matches(pax, _doc("DUPONT", "JEAN<PIERRE"))
    assert document_matches({"last_name": "Lefèvre", "first_name": "Zoé"}, _doc("LEFEVRE", "ZOE"))
    assert not document_matches(pax, _doc("MARTIN", "JEAN"))
    assert not document_matches(pax, _doc("DUPONT", "PAUL"))
    # MRZ tronquée sur un nom long
    assert document_matches({"last_name": "Vanderberghe-Delacroix", "first_name": "Ana"},
                            _doc("VANDERBERGHE<DEL", "ANA"))
