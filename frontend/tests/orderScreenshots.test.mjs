import test from "node:test";
import assert from "node:assert/strict";
import { parseScreenshotTimeline, parseCommentLines, screenshotSource } from "../src/lib/orderNoteTimeline.js";

const name = "a".repeat(32) + ".png";
const old = "note_20261211_162318_abcd1234.png";
const base = "https://wtp.chattbase.site/";
const google = "https://storage.googleapis.com/whatsappinbox/";

test("current and historical screenshots use Collector and stay out of comments", () => {
  for (const [url, file] of [
    [base + "inbox-files/order-screenshots/" + name, name],
    [base + "inbox-files/" + name, name],
    [base + "media/" + old, old],
    [google + old, old + "?legacy_bucket=true"],
  ]) {
    const note = "Ring twice\nSnip by Test\nAt: 2026-12-10T00:00:00Z\n" + url;
    const shots = parseScreenshotTimeline(note);
    assert.equal(shots[0].url, "/api/order-screenshots/" + file);
    assert.deepEqual(parseCommentLines(note, shots), ["Ring twice"]);
    assert.equal(parseScreenshotTimeline("[AGENT_SCREENSHOT] now " + url)[0].url, shots[0].url);
    assert.equal(parseScreenshotTimeline("Agent screenshot (now): " + url)[0].url, shots[0].url);
  }
});

test("only exact approved paths may use the authenticated endpoint", () => {
  for (const value of [
    base + "inbox-files/../../" + name, base + "inbox-files/" + name + "?q=1",
    "https://wtp.chattbase.site.example.net/inbox-files/" + name,
    "/api/order-screenshots/" + name, google + name, "javascript:alert(1)", "data:text/html,hello",
  ]) assert.equal(screenshotSource(value).startsWith("/api/order-screenshots/"), false);
  assert.equal(screenshotSource("javascript:alert(1)"), "");
});
