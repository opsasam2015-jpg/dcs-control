export interface Seat {
  zone: string; cabin: string; status: "AVAILABLE" | "LOCKED" | "OCCUPIED" | "BLOCKED"; pax_id: string | null;
  exit_row: boolean; kind?: "window" | "aisle" | "middle"; aisle_after?: string;
}
export interface AircraftType { code: string; label: string; seats: Record<string, number> }
export interface SeatChange {
  pax_id: string; name: string; cabin: string; status: string; old_seat: string;
  new_seat: string | null; action: "KEPT" | "MOVED" | "UNASSIGNED"; reason: string;
}
export interface EquipmentReport {
  flight_id: string; from_type: string; to_type: string; applied: boolean; host_confirmed?: boolean;
  summary: { kept: number; moved: number; unassigned: number }; changes: SeatChange[];
}
export interface FlightInfo {
  _id: string; flight_number: string; origin: string; destination: string; departure_date: string; std?: string;
  aircraft_type: string; status: "OPEN" | "CLOSED" | "DEPARTED"; departed_at?: string;
  passengers: Passenger[];
}
export interface Passenger {
  pax_id: string; pnr: string; last_name: string; first_name: string; eticket: string;
  cabin: string; seat: string | null; acceptance_status: string; seq_number: string | null;
  apis_verified?: boolean; ssr?: string[]; bags?: Bag[];
}
export interface CheckinResult { status: string; seat: string; seq_number: string; pectab: string }
export interface TravelDocument { last_name: string; first_name: string; passport_number: string; nationality: string; expiry: string }
export interface BoardingPass { seat: string; seq_number: string; pectab: string }
export interface Bag { tag_number: string; weight_kg: number; status: "TAGGED" | "LOADED" | "OFFLOADED"; excess_paid?: number }
export interface Charge { code: string; label: string; amount: number }
export interface BaggageSummary {
  allowance: { pieces: number; max_kg: number }; pieces: number; total_kg: number;
  items: { tag_number: string | null; weight_kg: number; charges: Charge[]; amount: number }[];
  total: number; currency: string;
}
export interface GatePax {
  pax_id: string; name: string; pnr: string; cabin: string; seat: string | null; seq_number: string | null;
  boarded_at: string | null; bags: number; ssr: string[];
}
export interface GateStatus { flight_status: string; accepted: number; boarded: number; missing: GatePax[]; boarded_list: GatePax[] }
export interface BoardResult { status: string; passenger: GatePax; warnings: string[]; gate: GateStatus }
export interface DcsMessage {
  flight_id: string; type: string; body: string; created_at?: string; action?: string; final?: boolean;
  telex?: string;  // message complet avec en-tête Type B, si l'adressage est configuré
}
export interface AuditEntry { at: string; agent_id: string; role: string; action: string; pax_id: string | null; details?: Record<string, unknown> }
export interface DepartResult {
  status: string; departed_at: string; boarded: number; offloaded: string[];
  bags_loaded: number; bags_offloaded: number; messages: Record<string, string>;
}
export interface GroupInfo {
  pnr: string;
  members: { pax_id: string; name: string; cabin: string; status: string; seat: string | null; ssr: string[] }[];
  proposal: { seats: Record<string, string>; together: string; label: string } | null;
}
export interface GroupResult {
  pnr: string; accepted: number;
  results: { pax_id: string; name: string; ok: boolean; seat?: string; seq_number?: string; pectab?: string; error?: string }[];
}
export interface Alert { level: "error" | "warning" | "info"; text: string }
export interface FlightSummary {
  id: string; flight_number: string; departure_date: string; std: string | null; origin: string; destination: string;
  aircraft_type: string; status: "OPEN" | "CLOSED" | "DEPARTED"; minutes_to_departure: number | null; seats: number;
  booked: number; accepted: number; boarded: number; load_factor: number; bags: number; alerts: Alert[];
}
export interface Dashboard {
  date: string; generated_at: string; flights: FlightSummary[];
  totals: { flights: number; booked: number; accepted: number; boarded: number; bags: number; alerts: number };
}
export interface NewFlight { flight_number: string; departure_date: string; std: string; origin: string; destination: string; aircraft_type: string }
export interface ListReport {
  kind: "PNL" | "ADL"; dry_run: boolean; total: number;
  added: string[]; removed: string[]; updated: string[]; warnings: string[]; errors: string[];
}
export interface HostExchange { at: string; op: string; pax_id: string | null; ok: boolean; error: string | null; seq_number: string | null; duration_ms: number }
export interface OutboxItem {
  _id: string; op: string; reason: string; status: "PENDING" | "RUNNING" | "DONE" | "FAILED";
  attempts: number; created_at: string; next_at: string; last_error: string | null;
}
export type Role = "CHECKIN" | "GATE" | "SUPERVISOR";
export interface Agent { id: string; name: string; role: Role; role_label: string }

const BASE = "/api/v1";
const TOKEN_KEY = "dcs_token";

// ---------- session de l'agent ----------
let token: string | null = (() => { try { return sessionStorage.getItem(TOKEN_KEY); } catch { return null; } })();
let onUnauthorized: () => void = () => {};

