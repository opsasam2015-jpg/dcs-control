"""Connexion des agents, rôles, verrouillage, journal des actions."""
from tests.conftest import FLIGHT


def login(client_factory, agent_id, pin):
    return client_factory(None).post("/auth/login", json={"agent_id": agent_id, "pin": pin})


def test_requests_without_valid_token_are_refused(as_agent):
    anon = as_agent(None)
    assert anon.get(f"/flights/{FLIGHT}").status_code == 401
    bad = anon.get(f"/flights/{FLIGHT}", headers={"Authorization": "Bearer abc.def"})
    assert bad.status_code == 401


def test_login(as_agent, mongo):
    r = login(as_agent, "comptoir1", "1111")      # identifiant insensible à la casse
    assert r.status_code == 200 and r.json()["agent"]["role"] == "CHECKIN" and r.json()["token"]
    assert login(as_agent, "COMPTOIR1", "0000").status_code == 401
    assert login(as_agent, "INCONNU", "1111").status_code == 401
    me = as_agent(None).get("/auth/me", headers={"Authorization": f"Bearer {r.json()['token']}"})
    assert me.json()["id"] == "COMPTOIR1"
    assert mongo.agents.find_one({"_id": "COMPTOIR1"})["pin_hash"].startswith("pbkdf2_sha256$")


def test_lockout_after_repeated_failures(as_agent):
    for _ in range(5):
        assert login(as_agent, "PORTE1", "0000").status_code == 401
    assert login(as_agent, "PORTE1", "2222").status_code == 423  # même le bon PIN est refusé


def test_checkin_agent_permissions(as_agent):
    c = as_agent("COMPTOIR1")
    assert c.post(f"/flights/{FLIGHT}/checkin", json={"pax_id": "PAX_9812", "requested_seat": "12B"}).status_code == 200
    assert c.post(f"/flights/{FLIGHT}/boarding", json={"pax_id": "PAX_9812"}).status_code == 403
    assert c.post(f"/flights/{FLIGHT}/close").status_code == 403
    assert c.post(f"/flights/{FLIGHT}/equipment-change", json={"aircraft_type": "E190"}).status_code == 403
    assert c.get(f"/flights/{FLIGHT}/audit").status_code == 403


def test_gate_agent_permissions(as_agent):
    gate = as_agent("PORTE1")
    r = gate.post(f"/flights/{FLIGHT}/checkin", json={"pax_id": "PAX_9812", "requested_seat": "12B"})
    assert r.status_code == 403 and "porte" in r.json()["detail"]
    as_agent("COMPTOIR1").post(f"/flights/{FLIGHT}/checkin", json={"pax_id": "PAX_9812", "requested_seat": "12B"})
    assert gate.post(f"/flights/{FLIGHT}/checkin", json={"pax_id": "PAX_9812", "requested_seat": "13A"}).status_code == 200
    assert gate.post(f"/flights/{FLIGHT}/boarding", json={"pax_id": "PAX_9812"}).status_code == 200
    assert gate.post(f"/flights/{FLIGHT}/cancel", params={"pax_id": "PAX_9813"}).status_code == 403


def test_audit_trail(as_agent, mongo):
    mongo.audit.delete_many({"flight_id": FLIGHT})
    as_agent("COMPTOIR1").post(f"/flights/{FLIGHT}/checkin", json={"pax_id": "PAX_9812", "requested_seat": "12B"})
    as_agent("PORTE1").post(f"/flights/{FLIGHT}/boarding", json={"pax_id": "PAX_9812"})
    log = as_agent("SUPER1").get(f"/flights/{FLIGHT}/audit").json()
    assert [(a["action"], a["agent_id"]) for a in log][:2] == [("BOARD", "PORTE1"), ("ACCEPT", "COMPTOIR1")]
    assert log[1]["details"]["seat"] == "12B" and log[0]["details"]["method"] == "manual"


def test_websocket_requires_token(agents):
    import json
    import pytest
    from websockets.exceptions import InvalidStatus
    from websockets.sync.client import connect
    from tests.conftest import API_URL

    url = API_URL.replace("http", "ws") + f"/ws/flights/{FLIGHT}"
    with pytest.raises(InvalidStatus):
        with connect(url, open_timeout=5):
            pass
    with connect(f"{url}?token={agents['PORTE1']}", open_timeout=5) as ws:
        assert json.loads(ws.recv(timeout=5))["type"] == "snapshot"
