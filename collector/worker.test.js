// The collector takes a report that attrapp made and nothing else, and keeps nothing of where it came from:
// `node --test collector/worker.test.js` from the repository. It needs no Cloudflare and no network.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { test } from "node:test";
import { createHmac } from "node:crypto";
import { bundled, opened, post, week, wrong } from "./report.js";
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

test("Slack's messages set out the report's words and numbers", () => {
  const field = (text) => ({ type: "mrkdwn", text });
  const message = post(made(), 3);
  assert.equal(message.text, "MacBook Pro (16-inch, 2021): 38 devices made light, 412 simctl calls");
  assert.deepEqual(message.blocks, [
    { type: "section", text: field(":bar_chart: *MacBook Pro (16-inch, 2021)*") },
    { type: "context", elements: [field("64 GB · 10 cores · macOS 26.7.2 · Xcode 27.2 · iOS 27.2")] },
    { type: "section", fields: [field("*Made light*\n38 devices\nempty 38"), field("*simctl calls*\n412 in 7 days\nattrapp adds 2 ms")] },
    { type: "section", fields: [field("*Agents*\nClaude Code 2.1 · 400 calls"), field("*attrapp*\n`f0adad9` · Dec 9\nup to date · updates itself")] },
    { type: "section", fields: [field("*Devices*\n3 seen\nlight 3"), field("*attrapp commands*\nhealth 2")] },
    { type: "context", elements: [field(":warning: 1 fault of attrapp's own · installation `001122`")] },
  ]);
  assert.equal(post(made()).blocks[0].text.text, ":wave: *New Mac* · MacBook Pro (16-inch, 2021)");   // its first day
  assert.equal(post({ ...made(), mac: { ...made().mac, model: "Mac99,1" } }, 1).blocks[0].text.text, ":bar_chart: *Mac99,1*");
  const other = { ...made(), installation: "ffeeddccbbaa9988", update: { auto: false }, callers: { codex: { calls: 3, versions: [] } } };
  const told = week([made(), made(), other], new Set(["00112233aabbccdd"]));
  assert.equal(told.text, "attrapp this week: 2 Macs, 1 new, 76 devices made light");
  assert.deepEqual(told.blocks, [
    { type: "section", text: field(":calendar: *attrapp this week* · 2 Macs, 1 new") },
    { type: "section", fields: [field("*Made light*\n76 devices"), field("*simctl calls*\n824")] },
    { type: "section", fields: [field("*Agents*\nClaude Code · Codex"), field("*Versions*\n`f0adad9` ×2")] },
    { type: "section", fields: [field("*Macs*\nMacBook Pro (16-inch, 2021) ×2"), field("*Updates itself*\n1 of 2 Macs")] },
    { type: "context", elements: [field(":warning: 2 faults of attrapp's own, on 2 Macs · Xcode 27.2 ×2")] },
  ]);
  assert.equal(week([]).text, "attrapp this week: no Mac sent a report.");
});

// What Slack refuses a message for: a field or a context with no text, more than ten fields, a field over 2000 characters.
const slackTakes = (message) => {
  assert.ok(message.text);
  for (const block of message.blocks) {
    for (const part of [block.text, ...(block.fields ?? []), ...(block.elements ?? [])].filter(Boolean)) {
      assert.ok(part.text.trim() && part.text.length <= 2000, JSON.stringify(part));
    }
    assert.ok((block.fields ?? []).length <= 10);
  }
};

// D1 as SQLite in memory, made with schema.sql: the worker's own statements run against it.
const database = () => {
  const db = new DatabaseSync(":memory:");
  db.exec(readFileSync(new URL("./schema.sql", import.meta.url), "utf8"));
  return {
    db,
    get kept() { return db.prepare("SELECT * FROM reports").all(); },
    get bundles() { return db.prepare("SELECT * FROM bundles").all(); },
    DB: { prepare: (sql) => ({ bind: (...values) => ({
      run: async () => ({ meta: { changes: Number(db.prepare(sql).run(...values).changes) } }),
      first: async () => db.prepare(sql).get(...values),
      all: async () => ({ results: db.prepare(sql).all(...values) }),
    }) }) },
  };
};

// Slack played here: what was posted to it, while `steps` runs.
const slack = async (steps) => {
  const posted = [];
  const fetched = globalThis.fetch;
  globalThis.fetch = async (address, options) => {
    posted.push([address, JSON.parse(options.body)]);
    return new Response("ok");
  };
  try {
    await steps();
  } finally {
    globalThis.fetch = fetched;
  }
  return posted;
};

