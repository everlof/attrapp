// The collector takes a report that attrapp made and nothing else, and keeps nothing of where it came from:
// `node --test collector/worker.test.js` from the repository. It needs no Cloudflare and no network.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { digest, line, wrong } from "./report.js";
import worker from "./worker.js";

// A report as `attrapp health --report` makes one; a file given as ATTRAPP_REPORT is used instead, to try a real one.
const made = () => (process.env.ATTRAPP_REPORT ? JSON.parse(readFileSync(process.env.ATTRAPP_REPORT, "utf8")) : {
  report: 1, installation: "00112233aabbccdd", hours: 168, attrapp: { commit: "f0adad9", date: "2026-12-09", changed: false },
  mac: { macOS: "26.7.2", model: "MacBookPro18,2", memoryGB: 64, cores: 10, xcode: "27.2", runtimes: ["iOS 27.2"] },
  standIn: { installed: true, firstOnPath: true, thisCopy: true, journalOn: true, days: 4.6 },
  settings: { override: false, route: "shared", light: "empty", lightIdleExit: 60 },
  calls: { total: 412, answers: { light: 38, simulator: 300, other: 1 }, ownFaults: { failed: 1 }, madeLight: { empty: 38 }, handedOnSeconds: { typical: 0.002, slowestTenth: 0.01 } },
  callers: { "claude-code": { calls: 400, versions: ["2.1"] }, "a shell": { calls: 12, versions: [] } },
  devices: { seen: 3, ways: { light: 3 } }, runningNow: [{ level: "empty", megabytes: 792, processes: 31, model: "iPhone 18 Pro", runtime: "iOS 27.2" }],
  update: { auto: true, behind: 0, updated: 1 }, stats: { send: true }, attrappCommands: { health: 2, other: 1 },
});

test("a report that attrapp made is taken", () => assert.equal(wrong(made()), null));

test("a text or a key that is none of the words is refused", () => {
  const text = made();
  text.mac.model = "Somebody's MacBook";
  assert.match(wrong(text), /report\.mac\.model holds a text/);
  const key = made();
  key.calls.answers["/Users/somebody/secret-project"] = 1;
  assert.match(wrong(key), /holds a key/);
  const deep = made();
  deep.calls = [[[[[[[[["light"]]]]]]]]];
  assert.match(wrong(deep), /too deep/);
});

test("what is not a report of attrapp's is refused", () => {
  for (const [report, why] of [[null, /JSON object/], [[], /JSON object/], [{ ...made(), report: 2 }, /format 1/],
    [{ ...made(), installation: "0A1B2C3D-0000-4000-8000-00000000BEEF" }, /installation/], [{ ...made(), hours: Infinity }, /number/]]) {
    assert.match(wrong(report), why);
  }
});

test("Slack's line and the week's message hold the report's words and numbers", () => {
  assert.equal(line(made()), "*attrapp* f0adad9 of 2026-12-09, updates itself · MacBookPro18,2 64 GB macOS 26.7.2 Xcode 27.2 · "
    + "412 simctl calls in 7 days, 38 devices made light, 1 faults of attrapp's own · agents claude-code 2.1 · installation 001122");
  const other = { ...made(), installation: "ffeeddccbbaa9988", update: { auto: false }, callers: { codex: { calls: 3, versions: [] } } };
  assert.equal(digest([made(), made(), other]), "*attrapp* this week: 2 Macs sent a report · 824 simctl calls, 76 devices made light, "
    + "2 faults of attrapp's own · versions f0adad9 ×2 · Xcode 27.2 ×2 · agents claude-code ×1, codex ×1 · 1 of them update by themselves");
  assert.equal(digest([]), "*attrapp* this week: no Mac sent a report.");
});

const database = () => {
  const kept = [];
  return { kept, DB: { prepare: (sql) => ({ bind: (...values) => ({ run: async () => kept.push({ sql, values }) }) }) } };
};

