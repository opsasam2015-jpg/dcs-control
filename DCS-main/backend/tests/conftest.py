"""Fixtures d'intégration : stack lancée via `docker compose up -d` (API sur :8000, Mongo sur :27017)."""
import os
import httpx
import pytest
from pymongo import MongoClient

from app.seed import DEMO_AGENTS, build, build_agents

API_URL = os.getenv("API_URL", "http://localhost:8000")
MONGO_URI = os.getenv("TEST_MONGO_URI", "mongodb://localhost:27017/?directConnection=true")
MONGO_DB = os.getenv("MONGO_DB", "dcs")
FLIGHT = "AA123_20261211_JFK"
# DCS_REQUIRE_STACK=1 (scripts/test.sh, CI) : stack injoignable = échec, et non tests ignorés
REQUIRE_STACK = os.getenv("DCS_REQUIRE_STACK") == "1"


def _unavailable(msg: str):
    (pytest.fail if REQUIRE_STACK else pytest.skip)(msg)


@pytest.fixture(scope="session")
def mongo():
    c = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000)
    try:
        c.admin.command("ping")
    except Exception:
        _unavailable("MongoDB injoignable : lancez `docker compose up -d`")
    yield c[MONGO_DB]
    c.close()


@pytest.fixture(scope="session")
def api_up():
    try:
        httpx.get(f"{API_URL}/health", timeout=3).raise_for_status()
    except Exception:
        _unavailable("API injoignable sur " + API_URL)


PINS = {a: pin for a, _, _, pin in DEMO_AGENTS}


@pytest.fixture(scope="session")
def agents(mongo, api_up):
    """Agents de démo créés une fois (hachage du PIN coûteux), jetons obtenus par la vraie connexion."""
    for a in build_agents():
        mongo.agents.replace_one({"_id": a["_id"]}, a, upsert=True)
    tokens = {}
    for agent_id, pin in PINS.items():
        r = httpx.post(f"{API_URL}/api/v1/auth/login", json={"agent_id": agent_id, "pin": pin}, timeout=10)
        r.raise_for_status()
        tokens[agent_id] = r.json()["token"]
    return tokens


@pytest.fixture(autouse=True)
def fresh_flight(mongo, api_up, agents):
    """Réinitialise le vol de démo (et les compteurs d'échec de connexion) avant chaque test."""
    f = build()
    mongo.flights.replace_one({"_id": f["_id"]}, f, upsert=True)
    mongo.flights.delete_many({"_id": {"$ne": FLIGHT}})  # vols créés par d'autres tests
    mongo.messages.delete_many({"flight_id": FLIGHT})
    mongo.agents.update_many({}, {"$set": {"failed_attempts": 0, "locked_until": None}})
    yield


@pytest.fixture
def as_agent(agents):
    """as_agent("PORTE1") : client HTTP connecté avec ce compte. as_agent(None) : sans connexion."""
    opened = []

    def _make(agent_id):
        headers = {"Authorization": f"Bearer {agents[agent_id]}"} if agent_id else {}
        c = httpx.Client(base_url=f"{API_URL}/api/v1", timeout=10, headers=headers)
        opened.append(c)
        return c
    yield _make
    for c in opened:
        c.close()


@pytest.fixture
def client(as_agent):
    """Par défaut : superviseur (tous les droits)."""
    return as_agent("SUPER1")


@pytest.fixture
def checkin(client):
    def _do(pax_id: str, seat: str, flight: str = FLIGHT):
        return client.post(f"/flights/{flight}/checkin", json={"pax_id": pax_id, "requested_seat": seat})
    return _do