const sent = async (env, report) => {
  const told = [];
  const response = await worker.fetch(new Request("https://collector.example/report", { method: "POST", body: JSON.stringify(report) }),
    { ...env, SLACK_WEBHOOK: "https://hooks.example/x" }, { waitUntil: (promise) => told.push(promise) });
  await Promise.all(told);
  return response.status;
};

test("the worker keeps a report it takes, and nothing of where it came from", async () => {
  const env = database();
  const told = [];
  const posted = [];
  const fetched = globalThis.fetch;
  globalThis.fetch = async (address, options) => {                                         // Slack, played here
    posted.push([address, JSON.parse(options.body)]);
    return new Response("ok");
  };
  const sent = await worker.fetch(new Request("https://collector.example/report", {
    method: "POST", body: JSON.stringify(made()), headers: { "cf-connecting-ip": "203.0.113.9", "user-agent": "attrapp/f0adad9" },
  }), { ...env, SLACK_WEBHOOK: "https://hooks.example/x" }, { waitUntil: (promise) => told.push(promise) });
  await Promise.all(told);
  globalThis.fetch = fetched;
  assert.equal(sent.status, 201);
  assert.equal(env.kept.length, 1);
  assert.deepEqual([env.kept[0].installation, env.kept[0].version], ["00112233aabbccdd", "f0adad9"]);
  assert.doesNotMatch(JSON.stringify(env.kept), /203\.0\.113\.9|user-agent/);
  assert.deepEqual(posted, [["https://hooks.example/x", post(made())]]);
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
    slackTakes(post(report));
    slackTakes(week([report]));
  }
});

test("Slack hears of an installation once a day, and of no more than twenty installations", async () => {
  const env = database();
  const posted = await slack(async () => {
    assert.equal(await sent(env, made()), 201);
    assert.equal(await sent(env, { ...made(), hours: 24 }), 201);                       // again that day: kept in its place
    for (let i = 0; i < 30; i++) assert.equal(await sent(env, { ...made(), installation: i.toString(16).padStart(16, "0") }), 201);
  });
  assert.equal(env.kept.length, 31);
  assert.equal(JSON.parse(env.kept.find((row) => row.installation === "00112233aabbccdd").body).hours, 24);
  assert.equal(posted.length, 20);
});

test("reports that come at once are told to Slack no more than twenty times", async () => {
  const env = database();
  const posted = await slack(async () => {
    const statuses = await Promise.all(Array.from({ length: 40 }, (_, i) => sent(env, { ...made(), installation: i.toString(16).padStart(16, "0") })));
    assert.deepEqual(new Set(statuses), new Set([201]));
  });
  assert.equal(env.kept.length, 40);
  assert.equal(posted.length, 20);
});

test("a day takes no more than 500 installations, and those it has may send again", async () => {
  const env = database();
  const day = new Date().toISOString().slice(0, 10);
  const add = env.db.prepare("INSERT INTO reports (day, installation, body) VALUES (?, ?, '{}')");
  for (let i = 0; i < 500; i++) add.run(day, i.toString(16).padStart(16, "0"));
  await slack(async () => {
    assert.equal(await sent(env, made()), 429);
    assert.equal(await sent(env, { ...made(), installation: "0000000000000007" }), 201);
  });
  assert.equal(env.kept.length, 500);
});

test("the week's message holds the seven days up to now's, not the day of the last one", async () => {
  const env = database();
  const day = (ago) => new Date(Date.now() - ago * 86400e3).toISOString().slice(0, 10);
  const add = env.db.prepare("INSERT INTO reports (day, installation, body) VALUES (?, ?, ?)");
  add.run(day(7), "0000000000000001", JSON.stringify(made()));
  add.run(day(6), "0000000000000002", JSON.stringify(made()));
  add.run(day(0), "0000000000000003", JSON.stringify(made()));
  const told = [];
  const posted = await slack(async () => {
    await worker.scheduled({}, { ...env, SLACK_WEBHOOK: "https://hooks.example/x" }, { waitUntil: (promise) => told.push(promise) });
    await Promise.all(told);
  });
  assert.deepEqual(posted, [["https://hooks.example/x", week([made(), made()], new Set(["0000000000000001"]))]]);
});

// KV played here: what was put under each key, and how long it is to be kept.
const kv = () => {
  const values = new Map();
  return { values, put: async (key, value, options) => { values.set(key, { value: new Uint8Array(value), options }); } };
};

