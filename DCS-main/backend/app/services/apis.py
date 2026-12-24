"""Contrôle du document de voyage (MRZ) contre la réservation."""
import re
import unicodedata

from app.models.flight_doc import TravelDocument


def _norm(s: str | None) -> list[str]:
    """Majuscules, sans accents ; '<' et '-' de la MRZ deviennent des espaces."""
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z]+", " ", s).split()


def document_matches(pax: dict, doc: TravelDocument) -> bool:
    """Le nom de la MRZ doit correspondre à celui du dossier.
    Tolère la troncature MRZ (noms longs) et les prénoms multiples."""
    pax_last, doc_last = " ".join(_norm(pax.get("last_name"))), " ".join(_norm(doc.last_name))
    if not pax_last or not doc_last:
        return False
    if not (pax_last == doc_last or (len(doc_last) >= 10 and pax_last.startswith(doc_last))):
        return False
    pax_first = _norm(pax.get("first_name"))
    if not pax_first:
        return True
    return pax_first[0] in _norm(doc.first_name)


def apis_fields(doc: TravelDocument) -> dict:
    return {"passport_number": doc.passport_number.upper(), "nationality": doc.nationality,
            "passport_expiry": doc.expiry}
