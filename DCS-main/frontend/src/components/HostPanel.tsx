import { useCallback, useEffect, useState } from "react";
import { api, type HostExchange, type OutboxItem } from "../services/api";

const OPS: Record<string, string> = { CHECKIN: "Acceptation", CANCEL: "Annulation", EQUIPMENT: "Changement d'appareil" };
const ST: Record<string, { label: string; color: string }> = {
  PENDING: { label: "en attente de reprise", color: "#e65100" }, RUNNING: { label: "en cours", color: "#1565c0" },
  FAILED: { label: "ABANDONNÉE après plusieurs essais", color: "#b71c1c" }, DONE: { label: "faite", color: "#2e7d32" },
};

/** Lien avec l'hôte (Sabre) pour un vol : opérations en reprise automatique et derniers échanges. */
export default function HostPanel({ flightId }: { flightId: string }) {
  const [outbox, setOutbox] = useState<OutboxItem[]>([]);
  const [log, setLog] = useState<HostExchange[]>([]);
  const [msg, setMsg] = useState<string | null>(null);

  const load = useCallback(() => {
    api.hostOutbox(flightId).then(setOutbox).catch(() => {});
    api.hostExchanges(flightId).then(setLog).catch(() => {});
  }, [flightId]);
  useEffect(() => { load(); const t = window.setInterval(load, 15000); return () => clearInterval(t); }, [load]);

  const retry = async (id: string) => {
    try { await api.hostRetry(id); setMsg("Relance programmée (dans les 30 secondes)."); load(); }
    catch (e) { setMsg((e as Error).message); }
  };

  return (
    <section style={{ marginTop: 32, borderTop: "1px solid #cfd8dc", paddingTop: 16 }}>
      <h2>Échanges avec l'hôte (Sabre)</h2>
      {outbox.length === 0
        ? <p style={{ color: "#2e7d32", fontSize: 14 }}>Aucune opération en attente : DCS et hôte sont alignés.</p>
        : (
          <div role="alert" style={{ background: "#fff3e0", padding: 10, borderRadius: 6, fontSize: 14 }}>
            <b>{outbox.length} opération(s) à rejouer vers l'hôte</b> (reprise automatique avec délais croissants)
            <ul style={{ margin: "6px 0", paddingLeft: 18 }}>
              {outbox.map((o) => (
                <li key={o._id} style={{ marginBottom: 4 }}>
                  {OPS[o.op] ?? o.op} — <span style={{ color: ST[o.status]?.color }}>{ST[o.status]?.label ?? o.status}</span>
                  {" "}· {o.attempts} essai(s){o.status === "PENDING" ? ` · prochain à ${o.next_at.slice(11, 16)} UTC` : ""}
                  <div style={{ fontSize: 12, color: "#555" }}>{o.reason}{o.last_error ? ` · dernière erreur : ${o.last_error}` : ""}</div>
                  {(o.status === "FAILED" || o.status === "PENDING") && <button onClick={() => retry(o._id)} style={{ fontSize: 12 }}>Relancer maintenant</button>}
                </li>
              ))}
            </ul>
          </div>
        )}
      {msg && <p style={{ fontSize: 13 }}>{msg}</p>}
      <details style={{ marginTop: 8 }}>
        <summary style={{ fontSize: 14 }}>Derniers échanges ({log.length})</summary>
        <table style={{ width: "100%", fontSize: 13, borderCollapse: "collapse", marginTop: 6 }}>
          <tbody>
            {log.map((x, i) => (
              <tr key={i} style={{ borderBottom: "1px solid #eceff1" }}>
                <td>{x.at.slice(11, 19)}</td><td>{OPS[x.op] ?? x.op}</td><td>{x.pax_id ?? ""}</td>
                <td style={{ color: x.ok ? "#2e7d32" : "#c62828" }}>{x.ok ? `OK${x.seq_number ? ` · séq. ${x.seq_number}` : ""}` : `Refus : ${x.error}`}</td>
                <td style={{ color: "#777", textAlign: "right" }}>{x.duration_ms} ms</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </section>
  );
}
