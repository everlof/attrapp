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

// One report as a line: the version, the Mac, what was done, and by which agents. Every text in it is a word or a number of
// the report's own.
export function line(report) {
  const mac = report.mac ?? {};
  const calls = report.calls ?? {};
  return escaped([
    `*attrapp* ${report.attrapp?.commit ?? "?"} of ${report.attrapp?.date ?? "?"}`
      + (report.update?.behind ? `, ${report.update.behind} ${report.update.behind === 1 ? "commit" : "commits"} behind` : "") + (report.update?.auto ? ", updates itself" : ""),
    [mac.model, mac.memoryGB && `${mac.memoryGB} GB`, mac.macOS && `macOS ${mac.macOS}`, mac.xcode && `Xcode ${mac.xcode}`].filter(Boolean).join(" "),
    `${calls.total ?? 0} simctl calls in ${Math.round((report.hours ?? 168) / 24)} days, ${sum(calls.madeLight)} devices made light, `
      + `${sum(calls.ownFaults)} faults of attrapp's own`,
    agents(report).length ? `agents ${agents(report).map((name) => name + ((report.callers[name].versions ?? []).length
      ? " " + report.callers[name].versions.join("/") : "")).join(", ")}` : null,
    `installation ${report.installation.slice(0, 6)}`,
  ].filter(Boolean).join(" · "));
}

// The week in one message, from the newest report of each installation that sent one.
export function digest(reports) {
  const newest = new Map(reports.map((report) => [report.installation, report]));
  const all = [...newest.values()];
  if (!all.length) return "*attrapp* this week: no Mac sent a report.";
  const tally = (names) => {
    const found = {};
    for (const name of names.filter(Boolean)) found[name] = (found[name] ?? 0) + 1;
    return Object.entries(found).sort((one, other) => other[1] - one[1]).map(([name, count]) => `${name} ×${count}`).join(", ");
  };
  return escaped([
    `*attrapp* this week: ${all.length} ${all.length === 1 ? "Mac" : "Macs"} sent a report`,
    `${all.reduce((total, report) => total + (report.calls?.total ?? 0), 0)} simctl calls, `
      + `${all.reduce((total, report) => total + sum(report.calls?.madeLight), 0)} devices made light, `
      + `${all.reduce((total, report) => total + sum(report.calls?.ownFaults), 0)} faults of attrapp's own`,
    `versions ${tally(all.map((report) => report.attrapp?.commit))}`,
    `Xcode ${tally(all.map((report) => report.mac?.xcode))}`,
    all.some((report) => agents(report).length) ? `agents ${tally(all.flatMap(agents))}` : null,
    `${all.filter((report) => report.update?.auto).length} of them update by themselves`,
  ].filter(Boolean).join(" · "));
}
