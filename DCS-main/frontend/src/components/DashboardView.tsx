import { useCallback, useEffect, useState } from "react";
import { api, type AircraftType, type Dashboard, type FlightSummary } from "../services/api";

interface Props {
  date: string;
  onOpen: (flightId: string) => void;      // ouvrir un vol (onglet Vol)
  onCreated: (flight: FlightSummary) => void;
}

const STATUS: Record<string, string> = { OPEN: "Ouvert", CLOSED: "Fermé", DEPARTED: "Parti" };
const LEVEL: Record<string, { bg: string; fg: string }> = {
  error: { bg: "#ffebee", fg: "#b71c1c" }, warning: { bg: "#fff3e0", fg: "#e65100" }, info: { bg: "#e3f2fd", fg: "#0d47a1" },
};

function countdown(min: number | null, status: string) {
  if (min === null || status === "DEPARTED") return "";
  if (min < 0) return `dépassé de ${-min} min`;
  return min < 120 ? `dans ${min} min` : `dans ${Math.floor(min / 60)} h ${String(min % 60).padStart(2, "0")}`;
}

export default function DashboardView({ date, onOpen, onCreated }: Props) {
  const [data, setData] = useState<Dashboard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showNew, setShowNew] = useState(false);

  const load = useCallback(() => {
    api.dashboard(date).then((d) => { setData(d); setError(null); }).catch((e) => setError((e as Error).message));
  }, [date]);
  useEffect(() => { load(); const t = window.setInterval(load, 10000); return () => clearInterval(t); }, [load]);

  const t = data?.totals;
  return (
    <div>
      {t && (
        <div style={{ display: "flex", gap: 24, flexWrap: "wrap", marginBottom: 12 }}>
          {[["Vols", t.flights], ["Réservés", t.booked], ["Acceptés", t.accepted], ["À bord", t.boarded], ["Bagages", t.bags]].map(([k, v]) => (
            <div key={k as string}><div style={{ fontSize: 26, fontWeight: 700 }}>{v}</div><div style={{ fontSize: 12, color: "#546e7a" }}>{k}</div></div>
          ))}
          <div><div style={{ fontSize: 26, fontWeight: 700, color: t.alerts ? "#c62828" : "#2e7d32" }}>{t.alerts}</div>
            <div style={{ fontSize: 12, color: "#546e7a" }}>alertes critiques</div></div>
        </div>
      )}
      {error && <p role="alert" style={{ color: "#c62828" }}>{error}</p>}
      {data && data.flights.length === 0 && <p style={{ color: "#777" }}>Aucun vol ce jour-là.</p>}
      {data && data.flights.length > 0 && (
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 14 }}>
          <thead>
            <tr style={{ textAlign: "left", borderBottom: "2px solid #cfd8dc" }}>
              <th>Vol</th><th>Départ (UTC)</th><th>Appareil</th><th>Statut</th><th>Remplissage <span style={{ fontWeight: 400, fontSize: 11, color: "#777" }}>(clair : réservés, foncé : acceptés)</span></th>
              <th style={{ textAlign: "right" }}>Acceptés</th><th style={{ textAlign: "right" }}>À bord</th>
              <th style={{ textAlign: "right" }}>Bagages</th><th>Alertes</th>
            </tr>
          </thead>
          <tbody>
            {data.flights.map((f) => (
              <tr key={f.id} onClick={() => onOpen(f.id)} style={{ borderBottom: "1px solid #eceff1", cursor: "pointer", verticalAlign: "top" }}
                  title="Ouvrir ce vol">
                <td style={{ padding: "6px 4px" }}><b>{f.flight_number}</b><div style={{ fontSize: 12, color: "#777" }}>{f.origin}→{f.destination}</div></td>
                <td>{f.std ?? "—"}<div style={{ fontSize: 12, color: f.minutes_to_departure !== null && f.minutes_to_departure < 30 && f.status !== "DEPARTED" ? "#c62828" : "#777" }}>
                  {countdown(f.minutes_to_departure, f.status)}</div></td>
                <td>{f.aircraft_type}</td>
                <td>{STATUS[f.status] ?? f.status}</td>
                <td style={{ minWidth: 120 }}>
                  <div style={{ position: "relative", height: 8, background: "#eceff1", borderRadius: 4, marginTop: 6 }}
                       title={`Réservés : ${f.booked} · acceptés : ${f.accepted} · sièges : ${f.seats}`}>
                    <div style={{ position: "absolute", inset: 0, width: `${Math.min(f.seats ? (100 * f.booked) / f.seats : 0, 100)}%`, background: "#bbdefb", borderRadius: 4 }} />
                    <div style={{ position: "absolute", inset: 0, width: `${Math.min(f.load_factor, 100)}%`, background: "#1e88e5", borderRadius: 4 }} />
                  </div>
                  <div style={{ fontSize: 12, color: "#777" }}>{f.accepted} acceptés · {f.booked} réservés / {f.seats} sièges</div>
                </td>
                <td style={{ textAlign: "right" }}>{f.accepted}</td>
                <td style={{ textAlign: "right" }}>{f.boarded}</td>
                <td style={{ textAlign: "right" }}>{f.bags}</td>
                <td>{f.alerts.map((a, i) => (
                  <div key={i} style={{ background: LEVEL[a.level].bg, color: LEVEL[a.level].fg, fontSize: 12, padding: "2px 6px", borderRadius: 4, marginBottom: 2 }}>{a.text}</div>
                ))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p style={{ fontSize: 12, color: "#777" }}>Mise à jour toutes les 10 s{data ? ` · ${data.generated_at.slice(11, 19)} UTC` : ""}. Cliquez sur un vol pour l'ouvrir.</p>

      <section style={{ marginTop: 24, borderTop: "1px solid #cfd8dc", paddingTop: 12 }}>
        {!showNew ? <button onClick={() => setShowNew(true)}>+ Nouveau vol</button>
          : <NewFlightForm date={date} onCancel={() => setShowNew(false)} onCreated={(f) => { setShowNew(false); load(); onCreated(f); }} />}
      </section>
    </div>
  );
}

function NewFlightForm({ date, onCancel, onCreated }: { date: string; onCancel: () => void; onCreated: (f: FlightSummary) => void }) {
  const [types, setTypes] = useState<AircraftType[]>([]);
  const [form, setForm] = useState({ flight_number: "", departure_date: date, std: "", origin: "", destination: "", aircraft_type: "" });
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { api.aircraftTypes().then((t) => { setTypes(t); setForm((f) => ({ ...f, aircraft_type: f.aircraft_type || t[0]?.code || "" })); }); }, []);
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm({ ...form, [k]: k === "departure_date" || k === "std" ? e.target.value : e.target.value.toUpperCase() });

  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setError(null);
    try { onCreated(await api.createFlight(form)); } catch (err) { setError((err as Error).message); }
  };
  const field = { padding: 6, width: 110 };
  return (
    <form onSubmit={submit}>
      <h3 style={{ marginTop: 0 }}>Nouveau vol</h3>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "flex-end" }}>
        <label>Vol<br /><input value={form.flight_number} onChange={set("flight_number")} placeholder="AA123" style={field} required /></label>
        <label>Date<br /><input type="date" value={form.departure_date} onChange={set("departure_date")} style={{ ...field, width: 150 }} required /></label>
        <label>Départ UTC<br /><input type="time" value={form.std} onChange={set("std")} style={field} required /></label>
        <label>De<br /><input value={form.origin} onChange={set("origin")} placeholder="DFW" maxLength={3} style={{ ...field, width: 70 }} required /></label>
        <label>Vers<br /><input value={form.destination} onChange={set("destination")} placeholder="JFK" maxLength={3} style={{ ...field, width: 70 }} required /></label>
        <label>Appareil<br /><select value={form.aircraft_type} onChange={set("aircraft_type")} style={{ padding: 6 }}>
          {types.map((t) => <option key={t.code} value={t.code}>{t.code} · {t.label}</option>)}</select></label>
        <button type="submit">Créer</button><button type="button" onClick={onCancel}>Annuler</button>
      </div>
      {error && <p role="alert" style={{ color: "#c62828" }}>{error}</p>}
      <p style={{ fontSize: 12, color: "#777" }}>Le vol est créé vide : importez ensuite sa liste passagers (PNL) depuis l'onglet Vol.</p>
    </form>
  );
}
