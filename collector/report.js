// How the collector holds a report to the lists of scripts/health.py, and what it says of one, and of a week, in Slack.
import vocabulary from "./words.js";

const FIELDS = new Set(vocabulary.fields);
const WORDS = new Set(vocabulary.words);
const SHAPES = vocabulary.shapes.map((shape) => new RegExp(`^(?:${shape})$`));
export const MOST = 64 * 1024;
const DEEPEST = 8;

export function known(text) {
  return WORDS.has(text) || SHAPES.some((shape) => shape.test(text));
}

// Why `report` is not a report that attrapp made, or null where it is one. `fit` in health.py writes every text that is
// none of the words as "other" before a report leaves the Mac, so a report with another text in it, or with a key that is
// neither a field's name nor a word, was not made by attrapp, and it is not kept.
export function wrong(report) {
  if (report === null || typeof report !== "object" || Array.isArray(report)) return "a report is a JSON object";
  if (report.report !== vocabulary.format) return `a report of format ${vocabulary.format} is taken`;
  if (typeof report.installation !== "string" || !/^[0-9a-f]{16}$/.test(report.installation)) return "a report has its installation's number";
  return held(report, "report", 0) || REPORT(report, "report");
}

// Vocabulary alone cannot distinguish a count from an object or a versions array from a scalar. Check the
// format's structure before storage, so every accepted report can also be rendered by line() and digest().
// Fields added during format 1 are optional; when present they must have the type health.py writes.
const typed = (name, accepts) => (value, path) => accepts(value) ? null : `${path} must be ${name}`;
const text = typed("text", (value) => typeof value === "string");
const boolean = typed("a boolean", (value) => typeof value === "boolean");
const number = typed("a nonnegative number", (value) => Number.isFinite(value) && value >= 0);
const integer = typed("an integer", Number.isSafeInteger);
const count = typed("a nonnegative integer", (value) => Number.isSafeInteger(value) && value >= 0);
const nullable = (check) => (value, path) => value === null ? null : check(value, path);
const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const array = (check) => (value, path) => {
  if (!Array.isArray(value)) return `${path} must be an array`;
  return value.map((item, index) => check(item, `${path}[${index}]`)).find(Boolean) || null;
};
const mapping = (check) => (value, path) => {
  if (!object(value)) return `${path} must be an object`;
  return Object.entries(value).map(([key, item]) => check(item, `${path}.${key}`)).find(Boolean) || null;
};
const shape = (fields) => (value, path) => {
  if (!object(value)) return `${path} must be an object`;
  for (const [key, item] of Object.entries(value)) {
    if (!Object.hasOwn(fields, key)) return `${path} has an unexpected field`;
    const why = fields[key](item, `${path}.${key}`);
    if (why) return why;
  }
  return null;
};
const counts = mapping(count);
const REPORT = shape({
  report: count, installation: text, hours: number,
  attrapp: shape({ commit: nullable(text), date: nullable(text), changed: boolean }),
  mac: shape({ macOS: nullable(text), model: nullable(text), memoryGB: nullable(number), cores: nullable(count),
    xcode: nullable(text), runtimes: array(text) }),
  standIn: shape({ installed: boolean, firstOnPath: boolean, thisCopy: boolean, journalOn: boolean, days: nullable(number) }),
  settings: nullable(shape({ override: boolean, seconds: integer, journal: boolean, recorder: boolean, route: text,
    sharedStatusBar: boolean, sharedLog: boolean, sharedHeavy: integer, light: text, lightAround: boolean,
    lightNote: boolean, sharedNote: boolean, lightKeyboard: boolean, lightNotifications: boolean,
    lightNotificationAnswer: text, lightLazy: boolean, lightIdleExit: integer, lightWatch: boolean, lightPermissionAnswer: text })),
  calls: shape({ total: count, answers: counts,
    commands: mapping(shape({ calls: count, answers: counts, ownFaults: count, refusedBySimctl: count })),
    ownFaults: counts, crashes: counts, failed: counts, failedErrors: counts, unsupported: counts, unsupportedSpawn: counts,
    refusedBySimctl: count, handedOnSeconds: nullable(shape({ typical: number, slowestTenth: number })), madeLight: counts, lightErrors: count }),
  callers: mapping(shape({ calls: count, versions: array(text) })),
  devices: shape({ seen: count, ways: counts, whys: counts, madeTheSimulatorsOwnBy: counts, sharedDeviceCameUp: count }),
  coreSimulator: nullable(shape({ simctlConnected: count, throughTheStandIn: count, around: count, programs: counts, boots: counts, shutdowns: counts })),
  runningNow: array(shape({ level: text, megabytes: number, processes: nullable(count), model: nullable(text), runtime: nullable(text) })),
  update: shape({ auto: boolean, behind: nullable(count), updated: count }), stats: shape({ send: boolean }), attrappCommands: counts,
});

