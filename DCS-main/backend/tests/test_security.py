"""Sécurité de production : contrôles au démarrage, administration des agents, révocation des sessions."""
import asyncio
from types import SimpleNamespace

import pytest

from app import admin
from app.core.startup_checks import problems
from app.seed import build_agents
from tests.conftest import FLIGHT, MONGO_DB, MONGO_URI


def run(coro_fn):
    """Exécute une fonction d'administration contre la base de test."""
    from motor.motor_asyncio import AsyncIOMotorClient

    async def go():
        return await coro_fn(AsyncIOMotorClient(MONGO_URI)[MONGO_DB])
    return asyncio.run(go())


def settings(**kw):
    base = dict(app_env="development", auth_secret="dev-only-change-me", sabre_mock=True, airline_config="")
    return SimpleNamespace(**{**base, **kw})


def test_startup_refused_in_production_with_weak_secret():
    errors, _ = problems(settings(app_env="production"))
    assert errors and "AUTH_SECRET" in errors[0]
    errors, _ = problems(settings(app_env="production", auth_secret="court"))
    assert errors
    errors, warnings = problems(settings(app_env="production", auth_secret="x" * 48))
    assert errors == [] and any("SABRE_MOCK" in w for w in warnings)
    errors, warnings = problems(settings())  # développement : simple avertissement
    assert errors == [] and any("AUTH_SECRET" in w for w in warnings)


def test_pin_policy():
    admin.check_pin("482915", production=True)
    for bad, prod in [("1234", False), ("777777", True), ("4829", True), ("12ab", False)]:
        with pytest.raises(admin.AdminError):
            admin.check_pin(bad, production=prod)


def test_add_agent_validation(mongo):
    mongo.agents.delete_many({"_id": "TEST_AG"})
    run(lambda db: admin.add_agent(db, "test_ag", "Test", "CHECKIN", "482915"))
    assert mongo.agents.find_one({"_id": "TEST_AG"})["role"] == "CHECKIN"
    with pytest.raises(admin.AdminError, match="existe déjà"):
        run(lambda db: admin.add_agent(db, "TEST_AG", "Test", "CHECKIN", "482915"))
    with pytest.raises(admin.AdminError, match="Rôle"):
        run(lambda db: admin.add_agent(db, "TEST_AG2", "Test", "PILOT", "482915"))
    mongo.agents.delete_many({"_id": "TEST_AG"})


def test_pin_change_and_disable_revoke_sessions(as_agent, mongo):
    mongo.agents.delete_many({"_id": "TEST_REV"})
    run(lambda db: admin.add_agent(db, "TEST_REV", "Test", "GATE", "482915"))
    anon = as_agent(None)
    token = anon.post("/auth/login", json={"agent_id": "TEST_REV", "pin": "482915"}).json()["token"]
    hdr = {"Authorization": f"Bearer {token}"}
    assert anon.get(f"/flights/{FLIGHT}", headers=hdr).status_code == 200
    run(lambda db: admin.set_pin(db, "TEST_REV", "539106"))
    r = anon.get(f"/flights/{FLIGHT}", headers=hdr)
    assert r.status_code == 401 and "révoquée" in r.json()["detail"]
    token = anon.post("/auth/login", json={"agent_id": "TEST_REV", "pin": "539106"}).json()["token"]
    run(lambda db: admin.set_active(db, "TEST_REV", False))
    assert anon.get(f"/flights/{FLIGHT}", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert anon.post("/auth/login", json={"agent_id": "TEST_REV", "pin": "539106"}).status_code == 401
    mongo.agents.delete_many({"_id": "TEST_REV"})


def test_remove_demo_keeps_a_supervisor(mongo):
    try:
        with pytest.raises(admin.AdminError, match="aucun superviseur"):
            run(admin.remove_demo)                       # SUPER1 est le seul superviseur
        run(lambda db: admin.add_agent(db, "CHEF_ESCALE", "Chef", "SUPERVISOR", "482915"))
        assert sorted(run(admin.remove_demo)) == ["COMPTOIR1", "PORTE1", "SUPER1"]
        assert mongo.agents.count_documents({"_id": {"$in": list(admin.DEMO_IDS)}}) == 0
        with pytest.raises(admin.AdminError, match="aucun superviseur"):
            run(lambda db: admin.set_active(db, "CHEF_ESCALE", False))
    finally:                                            # remettre les agents de démo pour les autres tests
        mongo.agents.delete_many({"_id": "CHEF_ESCALE"})
        for a in build_agents():
            mongo.agents.replace_one({"_id": a["_id"]}, a, upsert=True)
