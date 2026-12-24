"""Journal des actions des agents."""
from datetime import datetime, timezone


async def audit(db, agent: dict | None, action: str, flight_id: str | None = None,
                pax_id: str | None = None, **details) -> None:
    await db.audit.insert_one({
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "agent_id": (agent or {}).get("id"), "role": (agent or {}).get("role"),
        "action": action, "flight_id": flight_id, "pax_id": pax_id,
        **({"details": details} if details else {}),
    })
