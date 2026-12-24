"""Configuration compagnie : validation du fichier et prise en compte par le métier."""
import copy
import json
from datetime import datetime, timezone

import pytest

from app.core import airline_config
from app.core.airline_config import ConfigError, load

DEMO = json.loads(airline_config.DEFAULT_PATH.read_text(encoding="utf-8"))


def write(tmp_path, data):
    p = tmp_path / "airline.json"
    p.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")
    return p


def variant(**changes):
    d = copy.deepcopy(DEMO)
    for path, value in changes.items():
        node = d
        keys = path.split("__")
        for k in keys[:-1]:
            node = node[int(k)] if isinstance(node, list) else node[k]
        node[keys[-1]] = value
    return d


def test_demo_config_is_valid():
    cfg = load()
    assert cfg.airline.code == "AA" and set(cfg.aircraft) == {"B738", "A320", "E190"}


@pytest.mark.parametrize("change, message", [
    ({"aircraft__B738__sections__0__aisle_after": "B"}, "aisle_after"),
    ({"aircraft__B738__sections__1__exit_rows": [40]}, "hors de la section"),
    ({"aircraft__B738__sections__1__rows": [3, 31]}, "deux sections"),
    ({"aircraft__A320__sections__1__blocked": ["29A"]}, "siège bloqué"),
    ({"baggage__allowance": {"Y": {"pieces": 1, "max_kg": 23}}}, "franchise bagage manquante"),
    ({"messages__originator": "DFW"}, "Type B"),
    ({"airline__numeric": "1"}, "numeric"),
    ({"baggage__allowance__Y__max_kg": 40}, "max_bag_kg"),
])
def test_invalid_configs_are_explained(tmp_path, change, message):
    with pytest.raises(ConfigError) as e:
        load(write(tmp_path, variant(**change)))
    assert message in str(e.value)


def test_bad_json_and_missing_file(tmp_path):
    with pytest.raises(ConfigError, match="JSON invalide"):
        load(write(tmp_path, "{ oops"))
    with pytest.raises(ConfigError, match="introuvable"):
        load(tmp_path / "absent.json")


def test_skip_rows_and_values_used_by_business_rules(tmp_path, monkeypatch):
    from app.core import baggage_rules, seatmaps
    d = variant(aircraft__B738__sections__1__skip_rows=[13],
                baggage__allowance__Y={"pieces": 2, "max_kg": 20}, baggage__currency="EUR")
    cfg = load(write(tmp_path, d))
    monkeypatch.setattr(airline_config, "get", lambda: cfg)
    m = seatmaps.build_seat_map("B738")
    assert "13A" not in m and "12A" in m and "14A" in m
    assert {t["code"]: t["seats"] for t in seatmaps.aircraft_types()}["B738"]["Y"] == 144
    r = baggage_rules.assess("Y", [{"weight_kg": 19}, {"weight_kg": 21}])
    assert r["currency"] == "EUR" and r["items"][0]["amount"] == 0
    assert [c["code"] for c in r["items"][1]["charges"]] == ["OVERWEIGHT"]


def test_type_b_envelope(tmp_path, monkeypatch):
    from app.core.iata_parser import type_b_envelope
    assert type_b_envelope("LDM") is None  # démo : pas d'adressage
    cfg = load(write(tmp_path, variant(messages__originator="DFWKOAA",
                                       messages__recipients={"LDM": ["JFKKLAA", "HDQOOAA"]})))
    monkeypatch.setattr(airline_config, "get", lambda: cfg)
    env = type_b_envelope("LDM", datetime(2026, 12, 11, 14, 5, tzinfo=timezone.utc))
    assert env == "QU JFKKLAA HDQOOAA\n.DFWKOAA 111405"
    assert type_b_envelope("PSM") is None  # pas de destinataire configuré pour ce type
