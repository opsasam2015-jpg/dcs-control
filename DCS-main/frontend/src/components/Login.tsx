import { useState } from "react";
import { api, type Agent } from "../services/api";

export default function Login({ onLogged }: { onLogged: (token: string, agent: Agent) => void }) {
  const [agentId, setAgentId] = useState("");
  const [pin, setPin] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setError(null);
    try {
      const r = await api.login(agentId, pin);
      onLogged(r.token, r.agent);
    } catch (err) { setError((err as Error).message); setPin(""); }
    finally { setBusy(false); }
  };

  return (
    <div style={{ fontFamily: "system-ui, sans-serif", maxWidth: 360, margin: "80px auto", padding: "0 16px" }}>
      <h1 style={{ marginBottom: 4 }}>DCS – Connexion agent</h1>
      <p style={{ color: "#546e7a", marginTop: 0 }}>Enregistrement, embarquement et clôture des vols</p>
      <form onSubmit={submit} style={{ display: "grid", gap: 10, marginTop: 24 }}>
        <label>Identifiant agent
          <input value={agentId} onChange={(e) => setAgentId(e.target.value)} autoFocus autoComplete="username"
                 style={{ display: "block", width: "100%", padding: 8, boxSizing: "border-box" }} />
        </label>
        <label>PIN
          <input value={pin} onChange={(e) => setPin(e.target.value)} type="password" inputMode="numeric" autoComplete="current-password"
                 style={{ display: "block", width: "100%", padding: 8, boxSizing: "border-box" }} />
        </label>
        <button type="submit" disabled={busy || !agentId || pin.length < 4} style={{ padding: 10, fontSize: 16 }}>
          {busy ? "Connexion…" : "Se connecter"}
        </button>
        {error && <p role="alert" style={{ color: "#c62828", margin: 0 }}>{error}</p>}
      </form>
      <details style={{ marginTop: 24, fontSize: 13, color: "#555" }}>
        <summary>Comptes de démonstration</summary>
        <p>COMPTOIR1 / 1111 (guichet) · PORTE1 / 2222 (porte) · SUPER1 / 9999 (superviseur).<br />
          À remplacer avant tout usage réel (voir le README).</p>
      </details>
    </div>
  );
}
