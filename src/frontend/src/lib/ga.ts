/**
 * Google Analytics 4, behind a consent banner (Google Consent Mode v2).
 *
 * Off unless the build sets VITE_GA_ID (a GA4 Measurement ID, "G-…"), and never loaded when the browser asks not to
 * be tracked (Do Not Track or Global Privacy Control). When loaded, every consent type starts as "denied": GA gets
 * cookieless pings only, until the visitor presses Accept on the banner. Ad consent types are always denied. The
 * choice is kept in localStorage ("onus.consent") and can be changed from the footer ("Cookie settings").
 *
 * The app's own analytics (track.ts) is unchanged; selected events are mirrored to GA without ids or free text.
 * The pure helpers at the top are tested with `node --test`; the browser part touches the DOM only when called.
 */

import type { EventType, Props } from "./track.ts";

export type Consent = "granted" | "denied";

export const CONSENT_KEY = "onus.consent";

export function validGaId(id: string | undefined | null): id is string {
  return typeof id === "string" && /^G-[A-Z0-9]{4,20}$/.test(id);
}

/**
 * Which app events go to GA, and with which parameters. Ids (claims, evidence, papers) and free text never do;
 * heartbeats, errors, searches and PDF paging stay in the app's own analytics only.
 */
const MIRROR: Partial<Record<EventType, readonly string[]>> = {
  submit: ["kind", "source", "has_code"],
  submit_result: ["status", "cached"],
  example_click: ["where"],
  progress_view: ["stage"],
  report_open: ["status", "mode", "n_claims", "flagged", "has_code"],
  claim_open: ["verdict", "via", "is_main"],
  evidence_click: ["kind"],
  margin_mark_click: ["verdict"],
  tab_switch: ["tab"],
  filter: ["kind", "value", "on"],
  export: ["format"],
  dispute_open: [],
  dispute_submit: ["with_contact"],
  outbound_click: ["target"],
};

/** The GA event name and parameters for an app event, or null when it is not sent to GA. */
export function gaEventFor(type: EventType, props?: Props): { name: string; params: Record<string, string | number | boolean> } | null {
  if (type === "page_view") return { name: "page_view", params: {} };
  const keys = MIRROR[type];
  if (!keys) return null;
  const params: Record<string, string | number | boolean> = {};
  for (const k of keys) {
    const v = props?.[k];
    if (typeof v === "string") params[k] = v.slice(0, 100);
    else if (typeof v === "number" || typeof v === "boolean") params[k] = v;
  }
  return { name: type, params };
}

// ---------------------------------------------------------------- browser

type Gtag = (...args: unknown[]) => void;
declare global {
  interface Window {
    dataLayer?: unknown[];
    gtag?: Gtag;
  }
}

const GA_ID: string | undefined = (import.meta as { env?: Record<string, string | undefined> }).env?.VITE_GA_ID;
let loaded = false;
const listeners = new Set<() => void>();
let bannerForced = false;

function optedOut(): boolean {
  const nav = navigator as Navigator & { globalPrivacyControl?: boolean };
  return nav.doNotTrack === "1" || nav.doNotTrack === "yes" || nav.globalPrivacyControl === true;
}

/** GA is configured for this build and the browser has not opted out. */
export function gaAvailable(): boolean {
  try {
    return typeof window !== "undefined" && validGaId(GA_ID) && !optedOut();
  } catch {
    return false;
  }
}

export function storedConsent(): Consent | null {
  try {
    const v = localStorage.getItem(CONSENT_KEY);
    return v === "granted" || v === "denied" ? v : null;
  } catch {
    return null;
  }
}

/** Load gtag.js with consent denied by default (granted only if the visitor accepted before). Idempotent. */
export function installGA(): void {
  if (loaded || !gaAvailable()) return;
  loaded = true;
  try {
    window.dataLayer = window.dataLayer || [];
    // gtag must push the `arguments` object itself, as Google's snippet does
    window.gtag = function gtag() {
      // eslint-disable-next-line prefer-rest-params
      window.dataLayer!.push(arguments);
    };
    const analytics = storedConsent() === "granted" ? "granted" : "denied";
    window.gtag("consent", "default", {
      analytics_storage: analytics,
      ad_storage: "denied",
      ad_user_data: "denied",
      ad_personalization: "denied",
    });
    window.gtag("js", new Date());
    window.gtag("config", GA_ID, { send_page_view: false });
    const s = document.createElement("script");
    s.async = true;
    s.src = `https://www.googletagmanager.com/gtag/js?id=${encodeURIComponent(GA_ID!)}`;
    document.head.appendChild(s);
  } catch {
    /* analytics must never break the page */
  }
}

/** Record the visitor's choice and pass it to GA. */
export function setConsent(c: Consent): void {
  try {
    localStorage.setItem(CONSENT_KEY, c);
  } catch {
    /* private mode: the choice lasts for this page only */
  }
  try {
    window.gtag?.("consent", "update", { analytics_storage: c });
  } catch {
    /* ignore */
  }
  bannerForced = false;
  listeners.forEach((f) => f());
}

/** Whether the consent banner should show: GA is on and the visitor has not chosen yet, or asked to change it. */
export function bannerWanted(): boolean {
  return gaAvailable() && (bannerForced || storedConsent() === null);
}

/** Open the banner again (footer "Cookie settings"). */
export function reopenConsent(): void {
  bannerForced = true;
  listeners.forEach((f) => f());
}

export function onConsentChange(f: () => void): () => void {
  listeners.add(f);
  return () => listeners.delete(f);
}

/** Mirror one app event to GA (a no-op when GA is not loaded). */
export function gaTrack(type: EventType, props?: Props): void {
  if (!loaded) return;
  try {
    const e = gaEventFor(type, props);
    if (!e) return;
    if (e.name === "page_view") {
      window.gtag?.("event", "page_view", {
        page_location: window.location.href,
        page_path: window.location.pathname,
        page_title: document.title,
      });
    } else {
      window.gtag?.("event", e.name, e.params);
    }
  } catch {
    /* ignore */
  }
}