// A bundle as `attrapp health --bundle --send` sends one, with what a bundle holds and a report never does.
const ZIP = new TextEncoder().encode("PK\u0003\u0004 /Users/somebody/secret-project, a device named Somebody's iPhone");
const bundling = (query, body = ZIP) => new Request(`https://collector.example/bundle?${query}`, { method: "POST", body });

test("a bundle is kept apart under a code for thirty days, and Slack hears that it came, not what it holds", async () => {
  const played = database();
  const env = { ...played, BUNDLES: kv(), SLACK_WEBHOOK: "https://hooks.example/x" };
  const told = [];
  let response;
  const posted = await slack(async () => {
    response = await worker.fetch(bundling("installation=00112233aabbccdd&commit=f0adad9&model=MacBookPro18%2C2"), env,
      { waitUntil: (promise) => told.push(promise) });
    await Promise.all(told);
  });
  assert.equal(response.status, 201);
  const { code, days, bytes } = await response.json();
  assert.match(code, /^[2-9A-HJ-NP-Z]{4}-[2-9A-HJ-NP-Z]{4}$/);
  assert.deepEqual([days, bytes], [30, ZIP.byteLength]);
  assert.deepEqual([...env.BUNDLES.values.get(code).value], [...ZIP]);
  assert.deepEqual(env.BUNDLES.values.get(code).options, { expirationTtl: 30 * 86400 });
  assert.deepEqual(played.bundles.map((row) => [row.code, row.installation, row.version, row.model, row.bytes]),
    [[code, "00112233aabbccdd", "f0adad9", "MacBookPro18,2", ZIP.byteLength]]);
  assert.deepEqual(posted, [["https://hooks.example/x", bundled({ code, bytes: ZIP.byteLength, installation: "00112233aabbccdd",
    version: "f0adad9", model: "MacBookPro18,2", days: 30 })]]);
  assert.doesNotMatch(JSON.stringify(posted), /secret-project|Somebody/);
});

test("what is not a bundle, or one too many, is refused, and nothing is kept or said", async () => {
  const played = database();
  const env = { ...played, BUNDLES: kv(), SLACK_WEBHOOK: "https://hooks.example/x" };
  const refused = async (request, status, environment = env) => {
    const response = await worker.fetch(request, environment, { waitUntil() { assert.fail("a refused bundle must not post to Slack"); } });
    assert.equal(response.status, status, await response.text());
  };
  const large = new Uint8Array(24 * 2 ** 20 + 1);
  large.set([0x50, 0x4b, 3, 4]);
  await refused(bundling("installation=00112233aabbccdd", new TextEncoder().encode("not a zip")), 415);
  await refused(bundling("installation=00112233aabbccdd", large), 413);
  await refused(bundling("installation=0A1B2C3D"), 422);
  await refused(bundling("installation=00112233aabbccdd&commit=main"), 422);
  await refused(bundling("installation=00112233aabbccdd&model=Somebody%27s%20Mac"), 422);
  await refused(new Request("https://collector.example/bundle"), 405);
  await refused(bundling("installation=00112233aabbccdd"), 503, database());
  const day = new Date().toISOString().slice(0, 10);
  const add = env.db.prepare("INSERT INTO bundles (code, day, installation, bytes) VALUES (?, ?, '00112233aabbccdd', ?)");
  for (let i = 0; i < 20; i++) add.run(`AAAA-${String(i).padStart(4, "0")}`, day, 1);
  await refused(bundling("installation=00112233aabbccdd"), 429);
  env.db.exec("DELETE FROM bundles");
  add.run("BBBB-2222", day, 900 * 2 ** 20);
  await refused(bundling("installation=00112233aabbccdd"), 507);
  assert.equal(env.BUNDLES.values.size, 0);
  assert.equal(played.bundles.length, 1);
});

test("bundles that come at once are kept no more than twenty a day", async () => {
  const played = database();
  const env = { ...played, BUNDLES: kv(), SLACK_WEBHOOK: "https://hooks.example/x" };
  const told = [];
  let statuses;
  const posted = await slack(async () => {
    statuses = await Promise.all(Array.from({ length: 30 }, async () =>
      (await worker.fetch(bundling("installation=00112233aabbccdd"), env, { waitUntil: (promise) => told.push(promise) })).status));
    await Promise.all(told);
  });
  assert.deepEqual([statuses.filter((status) => status === 201).length, statuses.filter((status) => status === 429).length], [20, 10]);
  assert.deepEqual([played.bundles.length, env.BUNDLES.values.size, posted.length], [20, 20, 20]);
});

