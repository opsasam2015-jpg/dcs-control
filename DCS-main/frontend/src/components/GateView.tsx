import { useCallback, useEffect, useRef, useState } from "react";
import { api, type FlightInfo, type GatePax, type GateStatus, type Role } from "../services/api";

interface Props {
  flightId: string; flight: FlightInfo; role: Role;
  /** Dernière carte lue par le lecteur de la porte (pont CUPPS) ; n change à chaque lecture. */
  scan: { data: string; n: number } | null;
}

type Result = { ok: boolean; title: string; detail: string };

export default function GateView({ flightId, flight, role, scan }: Props) {
  const [gate, setGate] = useState<GateStatus | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [manual, setManual] = useState("");
  const [busy, setBusy] = useState(false);
  const lastScan = useRef(scan?.n ?? 0);  // ignorer une lecture faite avant l'ouverture de l'écran
  const canBoard = (role === "GATE" || role === "SUPERVISOR") && flight.status !== "DEPARTED";

  const load = useCallback(() => { api.gate(flightId).then(setGate).catch(() => {}); }, [flightId]);
  useEffect(() => { load(); const t = window.setInterval(load, 3000); return () => clearInterval(t); }, [load]);

  const board = useCallback(async (body: { bcbp?: string; pax_id?: string }) => {
    if (!canBoard) { setResult({ ok: false, title: "Action non autorisée", detail: "Embarquement réservé aux agents porte et superviseurs." }); return; }
    setBusy(true);
    try {
      const r = await api.board(flightId, body);
      setGate(r.gate);
      setResult({ ok: true, title: `✓ ${r.passenger.name} · ${r.passenger.seat}`,
        detail: `Embarqué${r.passenger.bags ? ` · ${r.passenger.bags} bagage(s)` : ""}${r.passenger.ssr.length ? ` · ${r.passenger.ssr.join(" ")}` : ""}`
          + (r.warnings.length ? ` · ⚠ ${r.warnings.join(", ")}` : "") });
    } catch (e) {
      setResult({ ok: false, title: "✗ Refusé", detail: (e as Error).message });
    } finally { setBusy(false); }
  }, [flightId, canBoard]);

  useEffect(() => {
    if (scan && scan.n > lastScan.current) { lastScan.current = scan.n; board({ bcbp: scan.data }); }
  }, [scan, board]);

  const deboard = async (p: GatePax) => {
    if (!window.confirm(`Débarquer ${p.name} (${p.seat}) ? Ses bagages devront être déchargés s'il ne voyage pas.`)) return;
    try {
      const r = await api.deboard(flightId, p.pax_id); setGate(r.gate);
      setResult({ ok: true, title: `${p.name} débarqué`, detail: "Repassé au statut accepté (CKIN)." });
    } catch (e) { setResult({ ok: false, title: "✗ Débarquement impossible", detail: (e as Error).message }); }
  };

  const pct = gate && gate.accepted ? Math.round((100 * gate.boarded) / gate.accepted) : 0;
  return (
    <div>
      <div style={{ display: "flex", gap: 24, alignItems: "center", flexWrap: "wrap" }}>
        <div style={{ fontSize: 32, fontWeight: 700 }}>{gate?.boarded ?? 0} / {gate?.accepted ?? 0}</div>
        <div style={{ flex: 1, minWidth: 200 }}>
          <div style={{ fontSize: 13, color: "#546e7a" }}>passagers embarqués / acceptés</div>
          <div style={{ height: 10, background: "#eceff1", borderRadius: 5, marginTop: 4 }}>
            <div style={{ width: `${pct}%`, height: "100%", background: "#43a047", borderRadius: 5, transition: "width .3s" }} />
          </div>
        </div>
      </div>

      <div aria-live="assertive" role="status" style={{
        marginTop: 16, padding: 16, borderRadius: 8, minHeight: 56,
        background: result ? (result.ok ? "#e8f5e9" : "#ffebee") : "#f5f5f5",
        border: `2px solid ${result ? (result.ok ? "#43a047" : "#e53935") : "#e0e0e0"}`,
      }}>
        {result ? <><div style={{ fontSize: 24, fontWeight: 700 }}>{result.title}</div><div>{result.detail}</div></>
          : <div style={{ color: "#777" }}>En attente d'une carte : scannez-la (lecteur de la porte) ou saisissez-la ci-dessous.</div>}
      </div>

      {canBoard && (
        <form onSubmit={(e) => { e.preventDefault(); if (manual.trim()) { board({ bcbp: manual }); setManual(""); } }}
              style={{ display: "flex", gap: 6, marginTop: 12 }}>
          <input value={manual} onChange={(e) => setManual(e.target.value)} placeholder="Code-barres de la carte (lecteur clavier)"
                 aria-label="Code-barres BCBP" style={{ flex: 1, padding: 8, fontFamily: "monospace" }} />
          <button type="submit" disabled={busy || !manual.trim()}>Valider</button>
        </form>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 24, marginTop: 20 }}>
        <section>
          <h3>Manquants ({gate?.missing.length ?? 0})</h3>
          {gate?.missing.length === 0 && <p style={{ color: "#777" }}>Aucun : tous les passagers acceptés sont à bord.</p>}
          <table style={{ width: "100%", fontSize: 14, borderCollapse: "collapse" }}>
            <tbody>
              {gate?.missing.map((p) => (
                <tr key={p.pax_id} style={{ borderBottom: "1px solid #eceff1" }}>
                  <td><b>{p.name}</b><div style={{ fontSize: 12, color: "#777" }}>{p.pnr}{p.bags ? ` · ${p.bags} bagage(s) en soute` : ""}</div></td>
                  <td>{p.seat ?? "sans siège"}</td>
                  <td style={{ textAlign: "right" }}>{canBoard && p.seat &&
                    <button onClick={() => board({ pax_id: p.pax_id })} disabled={busy} title="Si la carte est illisible">Embarquer</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <section>
          <h3>À bord ({gate?.boarded ?? 0})</h3>
          <table style={{ width: "100%", fontSize: 14, borderCollapse: "collapse" }}>
            <tbody>
              {gate?.boarded_list.map((p) => (
                <tr key={p.pax_id} style={{ borderBottom: "1px solid #eceff1" }}>
                  <td>{p.name}</td><td>{p.seat}</td><td style={{ fontSize: 12, color: "#777" }}>{p.boarded_at?.slice(11, 16)}</td>
                  <td style={{ textAlign: "right" }}>{canBoard && <button onClick={() => deboard(p)}>Débarquer</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </div>
  );
}