function held(value, path, depth) {
  if (depth > DEEPEST) return `${path} is nested too deep`;
  if (value === null || typeof value === "boolean") return null;
  if (typeof value === "number") return Number.isFinite(value) ? null : `${path} is not a number`;
  if (typeof value === "string") return known(value) ? null : `${path} holds a text that is none of the words`;
  if (Array.isArray(value)) {
    for (let index = 0; index < value.length; index++) {
      const found = held(value[index], `${path}[${index}]`, depth + 1);
      if (found) return found;
    }
    return null;
  }
  for (const [key, inner] of Object.entries(value)) {
    if (!FIELDS.has(key) && !known(key)) return `${path} holds a key that is none of the words`;
    const found = held(inner, `${path}.${key}`, depth + 1);
    if (found) return found;
  }
  return null;
}

const sum = (counts) => Object.values(counts ?? {}).reduce((total, count) => total + (Number.isFinite(count) ? count : 0), 0);
const escaped = (text) => text.replace(/[&<>]/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[character]);
const agents = (report) => Object.keys(report.callers ?? {}).filter((name) => name !== "a shell" && name !== "other");

// Apple's names for its Macs with Apple silicon, by model identifier, as its "Identify your Mac model" pages give them
// (read 9 December 2026). Another identifier is shown as it is.
const MACS = Object.fromEntries(Object.entries({
  "MacBook Pro (13-inch, M1, 2020)": "MacBookPro17,1",
  "MacBook Pro (14-inch, 2021)": "MacBookPro18,3 MacBookPro18,4",
  "MacBook Pro (16-inch, 2021)": "MacBookPro18,1 MacBookPro18,2",
  "MacBook Pro (13-inch, M2, 2022)": "Mac14,7",
  "MacBook Pro (14-inch, 2023)": "Mac14,5 Mac14,9",
  "MacBook Pro (16-inch, 2023)": "Mac14,6 Mac14,10",
  "MacBook Pro (14-inch, Nov 2023)": "Mac15,3 Mac15,6 Mac15,8 Mac15,10",
  "MacBook Pro (16-inch, Nov 2023)": "Mac15,7 Mac15,9 Mac15,11",
  "MacBook Pro (14-inch, 2024)": "Mac16,1 Mac16,6 Mac16,8",
  "MacBook Pro (16-inch, 2024)": "Mac16,5 Mac16,7",
  "MacBook Pro (14-inch, M5)": "Mac17,2",
  "MacBook Pro (14-inch, M5 Pro or M5 Max)": "Mac17,7 Mac17,9",
  "MacBook Pro (16-inch, M5 Pro or M5 Max)": "Mac17,6 Mac17,8",
  "MacBook Pro (14-inch PROLED XDR, M5 Pro or M5 Max)": "Mac17,11 Mac17,13",
  "MacBook Pro (16-inch PROLED XDR, M5 Pro or M5 Max)": "Mac17,10 Mac17,12",
  "MacBook Pro (14-inch, M6)": "Mac18,1",
  "MacBook Air (M1, 2020)": "MacBookAir10,1",
  "MacBook Air (M2, 2022)": "Mac14,2",
  "MacBook Air (15-inch, M2, 2023)": "Mac14,15",
  "MacBook Air (13-inch, M3, 2024)": "Mac15,12",
  "MacBook Air (15-inch, M3, 2024)": "Mac15,13",
  "MacBook Air (13-inch, M4, 2025)": "Mac16,12",
  "MacBook Air (15-inch, M4, 2025)": "Mac16,13",
  "MacBook Air (13-inch, M5)": "Mac17,3",
  "MacBook Air (15-inch, M5)": "Mac17,4",
  "Mac mini (M1, 2020)": "Macmini9,1",
  "Mac mini (2023)": "Mac14,3 Mac14,12",
  "Mac mini (2024)": "Mac16,10 Mac16,11",
  "Mac mini (M5 Pro)": "Mac17,16",
  "Mac mini (M6)": "Mac18,5",
  "iMac (24-inch, M1, 2021)": "iMac21,1 iMac21,2",
  "iMac (24-inch, 2023, Two ports)": "Mac15,4",
  "iMac (24-inch, 2023, Four ports)": "Mac15,5",
  "iMac (24-inch, 2024, Two ports)": "Mac16,2",
  "iMac (24-inch, 2024, Four ports)": "Mac16,3",
  "iMac (24-inch, M6, Two ports)": "Mac18,3",
  "iMac (24-inch, M6, Four ports)": "Mac18,4",
  "Mac Studio (2022)": "Mac13,1 Mac13,2",
  "Mac Studio (2023)": "Mac14,13 Mac14,14",
  "Mac Studio (2025)": "Mac15,14 Mac16,9",
  "Mac Studio (M5 Max)": "Mac17,14",
  "Mac Studio (M5 Ultra)": "Mac17,15",
  "Mac Pro (2023)": "Mac14,8",
}).flatMap(([name, identifiers]) => identifiers.split(" ").map((identifier) => [identifier, name])));

