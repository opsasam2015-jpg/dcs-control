import { useCallback, useEffect, useState } from "react";
import CheckinView from "./components/CheckinView";
import FlightView from "./components/FlightView";
import GateView from "./components/GateView";
import Login from "./components/Login";
import { CUPPS_SIMULATED, useCuppsBridge, type MrzData } from "./hooks/useCuppsBridge";
import { api, session, type Agent, type FlightInfo, type Role } from "./services/api";

const FLIGHT_ID = "AA123_20261211_JFK";

type Tab = "guichet" | "porte" | "vol";
const TABS: { id: Tab; label: string; roles: Role[] }[] = [
  { id: "guichet", label: "Guichet", roles: ["CHECKIN", "GATE", "SUPERVISOR"] },
  { id: "porte", label: "Porte", roles: ["GATE", "SUPERVISOR"] },
  { id: "vol", label: "Vol", roles: ["CHECKIN", "GATE", "SUPERVISOR"] },
];
const DEFAULT_TAB: Record<Role, Tab> = { CHECKIN: "guichet", GATE: "porte", SUPERVISOR: "vol" };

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
  const [tab, setTab] = useState<Tab>(() => {
    const h = location.hash.slice(2) as Tab;
    return tabs.some((t) => t.id === h) ? h : DEFAULT_TAB[agent.role];
  });
  useEffect(() => { history.replaceState(null, "", `#/${tab}`); }, [tab]);

  const [flight, setFlight] = useState<FlightInfo | null>(null);
  const loadFlight = useCallback(() => { api.flight(FLIGHT_ID).then(setFlight).catch(() => setFlight(null)); }, []);
  useEffect(() => { loadFlight(); const t = window.setInterval(loadFlight, 5000); return () => clearInterval(t); }, [loadFlight]);

  const [mrz, setMrz] = useState<MrzData | null>(null);
  const [scan, setScan] = useState<{ data: string; n: number } | null>(null);
  const { connected, print } = useCuppsBridge({
    onMrz: setMrz,
    onBcbp: (data) => setScan((s) => ({ data, n: (s?.n ?? 0) + 1 })),
  });

  return (
    <div style={{ fontFamily: "system-ui, sans-serif", maxWidth: 1040, margin: "16px auto", padding: "0 16px" }}>
      <header style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", flexWrap: "wrap", gap: 8 }}>
        <h1 style={{ margin: 0 }}>{flight ? `${flight.flight_number} ${flight.origin}→${flight.destination}` : "…"}
          {flight && <span style={{ fontSize: 18, fontWeight: 400, color: "#546e7a" }}> · {flight.aircraft_type} · {flight.departure_date}</span>}</h1>
        <div style={{ fontSize: 14 }}>
          <b>{agent.id}</b> · {agent.role_label} · <button onClick={onLogout}>Déconnexion</button>
        </div>
      </header>
      <p style={{ fontSize: 13, margin: "6px 0 12px" }}>
        Pont CUPPS : {connected ? "🟢 connecté" : "🔴 déconnecté"}
        {CUPPS_SIMULATED && <> · <a href="/cupps-sim/" target="_blank" rel="noreferrer">ouvrir le simulateur (passeports, cartes, étiquettes, lecteur porte)</a></>}
      </p>
      <nav role="tablist" style={{ display: "flex", gap: 4, borderBottom: "2px solid #cfd8dc", marginBottom: 16 }}>
        {tabs.map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} onClick={() => setTab(t.id)} style={{
            padding: "8px 18px", border: "none", borderBottom: tab === t.id ? "3px solid #1565c0" : "3px solid transparent",
            background: "none", fontWeight: tab === t.id ? 700 : 400, fontSize: 15, cursor: "pointer", marginBottom: -2,
          }}>{t.label}</button>
        ))}
      </nav>
      {!flight ? <p>Chargement du vol…</p> : (
        <>
          {tab === "guichet" && <CheckinView flightId={FLIGHT_ID} flight={flight} role={agent.role} mrz={mrz} setMrz={setMrz}
                                             connected={connected} print={print} />}
          {tab === "porte" && <GateView flightId={FLIGHT_ID} flight={flight} role={agent.role} scan={scan} />}
          {tab === "vol" && <FlightView flightId={FLIGHT_ID} flight={flight} role={agent.role} onChanged={loadFlight} print={print} />}
        </>
      )}
    </div>
  );
}
