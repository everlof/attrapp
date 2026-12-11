// attrapp's collector: it takes the weekly report that `attrapp health --report` prints, from the Macs whose owners turned
// stats.send on, and keeps it. Of a report's request it reads the body and its length and nothing else, so no IP address and
// no header is kept, and of the time it came only the day. It keeps a private bundle that a Mac's owner chose to send for
// DAYS days, and tells Slack of each one, and of each issue opened in the project's repository. README.md has what it keeps,
// and how it is put on Cloudflare.
import { MOST, bundled, opened, post, week, wrong } from "./report.js";

const TEXT = { "content-type": "text/plain; charset=utf-8" };
const ABOUT = "attrapp's collector. POST /report takes what `attrapp health --report` prints: counts, versions and words from fixed "
  + "lists. It keeps the report and the day it came, and no IP address. POST /bundle takes the zip that `attrapp health --bundle "
  + "--send` makes, and keeps it 30 days for the project's maintainer alone. https://github.com/everlof/attrapp/tree/main/collector\n";

// The address is public, so what one sender can cost is bounded: Slack hears of an installation's first report of a day
// only, and of no more than LOUDEST a day; a day takes no more than MOST_A_DAY installations, the rest wait for the next.
const LOUDEST = 20;
const MOST_A_DAY = 500;
// A bundle is kept DAYS days and is no larger than LARGEST bytes, which KV takes as one value. A day takes no more than
// BUNDLES_A_DAY of them, and all that are kept no more than ROOM bytes, below the gigabyte KV has without a paid plan.
const DAYS = 30;
const LARGEST = 24 * 2 ** 20;
const BUNDLES_A_DAY = 20;
const ROOM = 900 * 2 ** 20;
// GitHub's events are small: an issue's text is no more than 65536 characters.
const EVENT_MOST = 512 * 1024;

const answer = (status, text) => new Response(text + "\n", { status, headers: TEXT });

export default {
  async fetch(request, env, ctx) {
    const { pathname } = new URL(request.url);
    if (request.method === "GET" && pathname === "/") return answer(200, ABOUT.trim());
    if (pathname === "/bundle") return bundle(request, env, ctx);
    if (pathname === "/github") return github(request, env, ctx);
    if (pathname !== "/report") return answer(404, "not here");
    if (request.method !== "POST") return answer(405, "POST a report");
    if (Number(request.headers.get("content-length")) > MOST) return answer(413, "too long for a report");
    const body = await request.text();
    if (body.length > MOST) return answer(413, "too long for a report");
    let report;
    try {
      report = JSON.parse(body);
    } catch {
      return answer(400, "not JSON");
    }
    const why = wrong(report);
    if (why) return answer(422, why);
    // One row a day for each installation: a second report that day takes the first one's place, and is not said again.
    const day = new Date().toISOString().slice(0, 10);
    const values = [day, report.installation, report.attrapp?.commit ?? null, JSON.stringify(report)];
    const made = await env.DB.prepare("INSERT INTO reports (day, installation, version, body) SELECT ?1, ?2, ?3, ?4 "
      + "WHERE (SELECT COUNT(*) FROM reports WHERE day = ?1) < ?5 ON CONFLICT (day, installation) DO NOTHING")
      .bind(...values, MOST_A_DAY).run();
    if (!made.meta.changes) {
      const again = await env.DB.prepare("UPDATE reports SET version = ?3, body = ?4 WHERE day = ?1 AND installation = ?2").bind(...values).run();
      if (!again.meta.changes) return answer(429, "enough reports today; send it tomorrow");
      return answer(201, "kept");
    }
    // Slack hears of the day's first LOUDEST rows, by the row's own place, counted once it is made: rows are numbered as
    // they are made, so reports that come at once each have their own. A count read before the insert let forty of them
    // through at once.
    if (env.SLACK_WEBHOOK) {
      const { n: place } = await env.DB.prepare("SELECT COUNT(*) AS n FROM reports WHERE day = ?1 AND rowid <= "
        + "(SELECT rowid FROM reports WHERE day = ?1 AND installation = ?2)").bind(day, report.installation).first();
      if (place > LOUDEST) return answer(201, "kept");
      const { n: before } = await env.DB.prepare("SELECT COUNT(*) AS n FROM reports WHERE installation = ?1 AND day < ?2")
        .bind(report.installation, day).first();
      ctx.waitUntil(say(env, post(report, before)));
    }
    return answer(201, "kept");
  },

  // The week's message, at the times deploy.py names.
  async scheduled(event, env, ctx) {
    if (!env.SLACK_WEBHOOK) return;
    // The seven days before now's, now's among them: the day a week ago was the last message's.
    const since = new Date(Date.now() - 7 * 86400e3).toISOString().slice(0, 10);
    const { results } = await env.DB.prepare("SELECT body FROM reports WHERE day > ?1 ORDER BY day").bind(since).all();
    const { results: earlier } = await env.DB.prepare("SELECT DISTINCT installation FROM reports WHERE day <= ?1").bind(since).all();
    ctx.waitUntil(say(env, week(results.map((row) => JSON.parse(row.body)), new Set(earlier.map((row) => row.installation)))));
  },
};

