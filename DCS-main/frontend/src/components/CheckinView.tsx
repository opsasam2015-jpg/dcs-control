import { useState } from "react";
import type { MrzData } from "../hooks/useCuppsBridge";
import { api, type FlightInfo, type Passenger, type Role, type TravelDocument } from "../services/api";
import BagsPanel from "./BagsPanel";
import GroupPanel from "./GroupPanel";
import PaxForm from "./PaxForm";
import SeatMapGrid from "./SeatMapGrid";

const toDocument = (m: MrzData): TravelDocument => ({
  last_name: m.last_name, first_name: m.first_name, passport_number: m.passport_number,
  nationality: m.nationality, expiry: m.expiry,
});

interface Props {
  flightId: string; flight: FlightInfo; role: Role;
  mrz: MrzData | null; setMrz: (m: MrzData | null) => void;
  connected: boolean; print: (payload: string, kind: "ATB" | "BTP") => boolean;
}

export default function CheckinView({ flightId, flight, role, mrz, setMrz, connected, print }: Props) {
  const [pax, setPax] = useState<Passenger | null>(null);
  const [seat, setSeat] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [pendingPrint, setPendingPrint] = useState<{ pax_id: string; name: string } | null>(null);

  const departed = flight.status === "DEPARTED";
  const canAcceptNew = (role === "CHECKIN" || role === "SUPERVISOR") && flight.status === "OPEN";
  const canChangeSeat = !departed;
  const canCancel = (role === "CHECKIN" || role === "SUPERVISOR") && !departed;
  const name = (p: Passenger) => `${p.last_name}/${p.first_name}`;

  const refreshPax = async (paxId: string) => {
    const updated = (await api.passengers(flightId, "")).find((x) => x.pax_id === paxId);
    setPax(updated ?? null);
    setRefreshKey((k) => k + 1);
  };

  const accept = async () => {
    if (!pax || !seat) return;
    setBusy(true); setMsg(null);
    try {
      const r = await api.checkin(flightId, pax.pax_id, seat, mrz ? toDocument(mrz) : undefined);
      const printed = print(r.pectab, "ATB");
      setPendingPrint(printed ? null : { pax_id: pax.pax_id, name: name(pax) });
      setMsg({
        ok: true,
        text: `Accepté – siège ${r.seat}, séquence ${r.seq_number}. `
          + (mrz ? "Document contrôlé (APIS). " : "Aucun document scanné : APIS non vérifié. ")
          + (printed ? "Carte envoyée à l'imprimante." : "Imprimante CUPPS non connectée : réimprimez dès qu'elle revient."),
      });
      setSeat(null); setMrz(null);
      await refreshPax(pax.pax_id);
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message });
    } finally { setBusy(false); }
  };

  /** Passeport scanné pour un passager déjà accepté : contrôle et enregistrement APIS, sans changer de siège. */
  const recordDocument = async () => {
    if (!pax?.seat || !mrz) return;
    setBusy(true); setMsg(null);
    try {
      await api.checkin(flightId, pax.pax_id, pax.seat, toDocument(mrz));
      setMsg({ ok: true, text: `Document de ${name(pax)} contrôlé et enregistré (APIS).` });
      setMrz(null); await refreshPax(pax.pax_id);
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    finally { setBusy(false); }
  };

  const reprint = async (paxId: string, who: string) => {
    setBusy(true); setMsg(null);
    try {
      const bp = await api.boardingPass(flightId, paxId);
      if (print(bp.pectab, "ATB")) {
        setMsg({ ok: true, text: `Carte de ${who} (siège ${bp.seat}) renvoyée à l'imprimante.` });
        if (pendingPrint?.pax_id === paxId) setPendingPrint(null);
      } else setMsg({ ok: false, text: "Imprimante CUPPS non connectée." });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    finally { setBusy(false); }
  };

  const cancel = async () => {
    if (!pax || !window.confirm(`Annuler l'enregistrement de ${name(pax)} ? Son siège sera libéré et un BSM de suppression envoyé pour ses bagages.`)) return;
    setBusy(true); setMsg(null);
    try {
      await api.cancel(flightId, pax.pax_id);
      setMsg({ ok: true, text: `Enregistrement de ${name(pax)} annulé.` });
      await refreshPax(pax.pax_id);
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    finally { setBusy(false); }
  };

  const accepted = pax && (pax.acceptance_status === "CKIN" || pax.acceptance_status === "BOARDED");
  const actionLabel = pax?.acceptance_status === "CKIN" ? (pax.seat ? "Changer de siège" : "Placer le passager") : "Accepter le passager";
  const actionAllowed = !!pax && !!seat && !busy && (
    pax.acceptance_status === "BOOKED" ? canAcceptNew : pax.acceptance_status === "CKIN" && canChangeSeat);

  return (
    <>
      {flight.status !== "OPEN" && (
        <p role="note" style={{ background: "#eceff1", padding: 8, borderRadius: 6 }}>
          {departed ? "Vol parti : consultation uniquement." : "Enregistrement fermé : changements de siège et bagages de porte seulement."}
        </p>
      )}
      {pendingPrint && (
        <p role="alert" style={{ background: "#fff3cd", padding: 8, borderRadius: 6 }}>
          Carte non imprimée pour <b>{pendingPrint.name}</b>.{" "}
          <button onClick={() => reprint(pendingPrint.pax_id, pendingPrint.name)} disabled={!connected || busy}>Réimprimer</button>
        </p>
      )}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 32 }}>
        <section>
          <h2>Passager</h2>
          {mrz && (
            <p style={{ fontSize: 13 }}>
              Document scanné : <b>{mrz.last_name}/{mrz.first_name}</b> · {mrz.nationality} · exp. {mrz.expiry}{" "}
              <button onClick={() => setMrz(null)} style={{ fontSize: 12 }}>Effacer</button>
            </p>
          )}
          <PaxForm flightId={flightId} mrz={mrz} onSelect={(p) => { setPax(p); setSeat(null); setMsg(null); }} refreshKey={refreshKey} />
          {pax && (
            <div>
              <p style={{ marginBottom: 6 }}>Sélectionné : <b>{name(pax)}</b> · cabine {pax.cabin} · {pax.acceptance_status}
                {pax.seat ? ` · siège ${pax.seat}` : pax.acceptance_status === "CKIN" ? " · accepté sans siège : choisissez-en un" : ""}
                {pax.ssr?.length ? ` · ${pax.ssr.join(" ")}` : ""}
                {accepted ? (pax.apis_verified ? " · APIS ✓" : " · APIS non vérifié") : ""}</p>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {accepted && pax.seat && <button onClick={() => reprint(pax.pax_id, name(pax))} disabled={!connected || busy}>Réimprimer la carte</button>}
                {pax.acceptance_status === "CKIN" && pax.seat && mrz && !departed &&
                  <button onClick={recordDocument} disabled={busy}>Enregistrer le document scanné (APIS)</button>}
                {pax.acceptance_status === "CKIN" && canCancel && <button onClick={cancel} disabled={busy}>Annuler l'enregistrement</button>}
              </div>
              <GroupPanel key={pax.pnr} flightId={flightId} pnr={pax.pnr} canAccept={canAcceptNew} print={print}
                          onDone={() => refreshPax(pax.pax_id)} />
              <BagsPanel key={`${pax.pax_id}-${refreshKey}`} flightId={flightId} paxId={pax.pax_id} paxName={name(pax)} print={print}
                         canEdit={pax.acceptance_status === "CKIN" && !departed} canRemove={role !== "GATE"} />
            </div>
          )}
        </section>
        <section>
          <h2>Plan de cabine</h2>
          <SeatMapGrid flightId={flightId} selected={seat} onSelect={setSeat} paxCabin={pax?.cabin} />
          <p>Siège choisi : <b>{seat ?? "—"}</b></p>
        </section>
      </div>
      <button onClick={accept} disabled={!actionAllowed} style={{ marginTop: 16, padding: "10px 24px", fontSize: 16 }}>
        {busy ? "Traitement…" : actionLabel}
      </button>
      {pax?.acceptance_status === "BOOKED" && !canAcceptNew && (
        <span style={{ marginLeft: 12, fontSize: 13, color: "#777" }}>
          {role === "GATE" ? "Nouvelle acceptation réservée au guichet." : "Enregistrement fermé."}
        </span>
      )}
      {msg && <p role="status" style={{ color: msg.ok ? "#2e7d32" : "#c62828" }}>{msg.text}</p>}
    </>
  );
}