test("the worker keeps a report it takes, and nothing of where it came from", async () => {
  const env = database();
  const told = [];
  const posted = [];
  const fetched = globalThis.fetch;
  globalThis.fetch = async (address, options) => posted.push([address, JSON.parse(options.body).text]);   // Slack, played here
  const sent = await worker.fetch(new Request("https://collector.example/report", {
    method: "POST", body: JSON.stringify(made()), headers: { "cf-connecting-ip": "203.0.113.9", "user-agent": "attrapp/f0adad9" },
  }), { ...env, SLACK_WEBHOOK: "https://hooks.example/x" }, { waitUntil: (promise) => told.push(promise) });
  await Promise.all(told);
  globalThis.fetch = fetched;
  assert.equal(sent.status, 201);
  assert.equal(env.kept.length, 1);
  assert.deepEqual(env.kept[0].values.slice(1, 3), ["00112233aabbccdd", "f0adad9"]);
  assert.doesNotMatch(JSON.stringify(env.kept), /203\.0\.113\.9|user-agent/);
  assert.deepEqual(posted, [["https://hooks.example/x", line(made())]]);
});

test("the worker keeps nothing it refuses", async () => {
  const env = database();
  const report = made();
  report.mac.model = "/Users/somebody";
  for (const [request, status] of [
    [new Request("https://collector.example/report", { method: "POST", body: JSON.stringify(report) }), 422],
    [new Request("https://collector.example/report", { method: "POST", body: "{" }), 400],
    [new Request("https://collector.example/report", { method: "POST", body: "x".repeat(70000) }), 413],
    [new Request("https://collector.example/report"), 405],
    [new Request("https://collector.example/elsewhere", { method: "POST", body: "{}" }), 404],
  ]) {
    assert.equal((await worker.fetch(request, env, { waitUntil() {} })).status, status);
  }
  assert.equal(env.kept.length, 0);
  assert.match(await (await worker.fetch(new Request("https://collector.example/"), env, {})).text(), /no IP address/);
});

test("malformed field types are rejected before database or Slack work", async () => {
  const invalid = [
    { callers: { codex: null } }, { callers: { codex: { versions: "2.1" } } }, { callers: { codex: { versions: [null] } } },
    { callers: [] }, { calls: { total: "1" } }, { calls: { madeLight: { empty: -1 } } }, { calls: { total: true } },
    { calls: { total: 0.5 } }, { calls: { commands: { boot: null } } }, { mac: [] }, { runningNow: {} },
    { runningNow: [null] }, { settings: { override: "false" } }, { update: { behind: false } }, { stats: { send: 1 } },
    { attrapp: { commit: [] } }, { attrappCommands: { health: {} } }, { hours: null }, { devices: { seen: "3" } },
    { coreSimulator: { programs: [] } }, { standIn: { days: -1 } }, { mac: { versions: [] } },
  ];
  const env = { ...database(), SLACK_WEBHOOK: "https://hooks.example/x" };
  for (const fields of invalid) {
    const request = new Request("https://collector.example/report", { method: "POST", body: JSON.stringify({ ...made(), ...fields }) });
    const response = await worker.fetch(request, env, { waitUntil() { assert.fail("refused reports must not post to Slack"); } });
    assert.equal(response.status, 422, JSON.stringify(fields));
  }
  assert.equal(env.kept.length, 0);
});

test("partial format 1 reports and unavailable measurements remain accepted and renderable", () => {
  const minimum = { report: 1, installation: "00112233aabbccdd" };
  const unavailable = { ...made(), attrapp: { commit: null, date: null, changed: false },
    mac: { model: null, macOS: null, memoryGB: null, cores: null, xcode: null, runtimes: [] },
    settings: null, coreSimulator: null, calls: { handedOnSeconds: null }, update: { auto: false, behind: null, updated: 0 } };
  for (const report of [minimum, unavailable]) {
    assert.equal(wrong(report), null);
    assert.doesNotThrow(() => line(report));
    assert.doesNotThrow(() => digest([report]));
  }
});