// The agents by the names their makers give them.
const AGENTS = { "claude-code": "Claude Code", codex: "Codex", cursor: "Cursor", gemini: "Gemini", copilot: "Copilot", aider: "Aider", amp: "Amp" };

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const figure = (value) => String(Math.round(value ?? 0)).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
const plural = (n, one) => `${figure(n)} ${n === 1 ? one : one + "s"}`;
const dated = (day) => (/^\d{4}-\d\d-\d\d$/.test(day ?? "") ? `${MONTHS[Number(day.slice(5, 7)) - 1]} ${Number(day.slice(8))}` : null);
const machine = (model) => MACS[model] ?? model ?? "A Mac";
const faults = (report) => sum(report.calls?.ownFaults) + sum(report.calls?.crashes);
// The largest of `counts` by name, "other" left out: "empty 111 · slim 18".
const largest = (counts, joined = " · ", most = 3) => Object.entries(counts ?? {}).filter(([name, n]) => name !== "other" && n > 0)
  .sort((one, other) => other[1] - one[1]).slice(0, most).map(([name, n]) => `${name} ${figure(n)}`).join(joined);
// Names counted once each, the most frequent first: "MacBook Pro (16-inch, 2021) ×2".
const tally = (names, joined = " · ", most = 4) => {
  const found = new Map();
  for (const name of names.filter(Boolean)) found.set(name, (found.get(name) ?? 0) + 1);
  const sorted = [...found].sort((one, other) => other[1] - one[1]);
  return sorted.slice(0, most).map(([name, n]) => name + (n > 1 ? ` ×${n}` : ""))
    .concat(sorted.length > most ? [`and ${sorted.length - most} more`] : []).join(joined);
};
const section = (text) => ({ type: "section", text: { type: "mrkdwn", text } });
const context = (text) => ({ type: "context", elements: [{ type: "mrkdwn", text }] });
// Named values two to a row, each row a section of its own, so that Slack puts space between the rows.
const fields = (pairs) => pairs.flatMap((_, index) => (index % 2 ? [] : [{ type: "section",
  fields: pairs.slice(index, index + 2).map(([name, value]) => ({ type: "mrkdwn", text: `*${name}*\n${value}` })) }]));

