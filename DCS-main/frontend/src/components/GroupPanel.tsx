import { useEffect, useState } from "react";
import { api, type GroupInfo } from "../services/api";

interface Props {
  flightId: string; pnr: string; canAccept: boolean;
  print: (payload: string, kind: "ATB" | "BTP") => boolean;
  onDone: () => void;
}

/** Dossier à plusieurs passagers : membres, proposition de sièges groupés, acceptation en une fois. */
export default function GroupPanel({ flightId, pnr, canAccept, print, onDone }: Props) {
  const [info, setInfo] = useState<GroupInfo | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const load = () => api.group(flightId, pnr).then(setInfo).catch(() => setInfo(null));
  useEffect(() => { setMsg(null); load(); }, [flightId, pnr]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!info || info.members.length < 2) return null;
  const todo = info.proposal ? Object.keys(info.proposal.seats).length : 0;

  const acceptAll = async () => {
    setBusy(true); setMsg(null);
    try {
      const r = await api.groupCheckin(flightId, pnr);
      let printed = 0;
      for (const x of r.results) if (x.ok && x.pectab && print(x.pectab, "ATB")) printed++;
      const failed = r.results.filter((x) => !x.ok);
      setMsg({
        ok: failed.length === 0,
        text: `${r.accepted} passager(s) accepté(s) : ${r.results.filter((x) => x.ok).map((x) => `${x.name} ${x.seat}`).join(", ")}. `
          + `${printed} carte(s) imprimée(s).`
          + (failed.length ? ` Refus : ${failed.map((x) => `${x.name} (${x.error})`).join(" ; ")}` : ""),
      });
      load(); onDone();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    finally { setBusy(false); }
  };

  return (
    <div style={{ marginTop: 12, padding: 12, border: "1px solid #b3e5fc", background: "#f5fbff", borderRadius: 8, fontSize: 14 }}>
      <b>Dossier {info.pnr} · {info.members.length} passagers</b>
      <ul style={{ margin: "6px 0", paddingLeft: 18 }}>
        {info.members.map((m) => (
          <li key={m.pax_id}>{m.name} · {m.status}{m.seat ? ` · ${m.seat}` : ""}{m.ssr.length ? ` · ${m.ssr.join(" ")}` : ""}
            {info.proposal?.seats[m.pax_id] && <span style={{ color: "#1565c0" }}> → {info.proposal.seats[m.pax_id]}</span>}
          </li>
        ))}
      </ul>
      {info.proposal && todo > 0 && (
        <>
          <p style={{ margin: "4px 0" }}>Sièges proposés : <b>{info.proposal.label}</b> (rangs d'issue évités).</p>
          {canAccept && <button onClick={acceptAll} disabled={busy}>{busy ? "Acceptation…" : `Accepter les ${todo} passagers du dossier`}</button>}
        </>
      )}
      {msg && <p style={{ margin: "6px 0 0", color: msg.ok ? "#2e7d32" : "#c62828" }}>{msg.text}</p>}
    </div>
  );
}
