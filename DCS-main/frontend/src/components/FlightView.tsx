import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type AuditEntry, type DcsMessage, type DepartResult, type FlightInfo, type Role } from "../services/api";
import EquipmentPanel from "./EquipmentPanel";
import HostPanel from "./HostPanel";
import PassengerListImport from "./PassengerListImport";

interface Props {
  flightId: string; flight: FlightInfo; role: Role; onChanged: () => void;
  print: (payload: string, kind: "ATB" | "BTP") => boolean;
}

const STATUS: Record<string, { label: string; color: string }> = {
  OPEN: { label: "Enregistrement ouvert", color: "#2e7d32" },
  CLOSED: { label: "Enregistrement fermé – embarquement", color: "#e65100" },
  DEPARTED: { label: "Parti", color: "#455a64" },
};
const ACTIONS: Record<string, string> = {
  LOGIN: "Connexion", LOGIN_FAILED: "Échec de connexion", ACCEPT: "Acceptation", ACCEPT_FAILED: "Acceptation refusée",
  SEAT_CHANGE: "Changement de siège", CANCEL: "Annulation", BAG_ADD: "Bagage ajouté", BAG_REMOVE: "Bagage supprimé",
  BOARD: "Embarquement", DEBOARD: "Débarquement", CLOSE: "Fermeture", REOPEN: "Réouverture", DEPART: "Départ",
  EQUIPMENT_CHANGE: "Changement d'appareil",
};