// A bundle as `attrapp health --bundle --send` sends it: the zip as the body, and in the address the installation's number,
// attrapp's commit and the Mac's model, each held to its shape. It holds command lines, folders and names, which its owner
// agreed to send, so it is kept apart from the reports under a code of its own, the sender is given the code to name it in
// an issue, and only the account's API token reads it back (deploy.py --bundle CODE). Slack hears that it came.
async function bundle(request, env, ctx) {
  if (request.method !== "POST") return answer(405, "POST a bundle");
  if (!env.BUNDLES) return answer(503, "this collector keeps no bundles");
  const given = new URL(request.url).searchParams;
  const installation = given.get("installation") ?? "";
  const version = given.get("commit") || null;
  const model = given.get("model") || null;
  if (!/^[0-9a-f]{16}$/.test(installation)) return answer(422, "a bundle has its installation's number");
  if (version !== null && !/^[0-9a-f]{7,40}$/.test(version)) return answer(422, "a commit is 7 to 40 hexadecimal digits");
  if (model !== null && !/^[A-Za-z]+\d+,\d+$/.test(model)) return answer(422, "a model is as Mac16,5");
  if (Number(request.headers.get("content-length")) > LARGEST) return answer(413, "too large for a bundle");
  const body = await request.arrayBuffer();
  if (body.byteLength > LARGEST) return answer(413, "too large for a bundle");
  if (!zipped(body)) return answer(415, "a bundle is a zip file");
  const day = new Date().toISOString().slice(0, 10);
  const since = new Date(Date.now() - DAYS * 86400e3).toISOString().slice(0, 10);
  const { n: today } = await env.DB.prepare("SELECT COUNT(*) AS n FROM bundles WHERE day = ?1").bind(day).first();
  if (today >= BUNDLES_A_DAY) return answer(429, "enough bundles today; send it tomorrow");
  const { n: held } = await env.DB.prepare("SELECT COALESCE(SUM(bytes), 0) AS n FROM bundles WHERE day > ?1").bind(since).first();
  if (held + body.byteLength > ROOM) return answer(507, "no room for another bundle now");
  // The counts above give the answer; the row, made only while both still hold, is what bounds bundles that come at once.
  const code = drawn();
  const made = await env.DB.prepare("INSERT INTO bundles (code, day, installation, version, model, bytes) SELECT ?1, ?2, ?3, ?4, ?5, ?6 "
    + "WHERE (SELECT COUNT(*) FROM bundles WHERE day = ?2) < ?7 AND (SELECT COALESCE(SUM(bytes), 0) FROM bundles WHERE day > ?8) + ?6 <= ?9")
    .bind(code, day, installation, version, model, body.byteLength, BUNDLES_A_DAY, since, ROOM).run();
  if (!made.meta.changes) return answer(429, "enough bundles today; send it tomorrow");
  try {
    await env.BUNDLES.put(code, body, { expirationTtl: DAYS * 86400 });
  } catch (fault) {
    await env.DB.prepare("DELETE FROM bundles WHERE code = ?1").bind(code).run();
    throw fault;
  }
  if (env.SLACK_WEBHOOK) ctx.waitUntil(say(env, bundled({ code, bytes: body.byteLength, installation, version, model, days: DAYS })));
  return new Response(JSON.stringify({ code, days: DAYS, bytes: body.byteLength }) + "\n",
    { status: 201, headers: { "content-type": "application/json; charset=utf-8" } });
}

// A zip file starts with a local file header, "PK\3\4"; a bundle is never an empty zip.
const zipped = (body) => {
  const start = new Uint8Array(body, 0, Math.min(4, body.byteLength));
  return start.length === 4 && start[0] === 0x50 && start[1] === 0x4b && start[2] === 3 && start[3] === 4;
};

// A bundle's code: eight of 32 letters and digits that cannot be taken for one another, as "K7QM-2XPB". It names the bundle
// and opens nothing.
const LETTERS = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ";
const drawn = () => {
  const letters = Array.from(crypto.getRandomValues(new Uint8Array(8)), (n) => LETTERS[n % 32]).join("");
  return `${letters.slice(0, 4)}-${letters.slice(4)}`;
};

// GitHub's word of an event in the repository whose webhook names this address (deploy.py --github), signed with the secret
// both were given. Of it the collector reads the body, the event's name and the signature, keeps nothing, and tells Slack of
// an issue that was opened.
async function github(request, env, ctx) {
  if (request.method !== "POST") return answer(405, "POST an event");
  if (!env.GITHUB_SECRET) return answer(503, "this collector takes no events");
  if (Number(request.headers.get("content-length")) > EVENT_MOST) return answer(413, "too long for an event");
  const body = await request.arrayBuffer();
  if (body.byteLength > EVENT_MOST) return answer(413, "too long for an event");
  if (!(await signed(env.GITHUB_SECRET, body, request.headers.get("x-hub-signature-256")))) return answer(401, "not signed with the secret");
  const event = request.headers.get("x-github-event");
  if (event === "ping") return answer(200, "pong");
  let payload;
  try {
    payload = JSON.parse(new TextDecoder().decode(body));
  } catch {
    return answer(400, "not JSON");
  }
  if (event !== "issues" || payload?.action !== "opened") return answer(202, "nothing to say");
  if (env.SLACK_WEBHOOK) ctx.waitUntil(say(env, opened(payload)));
  return answer(202, "said");
}

// Whether `signature` is GitHub's HMAC-SHA256 of the body with the secret; crypto.subtle compares in constant time.
async function signed(secret, body, signature) {
  const hex = /^sha256=([0-9a-f]{64})$/.exec(signature ?? "")?.[1];
  if (!hex) return false;
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["verify"]);
  return crypto.subtle.verify("HMAC", key, Uint8Array.from(hex.match(/../g), (pair) => parseInt(pair, 16)), body);
}

// A message of post(), week(), bundled() or opened(): Slack shows its blocks, and its text where blocks cannot be shown, as
// in a notification.
async function say(env, message) {
  const said = await fetch(env.SLACK_WEBHOOK, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(message) });
  const back = await said.text();
  if (!said.ok) console.log(`Slack answered ${said.status}: ${back.slice(0, 200)}`);   // in the worker's log on Cloudflare
}
