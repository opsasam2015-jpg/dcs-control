"""Journal des échanges avec l'hôte et file de reprise."""
import asyncio
from datetime import datetime, timedelta, timezone

from app.core.sabre_client import SabreResponse
from app.services import host_link
from tests.conftest import FLIGHT, MONGO_DB, MONGO_URI


def run(fn):
    from motor.motor_asyncio import AsyncIOMotorClient

    async def go():
        return await fn(AsyncIOMotorClient(MONGO_URI)[MONGO_DB])
    return asyncio.run(go())


def test_host_calls_are_journaled_without_personal_data(client, mongo):
    mongo.host_exchanges.delete_many({})
    client.post(f"/flights/{FLIGHT}/checkin", json={"pax_id": "PAX_9812", "requested_seat": "12B",
                "document": {"last_name": "DUPONT", "first_name": "JEAN", "passport_number": "18AB12345",
                             "nationality": "FRA", "expiry": "2031-05-20"}})
    x = client.get("/host/exchanges", params={"flight_id": FLIGHT}).json()[0]
    assert x["op"] == "CHECKIN" and x["ok"] and x["pax_id"] == "PAX_9812" and x["seq_number"]
    assert x["request"]["pax"] == {"pax_id": "PAX_9812", "has_document": True}
    assert "18AB12345" not in str(x)


def test_outbox_retries_with_backoff_then_gives_up(mongo, monkeypatch):
    mongo.host_outbox.delete_many({})
    oid = run(lambda db: host_link.enqueue(db, "CANCEL", {"flight_id": FLIGHT, "pax_id": "PAX_9812", "seq_number": "0042"}, "test"))
    answers = []

    async def fake_execute(op, args):
        answers.append(op)
        return SabreResponse(False, error_message="TIMEOUT")
    monkeypatch.setattr(host_link, "_execute", fake_execute)

    t = datetime.now(timezone.utc)
    assert run(lambda db: host_link.process_due(db, t)) == 0                 # pas encore dû (1 min)
    t += timedelta(minutes=2)
    assert run(lambda db: host_link.process_due(db, t)) == 1
    item = mongo.host_outbox.find_one({"_id": oid})
    assert item["status"] == "PENDING" and item["attempts"] == 1 and item["last_error"] == "TIMEOUT"
    for _ in range(host_link.MAX_ATTEMPTS):
        t += timedelta(days=1)
        run(lambda db: host_link.process_due(db, t))
    item = mongo.host_outbox.find_one({"_id": oid})
    assert item["status"] == "FAILED" and item["attempts"] == host_link.MAX_ATTEMPTS


def test_outbox_success_and_manual_retry(client, as_agent, mongo, monkeypatch):
    mongo.host_outbox.delete_many({})
    oid = run(lambda db: host_link.enqueue(db, "CANCEL", {"flight_id": FLIGHT, "pax_id": "PAX_9812"}, "test"))
    mongo.host_outbox.update_one({"_id": oid}, {"$set": {"status": "FAILED", "attempts": 10}})
    assert [i["_id"] for i in client.get("/host/outbox").json()] == [oid]
    assert as_agent("COMPTOIR1").get("/host/outbox").status_code == 403
    assert client.post(f"/host/outbox/{oid}/retry").status_code == 200

    async def ok(op, args):
        return SabreResponse(True)
    monkeypatch.setattr(host_link, "_execute", ok)
    run(lambda db: host_link.process_due(db))
    assert mongo.host_outbox.find_one({"_id": oid})["status"] == "DONE"
    assert client.get("/host/outbox").json() == []               # les terminées sont masquées par défaut
    assert client.post(f"/host/outbox/{oid}/retry").status_code == 404
