import { useCallback, useEffect, useRef, useState } from "react";

export interface MrzData { last_name: string; first_name: string; passport_number: string; nationality: string; expiry: string }

/** Adresse du pont CUPPS.
 *  - Par défaut : même adresse que l'interface (/cupps), relayée vers le simulateur
 *    par nginx (docker compose) ou par Vite (npm run dev).
 *  - En production au guichet : VITE_CUPPS_URL=ws://localhost:9001/cupps (démon local du poste). */
export const CUPPS_URL: string = import.meta.env.VITE_CUPPS_URL
  || `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/cupps`;  // || : vide = non défini

/** true quand le pont passe par le simulateur intégré (page de pilotage sur /cupps-sim/). */
export const CUPPS_SIMULATED = !import.meta.env.VITE_CUPPS_URL;

export interface BridgeHandlers {
  onMrz?: (d: MrzData) => void;   // passeport lu au guichet
  onBcbp?: (data: string) => void; // carte d'embarquement lue à la porte
  /** L'imprimante a refusé un travail (plus de papier, bourrage…) : PRINT_ACK ok=false. */
  onPrintError?: (e: { kind: string; error: string }) => void;
}

/** Pont WebSocket vers le démon CUPPS (lecteurs passeport et carte, imprimantes ATB et BTP). */
export function useCuppsBridge(handlers: BridgeHandlers, url = CUPPS_URL) {
  const ws = useRef<WebSocket | null>(null);
  const cb = useRef(handlers);
  cb.current = handlers;
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    let stop = false;
    let timer: number;
    const connect = () => {
      const s = new WebSocket(url);
      ws.current = s;
      s.onopen = () => setConnected(true);
      s.onclose = () => { setConnected(false); if (!stop) timer = window.setTimeout(connect, 3000); };
      s.onmessage = (e) => {
        try {
          const m = JSON.parse(e.data);
          if (m.type === "MRZ") cb.current.onMrz?.(m.data as MrzData);
          else if (m.type === "BCBP" && typeof m.data === "string") cb.current.onBcbp?.(m.data);
          else if (m.type === "PRINT_ACK" && m.data && m.data.ok === false)
            cb.current.onPrintError?.({ kind: m.data.kind ?? "", error: m.data.error ?? "erreur inconnue" });
        } catch { /* ignore */ }
      };
    };
    connect();
    return () => { stop = true; clearTimeout(timer); ws.current?.close(); };
  }, [url]);

  /** kind ATB : carte d'embarquement ; BTP : étiquette bagage. false si le pont est déconnecté. */
  const print = useCallback((payload: string, kind: "ATB" | "BTP" = "ATB") => {
    if (ws.current?.readyState !== WebSocket.OPEN) return false;
    ws.current.send(JSON.stringify({ type: `PRINT_${kind}`, payload }));
    return true;
  }, []);

  return { connected, print };
}
