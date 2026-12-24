import { useEffect, useState } from "react";
import { api, type AircraftType, type EquipmentReport } from "../services/api";

const ACTION: Record<string, { text: string; color: string }> = {
  KEPT: { text: "Conservé", color: "#2e7d32" },
  MOVED: { text: "Déplacé", color: "#e65100" },
  UNASSIGNED: { text: "À replacer", color: "#c62828" },
};

interface Props {
  flightId: string; currentType: string;
  onApplied: () => void;                              // recharger les infos du vol
  onReprint: (paxId: string, name: string) => void;   // nouvelle carte pour un passager déplacé
  onPick?: (paxId: string) => void;                    // sélectionner un passager à replacer
}

export default function EquipmentPanel({ flightId, currentType, onApplied, onReprint, onPick }: Props) {
  const [types, setTypes] = useState<AircraftType[]>([]);
  const [target, setTarget] = useState("");
  const [report, setReport] = useState<EquipmentReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { api.aircraftTypes().then(setTypes).catch(() => setTypes([])); }, []);

  const run = async (apply: boolean) => {
    if (!target) return;
    if (apply && !window.confirm(`Passer le vol de ${currentType} à ${target} ? Les passagers déplacés devront recevoir une nouvelle carte.`)) return;
    setBusy(true); setError(null);
    try {
      const r = await api.equipmentChange(flightId, target, apply);
      setReport(r);  // le rapport appliqué reste affiché (réimpressions, passagers à replacer)
      if (apply) { setTarget(""); onApplied(); }
    } catch (e) { setError((e as Error).message); setReport(null); }
    finally { setBusy(false); }
  };

  const seatsTxt = (t: AircraftType) => Object.entries(t.seats).map(([c, n]) => `${n} ${c}`).join(" / ");

  return (
    <section style={{ marginTop: 32, borderTop: "1px solid #cfd8dc", paddingTop: 16 }}>
      <h2>Changement d'appareil</h2>
      <p style={{ fontSize: 13, color: "#555" }}>
        Appareil actuel : <b>{currentType}</b>. Simulez d'abord : rien n'est modifié tant que vous n'appliquez pas.
      </p>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <select value={target} onChange={(e) => { setTarget(e.target.value); setReport(null); }} style={{ padding: 6 }}>
          <option value="">— Nouvel appareil —</option>
          {types.filter((t) => t.code !== currentType).map((t) => (
            <option key={t.code} value={t.code}>{t.code} · {t.label} · {seatsTxt(t)}</option>
          ))}
        </select>
        <button onClick={() => run(false)} disabled={!target || busy}>Simuler</button>
        <button onClick={() => run(true)} disabled={!target || busy || !report || report.applied || report.to_type !== target}
                title={!report ? "Simulez d'abord" : undefined}>Appliquer</button>
      </div>
      {error && <p role="alert" style={{ color: "#c62828" }}>{error}</p>}
      {report && (
        <div style={{ marginTop: 12 }}>
          <p style={{ fontWeight: 600, color: report.applied ? "#2e7d32" : "#37474f" }}>
            {report.applied ? `Appliqué${report.host_confirmed ? " et confirmé par l'hôte (Sabre)" : ""} : le vol est maintenant en ${report.to_type}.` : `Simulation ${report.from_type} → ${report.to_type} (rien n'est encore modifié).`}
            {" "}{report.summary.kept} conservé(s), {report.summary.moved} déplacé(s), {report.summary.unassigned} à replacer.
          </p>
          {report.changes.length === 0 ? <p style={{ fontSize: 13 }}>Aucun passager placé : rien à réaffecter.</p> : (
            <table style={{ borderCollapse: "collapse", fontSize: 13, width: "100%" }}>
              <thead><tr style={{ textAlign: "left", borderBottom: "1px solid #cfd8dc" }}>
                <th>Passager</th><th>Cabine</th><th>Ancien</th><th>Nouveau</th><th>Résultat</th><th>Motif</th><th /></tr></thead>
              <tbody>
                {report.changes.map((c) => (
                  <tr key={c.pax_id} style={{ borderBottom: "1px solid #eceff1" }}>
                    <td>{c.name}</td><td>{c.cabin}</td><td>{c.old_seat}</td><td><b>{c.new_seat ?? "—"}</b></td>
                    <td style={{ color: ACTION[c.action].color, fontWeight: 600 }}>{ACTION[c.action].text}</td>
                    <td style={{ color: "#555" }}>{c.reason}</td>
                    <td>
                      {report.applied && c.action === "MOVED" && <button onClick={() => onReprint(c.pax_id, c.name)}>Réimprimer</button>}
                      {report.applied && c.action === "UNASSIGNED" && (onPick
                        ? <button onClick={() => onPick(c.pax_id)}>Replacer</button>
                        : <span style={{ fontSize: 12, color: "#555" }}>à replacer au guichet</span>)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </section>
  );
}
