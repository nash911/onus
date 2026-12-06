import assert from "node:assert/strict";
import { test } from "node:test";
import { gaEventFor, validGaId } from "../src/lib/ga.ts";
import { addTrackListener, track } from "../src/lib/track.ts";

test("only GA4 measurement ids are accepted", () => {
  assert.ok(validGaId("G-ABC123XYZ9"));
  for (const bad of [undefined, null, "", "UA-12345-1", "G-", "g-abc123", "G-ABC 123", "G-<script>"]) {
    assert.equal(validGaId(bad as string | undefined), false, String(bad));
  }
});

test("mirrored events keep listed parameters only: no ids, no free text", () => {
  const e = gaEventFor("claim_open", { claim_id: "c12", verdict: "untraced", via: "list", is_main: true });
  assert.deepEqual(e, { name: "claim_open", params: { verdict: "untraced", via: "list", is_main: true } });
  const ev = gaEventFor("evidence_click", { claim_id: "c1", evidence_id: "ev3", kind: "table", method: "x" });
  assert.deepEqual(ev?.params, { kind: "table" });
  const sub = gaEventFor("submit", { kind: "ref", source: "arxiv", ref: "2401.00001", has_code: false });
  assert.deepEqual(sub?.params, { kind: "ref", source: "arxiv", has_code: false });
  assert.deepEqual(gaEventFor("page_view", { route: "/", referrer: "x.com" }), { name: "page_view", params: {} });
});

test("heartbeats, errors, searches and PDF paging never go to GA", () => {
  for (const t of ["heartbeat", "client_error", "search", "pdf_page", "pdf_zoom"] as const) {
    assert.equal(gaEventFor(t, { message: "x" }), null, t);
  }
});

test("track listeners are not called when tracking is off (outside a browser)", () => {
  const seen: string[] = [];
  addTrackListener((t) => void seen.push(t));
  track("page_view"); // the tracker is not installed in node, so it is disabled
  assert.deepEqual(seen, []);
});
