/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Adresse du démon CUPPS du poste, ex. ws://localhost:9001/cupps (absent = simulateur intégré). */
  readonly VITE_CUPPS_URL?: string;
}
interface ImportMeta { readonly env: ImportMetaEnv }
