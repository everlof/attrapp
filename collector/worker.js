// attrapp's collector: it takes the weekly report that `attrapp health --report` prints, from the Macs whose owners turned
// stats.send on, and keeps it. Of a request it reads the body and nothing else, so no IP address and no header is kept, and
// of the time it came only the day. README.md has what it keeps, and how it is put on Cloudflare.
import { MOST, digest, line, wrong } from "./report.js";

const TEXT = { "content-type": "text/plain; charset=utf-8" };
const ABOUT = "attrapp's collector. POST /report takes what `attrapp health --report` prints: counts, versions and words from fixed "
  + "lists. It keeps the report and the day it came, and no IP address. https://github.com/everlof/attrapp/tree/main/collector\n";

// The address is public, so what one sender can cost is bounded: Slack hears of an installation's first report of a day
// only, and of no more than LOUDEST a day; a day takes no more than MOST_A_DAY installations, the rest wait for the next.
const LOUDEST = 20;
const MOST_A_DAY = 500;

const answer = (status, text) => new Response(text + "\n", { status, headers: TEXT });

export default {
  async fetch(request, env, ctx) {
    const { pathname } = new URL(request.url);
    if (request.method === "GET" && pathname === "/") return answer(200, ABOUT.trim());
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
    const { n: today } = await env.DB.prepare("SELECT COUNT(*) AS n FROM reports WHERE day = ?1").bind(day).first();
    const made = await env.DB.prepare("INSERT INTO reports (day, installation, version, body) SELECT ?1, ?2, ?3, ?4 "
      + "WHERE (SELECT COUNT(*) FROM reports WHERE day = ?1) < ?5 ON CONFLICT (day, installation) DO NOTHING")
      .bind(...values, MOST_A_DAY).run();
    if (!made.meta.changes) {
      const again = await env.DB.prepare("UPDATE reports SET version = ?3, body = ?4 WHERE day = ?1 AND installation = ?2").bind(...values).run();
      if (!again.meta.changes) return answer(429, "enough reports today; send it tomorrow");
      return answer(201, "kept");
    }
    if (env.SLACK_WEBHOOK && today < LOUDEST) ctx.waitUntil(say(env, line(report)));
    return answer(201, "kept");
  },

  // The week's message, at the times deploy.py names.
  async scheduled(event, env, ctx) {
    if (!env.SLACK_WEBHOOK) return;
    // The seven days before now's, now's among them: the day a week ago was the last message's.
    const since = new Date(Date.now() - 7 * 86400e3).toISOString().slice(0, 10);
    const { results } = await env.DB.prepare("SELECT body FROM reports WHERE day > ?1 ORDER BY day").bind(since).all();
    ctx.waitUntil(say(env, digest(results.map((row) => JSON.parse(row.body)))));
  },
};

async function say(env, text) {
  const said = await fetch(env.SLACK_WEBHOOK, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ text }) });
  const back = await said.text();
  if (!said.ok) console.log(`Slack answered ${said.status}: ${back.slice(0, 200)}`);   // in the worker's log on Cloudflare
}
