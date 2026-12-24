import { useCallback, useEffect, useState } from "react";
import CheckinView from "./components/CheckinView";
import DashboardView from "./components/DashboardView";
import FlightView from "./components/FlightView";
import GateView from "./components/GateView";
import Login from "./components/Login";
import { CUPPS_SIMULATED, useCuppsBridge, type MrzData } from "./hooks/useCuppsBridge";
import { api, session, type Agent, type FlightInfo, type FlightSummary, type Role } from "./services/api";

type Tab = "vols" | "guichet" | "porte" | "vol";
const TABS: { id: Tab; label: string; roles: Role[] }[] = [
  { id: "vols", label: "Vols", roles: ["SUPERVISOR"] },
  { id: "guichet", label: "Guichet", roles: ["CHECKIN", "GATE", "SUPERVISOR"] },
  { id: "porte", label: "Porte", roles: ["GATE", "SUPERVISOR"] },
  { id: "vol", label: "Vol", roles: ["CHECKIN", "GATE", "SUPERVISOR"] },
];
const DEFAULT_TAB: Record<Role, Tab> = { CHECKIN: "guichet", GATE: "porte", SUPERVISOR: "vols" };
const today = () => new Date().toISOString().slice(0, 10);

/** État de navigation dans l'adresse : #/<onglet>?d=<date>&f=<vol> (un rechargement retombe au même endroit). */
function readHash(): { tab?: string; d?: string; f?: string } {
  const [path, query] = location.hash.slice(2).split("?");
  const q = new URLSearchParams(query ?? "");
  return { tab: path || undefined, d: q.get("d") ?? undefined, f: q.get("f") ?? undefined };
}

export default function App() {
  const [agent, setAgent] = useState<Agent | null>(null);
  const [checking, setChecking] = useState(!!session.token());

  const logout = useCallback(() => { session.set(null); setAgent(null); }, []);
  useEffect(() => { session.onUnauthorized(logout); }, [logout]);
  useEffect(() => {   // jeton conservé dans l'onglet : on vérifie qu'il est encore valide
    if (!session.token()) return;
    api.me().then(setAgent).catch(() => session.set(null)).finally(() => setChecking(false));
  }, []);

  if (checking) return null;
  if (!agent) return <Login onLogged={(t, a) => { session.set(t); setAgent(a); }} />;
  return <Workspace agent={agent} onLogout={logout} />;
}

