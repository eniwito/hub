// Why the queue stands: the end of the restart hold among the queued rows (js/queuehold.js), no DOM.
import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { pathToFileURL } from "node:url";

const { heldUntil } = await import(pathToFileURL(path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "js", "queuehold.js")).href);
const until = (records, now) => heldUntil(Object.keys(records).map((id) => ({ id })), (it) => records[it.id], now);

test("the latest end of what is held", () => {
  assert.equal(until({ m1: { held_until: 700 }, m2: {}, m3: { held_until: 720 } }, 100), 720);
});
test("a period that has passed is no reason: the restart may still wait, the messages do not", () => {
  assert.equal(until({ m1: { held_until: 700 } }, 700), 0);
  assert.equal(until({ m1: { held_until: 700 } }, 699), 700);
});
test("a server that does not say it, and a message without a record", () => {
  assert.equal(until({ m1: { state: "queued" }, m2: undefined }, 100), 0);
  assert.equal(until({}, 100), 0);
});