test("a bundle KV did not take leaves no row", async () => {
  const played = database();
  const env = { ...played, BUNDLES: { put: async () => { throw new Error("KV refused"); } } };
  await assert.rejects(worker.fetch(bundling("installation=00112233aabbccdd"), env, { waitUntil() {} }), /KV refused/);
  assert.equal(played.bundles.length, 0);
});

test("a bundle's message names it and where it came from", () => {
  const message = bundled({ code: "K7QM-2XPB", bytes: 3.2 * 2 ** 20, installation: "2569cc0cf54110bc", version: "96d15ad",
    model: "MacBookPro18,2", days: 30 });
  assert.equal(message.text, "A private bundle came: K7QM-2XPB, 3.2 MB");
  assert.deepEqual(message.blocks, [
    { type: "section", text: { type: "mrkdwn", text: ":lock: *Private bundle* · `K7QM-2XPB` · 3.2 MB" } },
    { type: "context", elements: [{ type: "mrkdwn", text: "MacBook Pro (16-inch, 2021) · installation `2569cc` · attrapp `96d15ad` · "
      + "kept 30 days\n`python3 collector/deploy.py --bundle K7QM-2XPB` fetches it" }] },
  ]);
  slackTakes(message);
});

// GitHub's events as its webhook sends them, signed with the secret it was given.
const SECRET = "0123456789abcdef".repeat(4);
const event = (name, payload, secret = SECRET) => {
  const body = JSON.stringify(payload);
  return new Request("https://collector.example/github", { method: "POST", body,
    headers: { "x-github-event": name, "x-hub-signature-256": `sha256=${createHmac("sha256", secret).update(body).digest("hex")}` } });
};
const ISSUE = { action: "opened", repository: { full_name: "everlof/attrapp" }, issue: { number: 7, title: "Light device <!channel> & boot",
  html_url: "https://github.com/everlof/attrapp/issues/7", user: { login: "somebody" }, body: "It broke when\n\nthe device booted." } };

test("GitHub's signed word of an opened issue is told to Slack, and nothing unsigned is", async () => {
  const played = database();
  const env = { ...played, GITHUB_SECRET: SECRET, SLACK_WEBHOOK: "https://hooks.example/x" };
  const told = [];
  const statuses = [];
  const posted = await slack(async () => {
    for (const request of [event("ping", { zen: "Keep it logically awesome." }), event("issues", ISSUE), event("issues", { ...ISSUE, action: "closed" }),
      event("issues", ISSUE, "f".repeat(64)),
      new Request("https://collector.example/github", { method: "POST", body: JSON.stringify(ISSUE), headers: { "x-github-event": "issues" } })]) {
      statuses.push((await worker.fetch(request, env, { waitUntil: (promise) => told.push(promise) })).status);
    }
    await Promise.all(told);
  });
  assert.deepEqual(statuses, [200, 202, 202, 401, 401]);
  assert.deepEqual(posted, [["https://hooks.example/x", opened(ISSUE)]]);
  assert.equal((await worker.fetch(event("issues", ISSUE), database(), { waitUntil() {} })).status, 503);
  assert.equal(played.kept.length + played.bundles.length, 0);
});

test("an opened issue's message links only GitHub's addresses, and escapes Slack's markup", () => {
  const message = opened(ISSUE);
  assert.equal(message.text, "New issue #7 in everlof/attrapp: Light device &lt;!channel&gt; &amp; boot");
  assert.deepEqual(message.blocks, [
    { type: "section", text: { type: "mrkdwn", text: ":ticket: *New issue* in everlof/attrapp · "
      + "<https://github.com/everlof/attrapp/issues/7|#7 Light device &lt;!channel&gt; &amp; boot>" } },
    { type: "section", text: { type: "mrkdwn", text: "It broke when the device booted." } },
    { type: "context", elements: [{ type: "mrkdwn", text: "opened by <https://github.com/somebody|somebody>" }] },
  ]);
  const odd = opened({ issue: { number: 8, title: "x", html_url: "https://elsewhere.example/|<!here>", user: { login: "a b" }, body: "" } });
  assert.deepEqual(odd.blocks, [
    { type: "section", text: { type: "mrkdwn", text: ":ticket: *New issue* in the repository · #8 x" } },
    { type: "context", elements: [{ type: "mrkdwn", text: "opened on GitHub" }] },
  ]);
  slackTakes(message);
  slackTakes(odd);
});
