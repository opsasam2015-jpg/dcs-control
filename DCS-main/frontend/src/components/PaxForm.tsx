import { useEffect, useState } from "react";
import { api, type Passenger } from "../services/api";
import type { MrzData } from "../hooks/useCuppsBridge";

interface Props {
  flightId: string; mrz: MrzData | null; onSelect: (p: Passenger) => void;
  /** Change après chaque acceptation : relance la recherche pour afficher les statuts à jour. */
  refreshKey?: number;
}

export default function PaxForm({ flightId, mrz, onSelect, refreshKey = 0 }: Props) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<Passenger[]>([]);

  // Un scan MRZ pré-remplit la recherche par nom
  useEffect(() => { if (mrz) setQ(mrz.last_name); }, [mrz]);

  useEffect(() => {
    const t = setTimeout(() => { api.passengers(flightId, q).then(setResults).catch(() => setResults([])); }, 200);
    return () => clearTimeout(t);
  }, [q, flightId, refreshKey]);

  return (
    <div>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Nom, PNR ou n° e-ticket"
             style={{ width: "100%", padding: 8, boxSizing: "border-box" }} />
      <ul style={{ listStyle: "none", padding: 0 }}>
        {results.map((p) => (
          <li key={p.pax_id}>
            <button onClick={() => onSelect(p)} style={{ width: "100%", textAlign: "left", padding: 8, marginTop: 4 }}>
              <b>{p.last_name}/{p.first_name}</b> · {p.pnr} · {p.acceptance_status}{p.seat ? ` · ${p.seat}` : ""}
            </button>
          </li>
        ))}
        {results.length === 0 && <li style={{ color: "#777", padding: 8 }}>Aucun passager</li>}
      </ul>
    </div>
  );
}