// One report as a Slack message: the Mac by Apple's name for it, what attrapp did there and for which agents, its version,
// and attrapp's own faults. Every text in it is a word or a number of the report's own, or a name of this file's, and
// goes through escaped() before Slack's markup is put round it. `before` is the number of earlier days the installation
// sent a report on: on none, it is a new Mac.
export function post(report, before = 0) {
  const mac = report.mac ?? {};
  const calls = report.calls ?? {};
  const update = report.update ?? {};
  const named = escaped(machine(mac.model));
  const made = sum(calls.madeLight);
  const days = Math.max(1, Math.round((report.hours ?? 168) / 24));
  const typical = calls.handedOnSeconds?.typical;
  const added = typical == null ? null : typical < 0.001 ? "attrapp adds under 1 ms" : `attrapp adds ${Math.round(typical * 1000)} ms`;
  const version = [report.attrapp?.commit && `\`${escaped(report.attrapp.commit)}\``, dated(report.attrapp?.date)].filter(Boolean).join(" · ");
  const behind = update.behind === 0 ? "up to date" : update.behind > 0 ? `${plural(update.behind, "commit")} behind` : null;
  const agentsOf = agents(report).map((name) => [AGENTS[name] ?? name, ...(report.callers[name].versions ?? [])].join(" ")
    + ` · ${plural(report.callers[name].calls, "call")}`);
  const unsupported = sum(calls.unsupported);
  return {
    text: escaped(`${before ? "" : "New Mac: "}${machine(mac.model)}: ${plural(made, "device")} made light, ${figure(calls.total)} simctl calls`),
    blocks: [
      section(before ? `:bar_chart: *${named}*` : `:wave: *New Mac* · ${named}`),
      context(escaped([mac.memoryGB && `${mac.memoryGB} GB`, mac.cores && `${mac.cores} cores`, mac.macOS && `macOS ${mac.macOS}`,
        mac.xcode && `Xcode ${mac.xcode}`, ...(mac.runtimes ?? [])].filter(Boolean).join(" · ") || "Nothing more is known of it")),
      ...fields([
        ["Made light", escaped([plural(made, "device"), largest(calls.madeLight)].filter(Boolean).join("\n"))],
        ["simctl calls", escaped([`${figure(calls.total)} in ${plural(days, "day")}`, added].filter(Boolean).join("\n"))],
        ["Agents", escaped(agentsOf.join("\n")) || "none"],
        ["attrapp", [version || "unknown", escaped([behind, update.auto ? "updates itself" : "updates by hand"].filter(Boolean).join(" · "))].join("\n")],
        ["Devices", escaped([`${figure(report.devices?.seen)} seen`, largest(report.devices?.ways)].filter(Boolean).join("\n"))],
        ["attrapp commands", escaped(largest(report.attrappCommands)) || "none"],
      ]),
      context([faults(report) ? `:warning: ${escaped(plural(faults(report), "fault"))} of attrapp's own` : ":white_check_mark: No faults of attrapp's own",
        unsupported ? escaped(`${figure(unsupported)} calls unsupported (${largest(calls.unsupported, ", ")})`) : null,
        `installation \`${escaped(report.installation.slice(0, 6))}\``].filter(Boolean).join(" · ")),
    ],
  };
}

