/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_DEV_FIXTURES?: string;
  /** GA4 Measurement ID ("G-…"); Google Analytics is off when unset */
  readonly VITE_GA_ID?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
