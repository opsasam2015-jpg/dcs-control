import { useState } from "react";
import { api, type ListReport } from "../services/api";

/** Import d'une PNL (liste complète) ou d'une ADL (modifications) : vérification d'abord, puis application. */
export default function PassengerListImport({ flightId, onImported }: { flightId: string; onImported: () => void }) {
  const [text, setText] = useState("");
  const [report, setReport] = useState<ListReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const run = async (dry: boolean) => {
    setBusy(true); setError(null);
    try {
      const r = await api.importList(flightId, text, dry);
      setReport(r);
      if (!dry) { onImported(); setText(""); }
    } catch (e) { setError((e as Error).message); setReport(null); }
    finally { setBusy(false); }
  };

  const List = ({ title, items, color }: { title: string; items: string[]; color: string }) =>
    items.length ? <div style={{ marginTop: 6 }}><b style={{ color }}>{title} ({items.length})</b>
      <ul style={{ margin: "2px 0", paddingLeft: 18 }}>{items.map((x, i) => <li key={i}>{x}</li>)}</ul></div> : null;

  return (
    <section style={{ marginTop: 32, borderTop: "1px solid #cfd8dc", paddingTop: 16 }}>
      <h2>Liste passagers (PNL / ADL)</h2>
      <p style={{ fontSize: 13, color: "#555", marginTop: 0 }}>
        Collez la PNL (liste complète) ou une ADL (ajouts, suppressions, modifications) reçue de la réservation.
        Vérifiez d'abord : rien n'est modifié tant que vous n'importez pas. Un passager déjà accepté n'est jamais supprimé.
      </p>
      <textarea value={text} onChange={(e) => { setText(e.target.value); setReport(null); }} rows={8} aria-label="Texte PNL ou ADL"
                placeholder={"PNL\nAA123/11DEC DFW PART1\n-JFK002Y\n1DUPONT/JEANMR .L/XYZ789\n…\nENDPNL"}
                style={{ width: "100%", fontFamily: "monospace", fontSize: 13, boxSizing: "border-box" }} />
      <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
        <button onClick={() => run(true)} disabled={busy || text.trim().length < 10}>Vérifier</button>
        <button onClick={() => run(false)} disabled={busy || !report || !report.dry_run}
                title={!report ? "Vérifiez d'abord" : undefined}>Importer</button>
      </div>
      {error && <p role="alert" style={{ color: "#c62828" }}>{error}</p>}
      {report && (
        <div style={{ marginTop: 10, fontSize: 14, background: report.dry_run ? "#f5f5f5" : "#e8f5e9", padding: 10, borderRadius: 6 }}>
          <b>{report.dry_run ? `Vérification ${report.kind} (rien n'est encore modifié)` : `${report.kind} importée`}</b>
          {" "}· {report.total} passager(s) sur le vol après import.
          <List title="Ajoutés" items={report.added} color="#2e7d32" />
          <List title="Supprimés" items={report.removed} color="#c62828" />
          <List title="Modifiés" items={report.updated} color="#1565c0" />
          <List title="À vérifier" items={report.warnings} color="#e65100" />
          <List title="Lignes ignorées" items={report.errors} color="#b71c1c" />
        </div>
      )}
    </section>
  );
}