// The week in one message, from the newest report of each installation that sent one. `before` holds the installations
// that had sent one before the week, so the others are new.
export function week(reports, before = new Set()) {
  const all = [...new Map(reports.map((report) => [report.installation, report])).values()];
  if (!all.length) return { text: "attrapp this week: no Mac sent a report.", blocks: [section(":calendar: *attrapp this week*: no Mac sent a report.")] };
  const total = (counted) => all.reduce((sofar, report) => sofar + counted(report), 0);
  const fresh = all.filter((report) => !before.has(report.installation)).length;
  const macs = plural(all.length, "Mac") + (fresh ? `, ${figure(fresh)} new` : "");
  const made = total((report) => sum(report.calls?.madeLight));
  const faulty = all.filter((report) => faults(report)).length;
  return {
    text: escaped(`attrapp this week: ${macs}, ${plural(made, "device")} made light`),
    blocks: [
      section(`:calendar: *attrapp this week* · ${escaped(macs)}`),
      ...fields([
        ["Made light", escaped(plural(made, "device"))],
        ["simctl calls", escaped(figure(total((report) => report.calls?.total ?? 0)))],
        ["Agents", escaped(tally(all.flatMap((report) => agents(report).map((name) => AGENTS[name] ?? name)))) || "none"],
        ["Versions", tally(all.map((report) => report.attrapp?.commit && `\`${escaped(report.attrapp.commit)}\``), "\n") || "unknown"],
        ["Macs", escaped(tally(all.map((report) => machine(report.mac?.model)), "\n"))],
        ["Updates itself", escaped(`${figure(all.filter((report) => report.update?.auto).length)} of ${plural(all.length, "Mac")}`)],
      ]),
      context([faulty ? `:warning: ${escaped(plural(total(faults), "fault"))} of attrapp's own, on ${escaped(plural(faulty, "Mac"))}`
        : ":white_check_mark: No faults of attrapp's own", escaped(tally(all.map((report) => report.mac?.xcode && `Xcode ${report.mac.xcode}`)))]
        .filter(Boolean).join(" · ")),
    ],
  };
}

// A bundle that came: its code, its size, and the Mac, installation and attrapp it came from, as the worker checked them.
// Never what it holds: that is read only with the account's token.
export function bundled({ code, bytes, installation, version, model, days }) {
  const size = `${(bytes / 2 ** 20).toFixed(1)} MB`;
  const from = [model && machine(model), `installation \`${installation.slice(0, 6)}\``, version && `attrapp \`${version}\``,
    `kept ${plural(days, "day")}`].filter(Boolean).join(" · ");
  return {
    text: escaped(`A private bundle came: ${code}, ${size}`),
    blocks: [
      section(`:lock: *Private bundle* · \`${escaped(code)}\` · ${size}`),
      context(`${escaped(from)}\n\`python3 collector/deploy.py --bundle ${escaped(code)}\` fetches it`),
    ],
  };
}

// An issue opened in the repository whose webhook names the collector, as GitHub, which signed it, tells of it: its
// number, title and opener, and the start of what they wrote. Slack's markup in them is escaped, and a link is made only
// of an address of GitHub's.
export function opened(event) {
  const issue = event?.issue ?? {};
  const repository = typeof event?.repository?.full_name === "string" ? event.repository.full_name : "the repository";
  const number = Number.isSafeInteger(issue.number) ? `#${issue.number}` : "#?";
  const title = String(issue.title ?? "").replace(/\s+/g, " ").trim().slice(0, 150) || "no title";
  const link = /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/issues\/\d+$/.test(issue.html_url ?? "") ? issue.html_url : null;
  const login = /^[A-Za-z0-9-]{1,39}(\[bot\])?$/.test(issue.user?.login ?? "") ? issue.user.login : null;
  const words = String(issue.body ?? "").replace(/\s+/g, " ").trim();
  const start = words.length > 300 ? `${words.slice(0, 300)}…` : words;
  const named = `${number} ${escaped(title)}`;
  return {
    text: escaped(`New issue ${number} in ${repository}: ${title}`),
    blocks: [
      section(`:ticket: *New issue* in ${escaped(repository)} · ${link ? `<${link}|${named}>` : named}`),
      ...(start ? [section(escaped(start))] : []),
      context(login ? `opened by <https://github.com/${login}|${login}>` : "opened on GitHub"),
    ],
  };
}
