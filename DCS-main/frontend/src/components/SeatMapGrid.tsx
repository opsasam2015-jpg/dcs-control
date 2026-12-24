import { useEffect, useMemo, useState } from "react";
import { session, type Seat } from "../services/api";

const COLORS: Record<string, string> = { AVAILABLE: "#e8f5e9", LOCKED: "#fff3cd", OCCUPIED: "#ffcdd2", BLOCKED: "#cfd8dc" };
const CABIN_LABEL: Record<string, string> = { J: "Cabine J – Affaires", Y: "Cabine Y – Économique" };

interface Props {
  flightId: string; selected: string | null; onSelect: (seat: string) => void;
  /** Cabine du passager sélectionné : les sièges des autres cabines sont grisés. */
  paxCabin?: string;
}

const rowOf = (id: string) => parseInt(id, 10);
const letterOf = (id: string) => id.slice(-1);

export default function SeatMapGrid({ flightId, selected, onSelect, paxCabin }: Props) {
  const [seats, setSeats] = useState<Record<string, Seat>>({});

  useEffect(() => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    let ws: WebSocket; let stop = false; let t: number;
    const connect = () => {
      ws = new WebSocket(`${proto}://${location.host}/ws/flights/${flightId}?token=${encodeURIComponent(session.token() ?? "")}`);
      ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.seat_map) setSeats(m.seat_map); };
      ws.onclose = () => { if (!stop) t = window.setTimeout(connect, 2000); };
    };
    connect();
    return () => { stop = true; clearTimeout(t); ws?.close(); };
  }, [flightId]);

  // Disposition déduite du plan reçu : fonctionne pour n'importe quel appareil
  const { rows, letters } = useMemo(() => {
    const ids = Object.keys(seats);
    return {
      rows: [...new Set(ids.map(rowOf))].sort((a, b) => a - b),
      letters: [...new Set(ids.map(letterOf))].sort(),
    };
  }, [seats]);

  let lastCabin = "";
  return (
    <div role="grid" aria-label="Plan de cabine" style={{ display: "inline-block", maxHeight: 520, overflowY: "auto", paddingRight: 8 }}>
      {rows.map((r) => {
        const rowSeats = letters.map((l) => seats[`${r}${l}`]).filter(Boolean) as Seat[];
        const first = rowSeats[0];
        const cabin = first?.cabin ?? "Y";
        const aisleAfter = first?.aisle_after ?? "C";
        const exit = rowSeats.some((s) => s.exit_row);
        const header = cabin !== lastCabin ? CABIN_LABEL[cabin] ?? `Cabine ${cabin}` : null;
        lastCabin = cabin;
        return (
          <div key={r}>
            {header && <div style={{ fontSize: 12, fontWeight: 600, margin: "8px 0 4px", color: "#37474f" }}>{header}</div>}
            <div style={{ display: "flex", gap: 3, marginBottom: 3, alignItems: "center" }}>
              <span style={{ width: 26, textAlign: "right", fontSize: 11 }}>{r}</span>
              {letters.map((l) => {
                const id = `${r}${l}`; const s = seats[id];
                const gap = l === aisleAfter ? <span style={{ width: 14 }} /> : null;
                if (!s) return <span key={l} style={{ display: "flex" }}><span style={{ width: 30 }} />{gap}</span>;
                const otherCabin = !!paxCabin && s.cabin !== paxCabin;
                const clickable = s.status === "AVAILABLE" && !otherCabin;
                return (
                  <span key={l} style={{ display: "flex" }}>
                    <button
                      disabled={!clickable} onClick={() => onSelect(id)}
                      title={`${id} – ${s.status}${s.exit_row ? " – issue de secours" : ""}${otherCabin ? ` – cabine ${s.cabin}` : ""}`}
                      style={{
                        width: 30, height: 30, borderRadius: 5, padding: 0, fontSize: 12,
                        cursor: clickable ? "pointer" : "not-allowed", opacity: otherCabin ? 0.35 : 1,
                        background: COLORS[s.status], border: selected === id ? "2px solid #1565c0" : "1px solid #90a4ae",
                      }}>{l}</button>
                    {gap}
                  </span>
                );
              })}
              {exit && <span title="Rang d'issue de secours" style={{ fontSize: 10, color: "#c62828", marginLeft: 4 }}>⇔ issue</span>}
            </div>
          </div>
        );
      })}
      <Legend />
    </div>
  );
}

function Legend() {
  return (
    <div style={{ display: "flex", gap: 10, fontSize: 11, marginTop: 8, flexWrap: "wrap" }}>
      {Object.entries(COLORS).map(([k, v]) => (
        <span key={k}><span style={{ display: "inline-block", width: 10, height: 10, background: v, border: "1px solid #90a4ae", marginRight: 4 }} />{k}</span>
      ))}
      <span style={{ color: "#c62828" }}>⇔ issue de secours</span>
    </div>
  );
}
