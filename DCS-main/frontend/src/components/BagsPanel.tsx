import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type Bag, type BaggageSummary, type Charge } from "../services/api";

interface Props {
  flightId: string; paxId: string; paxName: string;
  canEdit: boolean;                                    // passager accepté et vol non parti
  canRemove?: boolean;                                 // suppression : guichet et superviseur
  print: (payload: string, kind: "ATB" | "BTP") => boolean;
}

interface Excess { weight: number; amount: number; currency: string; charges: Charge[] }

export default function BagsPanel({ flightId, paxId, paxName, canEdit, canRemove = true, print }: Props) {
  const [bags, setBags] = useState<Bag[]>([]);
  const [summary, setSummary] = useState<BaggageSummary | null>(null);
  const [weight, setWeight] = useState("");
  const [excess, setExcess] = useState<Excess | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api.bags(flightId, paxId).then((r) => { setBags(r.bags); setSummary(r.baggage); }).catch(() => setBags([]));
  }, [flightId, paxId]);
  useEffect(() => { load(); setExcess(null); setMsg(null); setWeight(""); }, [load]);

  const add = async (w: number, acceptExcess: boolean) => {
    setBusy(true); setMsg(null);
    try {
      const r = await api.addBag(flightId, paxId, w, acceptExcess);
      const printed = print(r.btp, "BTP");
      setMsg({ ok: true, text: `Bagage ${r.bag.tag_number} (${r.bag.weight_kg} kg) enregistré`
        + (r.bag.excess_paid ? `, excédent ${r.bag.excess_paid} ${r.baggage.currency} encaissé` : "")
        + (printed ? ". Étiquette imprimée." : ". Imprimante non connectée : réimprimez l'étiquette.") });
      setExcess(null); setWeight(""); load();
    } catch (e) {
      const d = e instanceof ApiError ? (e.detail as { code?: string; amount?: number; currency?: string; charges?: Charge[] }) : null;
      if (d && d.code === "EXCESS_BAGGAGE") {
        setExcess({ weight: w, amount: d.amount ?? 0, currency: d.currency ?? "", charges: d.charges ?? [] });
      } else setMsg({ ok: false, text: (e as Error).message });
    } finally { setBusy(false); }
  };

  const remove = async (tag: string) => {
    if (!window.confirm(`Supprimer le bagage ${tag} ? Un BSM de suppression sera envoyé.`)) return;
    setBusy(true); setMsg(null);
    try {
      const r = await api.removeBag(flightId, paxId, tag);
      setMsg({ ok: true, text: `Bagage ${tag} supprimé.${r.note ? " " + r.note + "." : ""}` }); load();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    finally { setBusy(false); }
  };

  const reprintLabel = async (tag: string) => {
    try {
      const r = await api.bagLabel(flightId, paxId, tag);
      setMsg(print(r.btp, "BTP") ? { ok: true, text: `Étiquette ${tag} réimprimée.` } : { ok: false, text: "Imprimante non connectée." });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };

  const w = parseFloat(weight.replace(",", "."));
  const a = summary?.allowance;
  return (
    <div style={{ marginTop: 16, padding: 12, border: "1px solid #cfd8dc", borderRadius: 8 }}>
      <h3 style={{ margin: "0 0 6px" }}>Bagages de {paxName}</h3>
      {a && <p style={{ fontSize: 13, margin: "0 0 8px", color: "#455a64" }}>
        Franchise : {a.pieces} × {a.max_kg} kg · enregistrés : {summary.pieces} bagage(s), {summary.total_kg} kg
        {summary.total ? ` · excédents : ${summary.total} ${summary.currency}` : ""}</p>}
      {bags.length > 0 && (
        <table style={{ width: "100%", fontSize: 13, borderCollapse: "collapse", marginBottom: 8 }}>
          <tbody>
            {bags.map((b) => (
              <tr key={b.tag_number} style={{ borderBottom: "1px solid #eceff1" }}>
                <td style={{ fontFamily: "monospace" }}>{b.tag_number}</td><td>{b.weight_kg} kg</td>
                <td>{b.status}</td><td>{b.excess_paid ? `+${b.excess_paid}` : ""}</td>
                <td style={{ textAlign: "right" }}>
                  <button onClick={() => reprintLabel(b.tag_number)} disabled={busy}>Étiquette</button>{" "}
                  {canEdit && canRemove && b.status === "TAGGED" && <button onClick={() => remove(b.tag_number)} disabled={busy}>Supprimer</button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {canEdit && !excess && (
        <form onSubmit={(e) => { e.preventDefault(); if (w > 0) add(w, false); }} style={{ display: "flex", gap: 6, alignItems: "center" }}>
          <input value={weight} onChange={(e) => setWeight(e.target.value)} placeholder="Poids (kg)" inputMode="decimal"
                 aria-label="Poids du bagage en kg" style={{ width: 100, padding: 6 }} />
          <button type="submit" disabled={busy || !(w > 0)}>Ajouter et imprimer l'étiquette</button>
        </form>
      )}
      {excess && (
        <div role="alert" style={{ background: "#fff3cd", padding: 8, borderRadius: 6, fontSize: 14 }}>
          <b>Excédent : {excess.amount} {excess.currency}</b> pour ce bagage de {excess.weight} kg
          ({excess.charges.map((c) => c.label).join(", ")}).
          <div style={{ marginTop: 6, display: "flex", gap: 6 }}>
            <button onClick={() => add(excess.weight, true)} disabled={busy}>Encaissé : ajouter le bagage</button>
            <button onClick={() => setExcess(null)} disabled={busy}>Annuler</button>
          </div>
        </div>
      )}
      {!canEdit && <p style={{ fontSize: 13, color: "#777", margin: 0 }}>Ajout possible une fois le passager accepté.</p>}
      {msg && <p style={{ fontSize: 13, color: msg.ok ? "#2e7d32" : "#c62828", margin: "6px 0 0" }}>{msg.text}</p>}
    </div>
  );
}
