"""Franchise bagages et excédents, d'après la configuration compagnie (config/airline.json)."""
from app.core import airline_config


def max_bag_kg() -> float:
    return airline_config.get().baggage.max_bag_kg


def airline_numeric(carrier: str) -> str:
    a = airline_config.get().airline
    return a.numeric if carrier == a.code else "999"


def allowance_for(cabin: str) -> dict:
    allow = airline_config.get().baggage.allowance
    a = allow.get(cabin) or allow.get("Y") or next(iter(allow.values()))
    return {"pieces": a.pieces, "max_kg": a.max_kg}


def assess(cabin: str, bags: list[dict]) -> dict:
    """Charges par bagage, dans l'ordre d'enregistrement : les premiers sont couverts par la franchise."""
    cfg = airline_config.get().baggage
    a = allowance_for(cabin)
    items, total = [], 0
    for i, b in enumerate(bags):
        charges = []
        if i >= a["pieces"]:
            charges.append({"code": "EXTRA_PIECE", "label": "Bagage supplémentaire", "amount": cfg.fees.extra_piece})
        if b["weight_kg"] > a["max_kg"]:
            charges.append({"code": "OVERWEIGHT", "amount": cfg.fees.overweight,
                            "label": f"Surpoids ({b['weight_kg']:g} kg > {a['max_kg']:g} kg)"})
        amount = sum(c["amount"] for c in charges)
        total += amount
        items.append({"tag_number": b.get("tag_number"), "weight_kg": b["weight_kg"], "charges": charges, "amount": amount})
    return {"allowance": a, "pieces": len(bags), "total_kg": round(sum(b["weight_kg"] for b in bags), 1),
            "items": items, "total": total, "currency": cfg.currency}