function Workspace({ agent, onLogout }: { agent: Agent; onLogout: () => void }) {
  const tabs = TABS.filter((t) => t.roles.includes(agent.role));
  const initial = readHash();
  const [tab, setTab] = useState<Tab>(() =>
    tabs.some((t) => t.id === initial.tab) ? (initial.tab as Tab) : DEFAULT_TAB[agent.role]);
  const [dates, setDates] = useState<string[]>([]);
  const [date, setDate] = useState<string>(initial.d ?? "");
  const [flights, setFlights] = useState<FlightSummary[]>([]);
  const [flightId, setFlightId] = useState<string>(initial.f ?? "");

  // dates disponibles ; par défaut aujourd'hui, sinon la prochaine date avec des vols, sinon la dernière
  const loadDates = useCallback(() => api.flightDates().then((ds) => {
    setDates(ds);
    setDate((cur) => cur || (ds.includes(today()) ? today() : ds.find((d) => d > today()) ?? ds[ds.length - 1] ?? today()));
  }).catch(() => {}), []);
  useEffect(() => { loadDates(); }, [loadDates]);

  const loadFlights = useCallback(() => {
    if (!date) return;
    api.flights(date).then((fs) => {
      setFlights(fs);
      setFlightId((cur) => fs.some((f) => f.id === cur) ? cur : (fs.find((f) => f.status !== "DEPARTED") ?? fs[0])?.id ?? "");
    }).catch(() => setFlights([]));
  }, [date]);
  useEffect(() => { loadFlights(); }, [loadFlights]);

  useEffect(() => {
    history.replaceState(null, "", `#/${tab}?d=${date}${flightId ? `&f=${encodeURIComponent(flightId)}` : ""}`);
  }, [tab, date, flightId]);

  const [flight, setFlight] = useState<FlightInfo | null>(null);
  const loadFlight = useCallback(() => {
    if (!flightId) { setFlight(null); return; }
    api.flight(flightId).then(setFlight).catch(() => setFlight(null));
  }, [flightId]);
  useEffect(() => { setFlight(null); loadFlight(); const t = window.setInterval(loadFlight, 5000); return () => clearInterval(t); }, [loadFlight]);

  const [mrz, setMrz] = useState<MrzData | null>(null);
  const [scan, setScan] = useState<{ data: string; n: number } | null>(null);
  const [printError, setPrintError] = useState<string | null>(null);
  const { connected, print } = useCuppsBridge({
    onMrz: setMrz,
    onBcbp: (data) => setScan((s) => ({ data, n: (s?.n ?? 0) + 1 })),
    onPrintError: (e) => setPrintError(`${e.kind === "BTP" ? "Étiquette bagage" : "Carte d'embarquement"} non imprimée : ${e.error}. `
      + "Réglez l'imprimante puis réimprimez."),
  });
  useEffect(() => { setMrz(null); }, [flightId]);  // un passeport scanné vaut pour le vol en cours

  const dateOptions = [...new Set([...dates, today(), date].filter(Boolean))].sort();
  const sel = { padding: 6, fontSize: 14 };

  return (
    <div style={{ fontFamily: "system-ui, sans-serif", maxWidth: 1040, margin: "16px auto", padding: "0 16px" }}>
      <header style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", flexWrap: "wrap", gap: 8 }}>
        <h1 style={{ margin: 0 }}>{tab === "vols" ? "Vols du jour" : flight ? `${flight.flight_number} ${flight.origin}→${flight.destination}` : "Aucun vol"}
          {tab !== "vols" && flight && <span style={{ fontSize: 18, fontWeight: 400, color: "#546e7a" }}> · {flight.aircraft_type} · {flight.departure_date}{flight.std ? ` ${flight.std} UTC` : ""}</span>}</h1>
        <div style={{ fontSize: 14 }}>
          <b>{agent.id}</b> · {agent.role_label} · <button onClick={onLogout}>Déconnexion</button>
        </div>
      </header>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", margin: "8px 0" }}>
        <select value={date} onChange={(e) => setDate(e.target.value)} style={sel} aria-label="Date">
          {dateOptions.map((d) => <option key={d} value={d}>{d}{d === today() ? " (aujourd'hui)" : ""}</option>)}
        </select>
        {tab !== "vols" && (
          <select value={flightId} onChange={(e) => setFlightId(e.target.value)} style={sel} aria-label="Vol" disabled={!flights.length}>
            {!flights.length && <option value="">Aucun vol ce jour-là</option>}
            {flights.map((f) => <option key={f.id} value={f.id}>{f.std ?? "--:--"} · {f.flight_number} {f.origin}→{f.destination} · {f.status === "OPEN" ? "ouvert" : f.status === "CLOSED" ? "fermé" : "parti"}</option>)}
          </select>
        )}
      </div>
      <p style={{ fontSize: 13, margin: "6px 0 12px" }}>
        Pont CUPPS : {connected ? "🟢 connecté" : "🔴 déconnecté"}
        {CUPPS_SIMULATED && <> · <a href="/cupps-sim/" target="_blank" rel="noreferrer">ouvrir le simulateur (passeports, cartes, étiquettes, lecteur porte)</a></>}
      </p>
      {printError && (
        <p role="alert" style={{ background: "#ffebee", border: "1px solid #e57373", padding: 8, borderRadius: 6 }}>
          🖨 {printError} <button onClick={() => setPrintError(null)} style={{ fontSize: 12 }}>OK</button>
        </p>
      )}
      <nav role="tablist" style={{ display: "flex", gap: 4, borderBottom: "2px solid #cfd8dc", marginBottom: 16 }}>
        {tabs.map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} onClick={() => setTab(t.id)} style={{
            padding: "8px 18px", border: "none", borderBottom: tab === t.id ? "3px solid #1565c0" : "3px solid transparent",
            background: "none", fontWeight: tab === t.id ? 700 : 400, fontSize: 15, cursor: "pointer", marginBottom: -2,
          }}>{t.label}</button>
        ))}
      </nav>
      {tab === "vols" && date && (
        <DashboardView date={date} onOpen={(id) => { setFlightId(id); setTab("vol"); }}
          onCreated={(f) => { loadDates(); if (f.departure_date !== date) setDate(f.departure_date); else loadFlights(); setFlightId(f.id); }} />
      )}
      {tab !== "vols" && !flightId && <p style={{ color: "#777" }}>Aucun vol le {date || "…"} : choisissez une autre date.</p>}
      {tab !== "vols" && flightId && !flight && <p>Chargement du vol…</p>}
      {tab !== "vols" && flight && (
        <>
          {tab === "guichet" && <CheckinView key={flight._id} flightId={flight._id} flight={flight} role={agent.role} mrz={mrz} setMrz={setMrz}
                                             connected={connected} print={print} />}
          {tab === "porte" && <GateView key={flight._id} flightId={flight._id} flight={flight} role={agent.role} scan={scan} />}
          {tab === "vol" && <FlightView key={flight._id} flightId={flight._id} flight={flight} role={agent.role}
                                        onChanged={() => { loadFlight(); loadFlights(); }} print={print} />}
        </>
      )}
    </div>
  );
}
