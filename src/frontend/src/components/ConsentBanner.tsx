import { useEffect, useState } from "react";
import { bannerWanted, onConsentChange, reopenConsent, setConsent } from "../lib/ga";

/** Cookie consent for Google Analytics (ga.ts). Renders nothing when GA is off or the visitor has already chosen. */
export function ConsentBanner() {
  const [show, setShow] = useState(bannerWanted);
  useEffect(() => onConsentChange(() => setShow(bannerWanted())), []);
  if (!show) return null;
  return (
    <div
      role="region"
      aria-label="Cookie consent"
      className="fixed inset-x-3 bottom-3 z-50 mx-auto max-w-xl rounded-md border border-slate-200 bg-white p-4 shadow-lg sm:inset-x-auto sm:right-4"
    >
      <p className="text-sm leading-relaxed text-slate-700">
        Onus uses Google Analytics cookies to understand how the site is used. Accept to allow them; decline and no
        analytics cookies are set.
      </p>
      <div className="mt-3 flex justify-end gap-2">
        <button
          type="button"
          onClick={() => setConsent("denied")}
          className="h-9 rounded-md border border-slate-300 px-4 text-sm font-semibold text-slate-800 hover:bg-slate-50"
        >
          Decline
        </button>
        <button
          type="button"
          onClick={() => setConsent("granted")}
          className="h-9 rounded-md bg-slate-900 px-4 text-sm font-semibold text-white hover:bg-slate-800"
        >
          Accept
        </button>
      </div>
    </div>
  );
}

/** Footer link to change the choice later; only when GA is on for this build and browser. */
export function CookieSettingsLink({ available }: { available: boolean }) {
  if (!available) return null;
  return (
    <>
      <span aria-hidden="true">·</span>
      <button type="button" onClick={reopenConsent} className="text-slate-700 hover:text-slate-900 hover:underline">
        Cookie settings
      </button>
    </>
  );
}