export const session = {
  token: () => token,
  set(t: string | null) {
    token = t;
    try { if (t) sessionStorage.setItem(TOKEN_KEY, t); else sessionStorage.removeItem(TOKEN_KEY); } catch { /* ignore */ }
  },
  /** Appelé quand le serveur refuse le jeton (expiré, invalide) : retour à l'écran de connexion. */
  onUnauthorized(cb: () => void) { onUnauthorized = cb; },
};

/** Erreur d'API : `detail` garde l'objet renvoyé par le serveur (ex. excédent bagage). */
export class ApiError extends Error {
  constructor(public status: number, public detail: unknown) {
    super(typeof detail === "string" ? detail
      : (detail as { message?: string })?.message ?? `Erreur HTTP ${status}`);
  }
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const r = await fetch(`${BASE}${path}`, { ...init, headers });
  if (!r.ok) {
    const e = await r.json().catch(() => ({}));
    if (r.status === 401 && token) onUnauthorized();
    throw new ApiError(r.status, e.detail ?? `Erreur HTTP ${r.status}`);
  }
  return r.json();
}

const send = (method: string, body?: unknown): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
});
const enc = encodeURIComponent;
const fl = (id: string) => `/flights/${id}`;
const px = (f: string, p: string) => `${fl(f)}/passengers/${enc(p)}`;

export const api = {
  // connexion
  login: (agent_id: string, pin: string) => call<{ token: string; agent: Agent }>("/auth/login", send("POST", { agent_id, pin })),
  me: () => call<Agent>("/auth/me"),
  // vols
  flightDates: () => call<string[]>("/flight-dates"),
  flights: (date: string) => call<FlightSummary[]>(`/flights?date=${enc(date)}`),
  dashboard: (date: string) => call<Dashboard>(`/dashboard?date=${enc(date)}`),
  createFlight: (body: NewFlight) => call<FlightSummary>("/flights", send("POST", body)),
  importList: (f: string, text: string, dry_run: boolean) => call<ListReport>(`${fl(f)}/passenger-list`, send("POST", { text, dry_run })),
  // vol
  flight: (f: string) => call<FlightInfo>(fl(f)),
  passengers: (f: string, q = "") => call<Passenger[]>(`${fl(f)}/passengers?q=${enc(q)}`),
  aircraftTypes: () => call<AircraftType[]>("/aircraft-types"),
  equipmentChange: (f: string, aircraft_type: string, apply: boolean) =>
    call<EquipmentReport>(`${fl(f)}/equipment-change`, send("POST", { aircraft_type, apply })),
  close: (f: string) => call<{ status: string }>(`${fl(f)}/close`, send("POST")),
  reopen: (f: string) => call<{ status: string }>(`${fl(f)}/reopen`, send("POST")),
  depart: (f: string, offload_missing: boolean) => call<DepartResult>(`${fl(f)}/depart`, send("POST", { offload_missing })),
  messages: (f: string, type?: string) => call<DcsMessage[]>(`${fl(f)}/messages${type ? `?type=${enc(type)}` : ""}`),
  audit: (f: string) => call<AuditEntry[]>(`${fl(f)}/audit`),
  hostExchanges: (f: string) => call<HostExchange[]>(`/host/exchanges?flight_id=${enc(f)}&limit=15`),
  hostOutbox: (f: string) => call<OutboxItem[]>(`/host/outbox?flight_id=${enc(f)}`),
  hostRetry: (id: string) => call<{ status: string }>(`/host/outbox/${enc(id)}/retry`, send("POST")),
  // guichet
  checkin: (f: string, pax_id: string, requested_seat: string, document?: TravelDocument) =>
    call<CheckinResult>(`${fl(f)}/checkin`, send("POST", { pax_id, requested_seat, ...(document ? { document } : {}) })),
  boardingPass: (f: string, p: string) => call<BoardingPass>(`${px(f, p)}/boarding-pass`),
  cancel: (f: string, p: string) => call<{ status: string }>(`${fl(f)}/cancel?pax_id=${enc(p)}`, send("POST")),
  group: (f: string, pnr: string) => call<GroupInfo>(`${fl(f)}/groups/${enc(pnr)}`),
  groupCheckin: (f: string, pnr: string) => call<GroupResult>(`${fl(f)}/groups/${enc(pnr)}/checkin`, send("POST")),
  // bagages
  bags: (f: string, p: string) => call<{ bags: Bag[]; baggage: BaggageSummary }>(`${px(f, p)}/bags`),
  addBag: (f: string, p: string, weight_kg: number, accept_excess = false) =>
    call<{ bag: Bag; btp: string; baggage: BaggageSummary }>(`${px(f, p)}/bags`, send("POST", { weight_kg, accept_excess })),
  removeBag: (f: string, p: string, tag: string) => call<{ status: string; note: string | null }>(`${px(f, p)}/bags/${tag}`, send("DELETE")),
  bagLabel: (f: string, p: string, tag: string) => call<{ btp: string }>(`${px(f, p)}/bags/${tag}/label`),
  // porte
  gate: (f: string) => call<GateStatus>(`${fl(f)}/boarding`),
  board: (f: string, body: { bcbp?: string; pax_id?: string }) => call<BoardResult>(`${fl(f)}/boarding`, send("POST", body)),
  deboard: (f: string, pax_id: string) => call<{ status: string; gate: GateStatus }>(`${fl(f)}/deboard`, send("POST", { pax_id })),
};