export default function FlightView({ flightId, flight, role, onChanged, print }: Props) {
  const [messages, setMessages] = useState<DcsMessage[]>([]);
  const [mtype, setMtype] = useState("");
  const [log, setLog] = useState<AuditEntry[]>([]);
  const [missing, setMissing] = useState<{ name: string; seat: string | null; bags: number }[] | null>(null);
  const [departed, setDeparted] = useState<DepartResult | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const sup = role === "SUPERVISOR";

  const loadSide = useCallback(() => {
    api.messages(flightId, mtype || undefined).then(setMessages).catch(() => setMessages([]));
    if (sup) api.audit(flightId).then(setLog).catch(() => setLog([]));
  }, [flightId, mtype, sup]);
  useEffect(() => { loadSide(); }, [loadSide, flight.status]);

  const pax = flight.passengers ?? [];
  const count = (s: string) => pax.filter((p) => p.acceptance_status === s).length;
  const bags = pax.flatMap((p) => p.bags ?? []).filter((b) => b.status !== "OFFLOADED").length;

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true); setMsg(null);
    try { await fn(); setMsg({ ok: true, text: ok }); onChanged(); loadSide(); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    finally { setBusy(false); }
  };

  const depart = async (offload: boolean) => {
    setBusy(true); setMsg(null);
    try {
      const r = await api.depart(flightId, offload);
      setDeparted(r); setMissing(null); onChanged(); loadSide();
    } catch (e) {
      const d = e instanceof ApiError ? (e.detail as { code?: string; missing?: { name: string; seat: string | null; bags: number }[] }) : null;
      if (d?.code === "MISSING_PASSENGERS") setMissing(d.missing ?? []);
      else setMsg({ ok: false, text: (e as Error).message });
    } finally { setBusy(false); }
  };

  const reprint = async (paxId: string, name: string) => {
    try {
      const bp = await api.boardingPass(flightId, paxId);
      setMsg(print(bp.pectab, "ATB") ? { ok: true, text: `Carte de ${name} (siège ${bp.seat}) réimprimée.` } : { ok: false, text: "Imprimante non connectée." });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };

  const st = STATUS[flight.status] ?? { label: flight.status, color: "#000" };
  return (
    <div>
      <p style={{ fontSize: 20 }}>Statut : <b style={{ color: st.color }}>{st.label}</b>
        {flight.departed_at && <span style={{ fontSize: 14, color: "#777" }}> · {flight.departed_at.slice(11, 16)} UTC</span>}</p>
      <p style={{ color: "#455a64" }}>
        {pax.length} réservés · {count("CKIN") + count("BOARDED")} acceptés · {count("BOARDED")} à bord
        {count("OFFLOADED") ? ` · ${count("OFFLOADED")} débarqué(s)` : ""} · {bags} bagage(s) en soute
      </p>

      {sup ? (
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {flight.status === "OPEN" && <button disabled={busy} onClick={() => act(() => api.close(flightId), "Enregistrement fermé.")}>Fermer l'enregistrement</button>}
          {flight.status === "CLOSED" && <>
            <button disabled={busy} onClick={() => act(() => api.reopen(flightId), "Enregistrement rouvert.")}>Rouvrir l'enregistrement</button>
            <button disabled={busy} onClick={() => depart(false)} style={{ fontWeight: 600 }}>Départ du vol</button>
          </>}
        </div>
      ) : <p style={{ fontSize: 13, color: "#777" }}>Fermeture et départ réservés au superviseur.</p>}

      {missing && (
        <div role="alert" style={{ marginTop: 12, background: "#fff3cd", padding: 12, borderRadius: 8 }}>
          <b>{missing.length} passager(s) accepté(s) non embarqué(s)</b> : ils seront débarqués, leur siège libéré et leurs bagages déchargés.
          <ul>{missing.map((m) => <li key={m.name}>{m.name} · {m.seat ?? "sans siège"}{m.bags ? ` · ${m.bags} bagage(s) à décharger` : ""}</li>)}</ul>
          <button disabled={busy} onClick={() => depart(true)}>Débarquer ces passagers et faire partir le vol</button>{" "}
          <button disabled={busy} onClick={() => setMissing(null)}>Attendre</button>
        </div>
      )}
      {departed && (
        <div style={{ marginTop: 12, background: "#e8f5e9", padding: 12, borderRadius: 8 }}>
          <b>Vol parti</b> : {departed.boarded} passager(s) à bord, {departed.bags_loaded} bagage(s) chargé(s)
          {departed.offloaded.length ? `, débarqués : ${departed.offloaded.join(", ")} (${departed.bags_offloaded} bagage(s) déchargé(s))` : ""}.
          Messages LDM, PSM et PTM envoyés.
        </div>
      )}
      {msg && <p role="status" style={{ color: msg.ok ? "#2e7d32" : "#c62828" }}>{msg.text}</p>}

      {sup && flight.status === "OPEN" && <PassengerListImport flightId={flightId} onImported={onChanged} />}

      {sup && flight.status !== "DEPARTED" && (
        <EquipmentPanel flightId={flightId} currentType={flight.aircraft_type} onApplied={onChanged} onReprint={reprint} />
      )}

      {sup && <HostPanel flightId={flightId} />}

      <section style={{ marginTop: 32, borderTop: "1px solid #cfd8dc", paddingTop: 16 }}>
        <h2>Messages émis</h2>
        <select value={mtype} onChange={(e) => setMtype(e.target.value)} style={{ padding: 6 }} aria-label="Type de message">
          <option value="">Tous</option>{["LDM", "PSM", "PTM", "BSM"].map((t) => <option key={t}>{t}</option>)}
        </select>
        <div style={{ display: "grid", gap: 8, marginTop: 8 }}>
          {messages.length === 0 && <p style={{ color: "#777" }}>Aucun message.</p>}
          {messages.slice(0, 20).map((m, i) => (
            <details key={i} open={i < 3}>
              <summary style={{ fontSize: 14 }}><b>{m.type}</b>{m.action ? ` ${m.action}` : ""}{m.final ? " · final" : ""}
                <span style={{ color: "#777" }}> · {m.created_at?.slice(11, 19) ?? ""}</span></summary>
              <pre style={{ background: "#f5f5f5", padding: 8, margin: "4px 0", fontSize: 12 }}>{m.telex ?? m.body}</pre>
            </details>
          ))}
        </div>
      </section>

      {sup && (
        <section style={{ marginTop: 32, borderTop: "1px solid #cfd8dc", paddingTop: 16 }}>
          <h2>Journal des actions</h2>
          <table style={{ width: "100%", fontSize: 13, borderCollapse: "collapse" }}>
            <thead><tr style={{ textAlign: "left", borderBottom: "1px solid #cfd8dc" }}><th>Heure</th><th>Agent</th><th>Action</th><th>Passager</th><th>Détails</th></tr></thead>
            <tbody>
              {log.map((a, i) => (
                <tr key={i} style={{ borderBottom: "1px solid #eceff1" }}>
                  <td>{a.at.slice(11, 19)}</td><td>{a.agent_id}</td><td>{ACTIONS[a.action] ?? a.action}</td>
                  <td>{(() => { const p = pax.find((x) => x.pax_id === a.pax_id); return p ? `${p.last_name}/${p.first_name}` : a.pax_id ?? ""; })()}</td>
                  <td style={{ color: "#555" }}>{a.details ? Object.entries(a.details).filter(([, v]) => v !== null && v !== false && !(Array.isArray(v) && !v.length))
                    .map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ") : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
