"""Dossiers à plusieurs passagers et éligibilité aux rangs d'issue."""
from app.core.seatmaps import build_seat_map
from app.services.groups import suggest_block
from tests.conftest import FLIGHT


def pax_doc(mongo, pax_id):
    f = mongo.flights.find_one({"_id": FLIGHT})
    return next(p for p in f["passengers"] if p["pax_id"] == pax_id)


def occupy(m, *seats):
    for s in seats:
        m[s]["status"] = "OCCUPIED"
    return m


def test_block_same_side_of_aisle():
    seats, how = suggest_block(build_seat_map("B738"), 3, "Y")
    assert how == "SIDE" and seats == ["7A", "7B", "7C"]


def test_block_falls_back_to_same_row_then_adjacent_rows():
    m = build_seat_map("B738")
    for r in range(7, 32):                       # un siège pris de chaque côté sur tous les rangs
        occupy(m, f"{r}B", f"{r}E")
    seats, how = suggest_block(m, 3, "Y")
    assert how == "ROW" and len(set(int(s[:-1]) for s in seats)) == 1
    m = build_seat_map("E190")                    # 4 sièges par rang : 6 personnes -> deux rangs
    seats, how = suggest_block(m, 6, "Y")
    assert how == "ADJACENT_ROWS" and seats[:4] == ["4A", "4C", "4D", "4F"]


def test_block_avoids_exit_rows():
    m = build_seat_map("B738")
    for r in [x for x in range(7, 32) if x not in (14, 15)]:
        occupy(m, *[f"{r}{l}" for l in "ABCDEF"])
    seats, how = suggest_block(m, 2, "Y")
    assert how == "NONE" and seats == []          # seuls restent les rangs d'issue


def test_group_info_and_checkin(client, mongo):
    g = client.get(f"/flights/{FLIGHT}/groups/fam001").json()
    assert [m["name"] for m in g["members"]] == ["PETIT/MARC", "PETIT/ANNE", "PETIT/LUCAS"]
    assert g["proposal"]["together"] == "SIDE" and len(set(g["proposal"]["seats"].values())) == 3
    r = client.post(f"/flights/{FLIGHT}/groups/FAM001/checkin")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["accepted"] == 3 and all(x["ok"] and x["pectab"] for x in body["results"])
    rows = {pax_doc(mongo, x["pax_id"])["seat"][:-1] for x in body["results"]}
    assert len(rows) == 1                         # tous dans le même rang
    assert client.post(f"/flights/{FLIGHT}/groups/FAM001/checkin").status_code == 409
    assert client.get(f"/flights/{FLIGHT}/groups/NOPE").status_code == 404


def test_group_checkin_with_chosen_seats_and_partial_failure(client, checkin, mongo):
    checkin("PAX_9812", "20A")                    # siège pris par un autre passager
    r = client.post(f"/flights/{FLIGHT}/groups/FAM001/checkin",
                    json={"seats": {"PAX_9820": "20A", "PAX_9821": "20B", "PAX_9822": "20C"}})
    res = {x["name"]: x for x in r.json()["results"]}
    assert not res["PETIT/MARC"]["ok"] and res["PETIT/ANNE"]["ok"] and res["PETIT/LUCAS"]["ok"]
    assert r.json()["accepted"] == 2


def test_child_cannot_sit_in_exit_row(checkin, mongo):
    r = checkin("PAX_9822", "14A")                # LUCAS : SSR CHLD, rang 14 = issue sur B738
    assert r.status_code == 409 and "CHLD" in r.json()["detail"]
    assert checkin("PAX_9820", "14A").status_code == 200   # MARC (adulte) : autorisé
    r = checkin("PAX_9814", "14A")                # BERNARD : cabine J de toute façon
    assert r.status_code == 409
