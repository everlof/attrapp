"""attrapp's numbers drawn for a person at a terminal. `attrapp stats` there shows how attrapp did on this Mac in the
last seven days, as the next report would hold them, and, on the Mac whose Keychain holds the collector's token, what
every Mac sent in the last 30 days (stats.collected). An agent, a pipe and `attrapp stats --json` get JSON instead.
Bars and sparklines are characters, in eighths of one; colour only at a terminal, and never where NO_COLOR is set."""
import concurrent.futures
import datetime
import os
import re
import shutil
import sys

import settings

# The widest a board is drawn, and the narrowest it is fitted to.
WIDEST, NARROWEST = 100, 56
EIGHTHS = "▏▎▍▌▋▊▉"
STEPS = "▁▂▃▄▅▆▇█"
# The parts of one bar, told apart without colour too, and their colours where there is colour.
SHADES, PALETTE = "█▓▒░", ("green", "yellow", "blue", "magenta")
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
STYLES = dict(bold="1", dim="2", red="31", green="32", yellow="33", blue="34", magenta="35", cyan="36")
# The answers to a call that are not attrapp doing what was asked, drawn apart.
WARNED = {"failed": "red", "no answer": "red", "unsupported": "yellow"}


class Pen:
    """ANSI styles where the board is coloured, else the text as it is."""

    def __init__(self, colour):
        self.colour = colour

    def __call__(self, text, *styles):
        if not (self.colour and styles and text):
            return text
        return f"\033[{';'.join(STYLES[style] for style in styles)}m{text}\033[0m"


def coloured(stream=None):
    """Whether a board for `stream` is coloured: at a terminal with colour, unless NO_COLOR says not (no-color.org)."""
    stream = stream or sys.stdout
    return stream.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"


def seen(text):
    """How many columns `text` takes, its styles left out: every character drawn here takes one."""
    return len(re.sub(r"\033\[[\d;]*m", "", text))


def fitted(text, width):
    """`text` cut to `width` columns, with an ellipsis where it was cut."""
    return text if len(text) <= width else text[:max(0, width - 1)] + "…"


def figure(value):
    return f"{round(value or 0):,}"


def day(text):
    """"2026-12-09" as "Dec 9", and "2026-12-09 23:52" as "Dec 9 23:52"."""
    try:
        return f"{MONTHS[int(text[5:7]) - 1]} {int(text[8:10])}{text[10:]}"
    except (TypeError, ValueError, IndexError):
        return str(text or "?")


def bar(value, most, width):
    """`value` of `most` as a bar at most `width` characters long, in eighths of one; any value above none shows."""
    if not (most and value and value > 0 and width > 0):
        return ""
    eighths = max(1, round(min(value, most) / most * width * 8))
    return "█" * (eighths // 8) + (EIGHTHS[eighths % 8 - 1] if eighths % 8 else "")


def sparkline(values):
    """A character for each value, the highest a full block; none a dot."""
    most = max(values, default=0)
    return "".join(STEPS[min(7, (8 * value - 1) // most)] if value > 0 else "·" for value in values)


def names():
    """Apple's names for its Macs by model identifier, and the agents by their makers' names, as collector/report.js has
    them for Slack, so that both name a Mac and an agent alike; ({}, {}) where that file is not there."""
    try:
        text = (settings.ROOT / "collector" / "report.js").read_text()
    except OSError:
        return {}, {}
    table = text.partition("const MACS")[2].partition("})")[0]
    macs = {identifier: name for name, identifiers in re.findall(r'^\s*"([^"]+)": "([^"]+)",?$', table, re.M)
            for identifier in identifiers.split()}
    agents = re.search(r"^const AGENTS = \{(.*)\};$", text, re.M)
    return macs, dict(re.findall(r'"?([\w-]+)"?: "([^"]+)"', agents.group(1))) if agents else {}


def largest(counts, room=None, most=6):
    """The largest of `counts` by name, as many as fit in `room`, and the rest as "other" last: "as simctl does 166 ·
    nothing to terminate 56 · other 74"."""
    found = sorted(((name, n) for name, n in (counts or {}).items() if n and name != "other"), key=lambda pair: -pair[1])
    for shown in range(min(most, len(found)), -1, -1):
        rest = sum(n for _, n in found[shown:]) + ((counts or {}).get("other") or 0)
        text = " · ".join([f"{name} {figure(n)}" for name, n in found[:shown]] + ([f"other {figure(rest)}"] if rest else []))
        if room is None or len(text) <= room:
            return text
    return fitted(text, room)


def joined(parts, room):
    """Parts joined by dots, as many whole ones as fit in `room`."""
    parts = [part for part in parts if part]
    for count in range(len(parts), 0, -1):
        text = " · ".join(parts[:count])
        if len(text) <= room:
            return text
    return fitted(parts[0], room) if parts else ""


def tally(names_seen, most=4):
    """Names counted once each, the most frequent first: "Claude Code ×2 · Codex"."""
    found = {}
    for name in filter(None, names_seen):
        found[name] = found.get(name, 0) + 1
    ordered = sorted(found.items(), key=lambda pair: -pair[1])
    return " · ".join([name + (f" ×{n}" if n > 1 else "") for name, n in ordered[:most]]
                      + ([f"and {len(ordered) - most} more"] if len(ordered) > most else []))


def heading(pen, width, title, aside=""):
    """A part's title, with what is said of it at the right where both fit on one line."""
    if aside and len(title) + 2 + len(aside) <= width:
        return [pen(title, "bold") + " " * (width - len(title) - len(aside)) + pen(aside, "dim")]
    return [pen(fitted(title, width), "bold")] + ([" " + pen(fitted(aside, width - 1), "dim")] if aside else [])


def tiles(pen, width, pairs):
    """Figures side by side, each over its name: the first look at a part."""
    across = max(2, min(len(pairs), (width - 1) // 15))
    column = (width - 1) // across
    lines = []
    for start in range(0, len(pairs), across):
        row = pairs[start:start + across]
        for index, style in ((0, "bold"), (1, "dim")):
            texts = [fitted(pair[index], column - 2) for pair in row]
            lines.append(" " + "".join(pen(text, style) + " " * (column - len(text)) for text in texts).rstrip())
    return lines


def rows(pen, width, items, unit="", total=None, style=lambda name: "cyan"):
    """Labelled bars to one scale, from (name, value) or (name, value, note): each followed by its value, its share of
    `total` where one is given, and its note."""
    items = [tuple(each) + ("",) * (3 - len(each)) for each in items if each[1]]
    if not items:
        return []
    label = min(22, max(len(name) for name, _, _ in items))
    values = [figure(value) + unit for _, value, _ in items]
    numbers = max(map(len, values))
    notes = max((len(note) + 2 for _, _, note in items if note), default=0)
    room = max(3, width - 3 - label - 2 - 1 - numbers - (5 if total else 0) - notes)
    most = max(value for _, value, _ in items)
    lines = []
    for (name, value, note), written in zip(items, values):
        drawn = bar(value, most, room)
        line = f"   {fitted(name, label).ljust(label)}  {pen(drawn, style(name))}{' ' * (room - len(drawn))} {written.rjust(numbers)}"
        if total:
            line += f" {round(100 * value / total):>3}%"
        lines.append(line + (f"  {pen(note, 'dim')}" if note else ""))
    return lines


def split(pen, width, counts):
    """Counts as one bar cut in their proportions, the largest first, with a key after it, or under it where there is
    no room beside it."""
    parts = sorted(((name, n) for name, n in counts.items() if n and n > 0), key=lambda part: -part[1])[:len(SHADES)]
    total = sum(n for _, n in parts)
    if not total:
        return []
    shades = "█" * len(SHADES) if pen.colour else SHADES                   # with colour, the colours tell the parts apart
    plain = " · ".join(f"{shades[index]} {name} {figure(n)}" for index, (name, n) in enumerate(parts))
    key = " · ".join(f"{pen(shades[index], PALETTE[index])} {name} {figure(n)}" for index, (name, n) in enumerate(parts))
    room, under = width - 3 - 2 - len(plain), None
    if room < 16:
        room, under = width - 3, "   " + (key if len(plain) <= width - 3 else fitted(plain, width - 3))
    sizes = [max(1, round(n / total * room)) for _, n in parts]
    while sum(sizes) > room:
        sizes[sizes.index(max(sizes))] -= 1
    while sum(sizes) < room:
        sizes[sizes.index(max(sizes))] += 1
    drawn = "   " + "".join(pen(shades[index] * size, PALETTE[index]) for index, size in enumerate(sizes))
    return [drawn + "  " + key] if under is None else [drawn, under]


def said(pen, width, items):
    """Named lines of words, the name in a column of its own, from (name, text) or (name, text, style): what has no
    figure worth a bar. A text may be counts by name, of which the largest are said, or parts, of which as many as fit.
    A name without words is left out."""
    items = [tuple(each) + (None,) * (3 - len(each)) for each in items if each[1]]
    if not items:
        return []
    label = max(len(name) for name, _, _ in items) + 2
    room = width - 1 - label
    words = lambda text: largest(text, room) if isinstance(text, dict) else joined(text, room) if isinstance(text, list) else fitted(text, room)
    return [" " + pen(name.ljust(label), "dim") + pen(words(text), *filter(None, [style])) for name, text, style in items]


def faults(report):
    """attrapp's own faults in a report, its crashes among them, as the collector's Slack messages count them."""
    calls = report.get("calls") or {}
    return sum((calls.get("ownFaults") or {}).values()) + sum((calls.get("crashes") or {}).values())


def this_mac(report, status, known, pen, width):
    """How attrapp did on this Mac, from a report as health.report makes it, and whether reports go (stats.status)."""
    macs, agents = known
    mac, calls, update, built = (report.get(key) or {} for key in ("mac", "calls", "update", "attrapp"))
    days = max(1, round((report.get("hours") or 168) / 24))
    behind = update.get("behind")
    version = " · ".join(filter(None, [built.get("commit"), built.get("date") and day(built["date"]),
                                       "up to date" if behind == 0 else behind and f"{behind} commits behind",
                                       built.get("changed") and "changed here"]))
    lines = heading(pen, width, f" attrapp on this Mac · the last {days} days", version)
    machine = [macs.get(mac.get("model"), mac.get("model") or "A Mac"), mac.get("memoryGB") and f"{mac['memoryGB']} GB",
               mac.get("cores") and f"{mac['cores']} cores", mac.get("macOS") and f"macOS {mac['macOS']}",
               mac.get("xcode") and f"Xcode {mac['xcode']}", *(mac.get("runtimes") or [])]
    lines.append(" " + pen(joined(machine, width - 1), "dim"))
    running = report.get("runningNow") or []
    typical = (calls.get("handedOnSeconds") or {}).get("typical")
    lines += [""] + tiles(pen, width, [
        (figure(calls.get("total")), "simctl calls"),
        (figure(sum((calls.get("madeLight") or {}).values())), "made light"),
        (f"{len(running)} · {sum(each.get('megabytes') or 0 for each in running) / 1024:.1f} GB" if running else "none", "running now"),
        ("–" if typical is None else "under 1 ms" if typical < 0.001 else f"{round(typical * 1000)} ms", "attrapp adds"),
        (figure(faults(report)), "own faults")])
    answers = sorted((calls.get("answers") or {}).items(), key=lambda pair: -pair[1])
    if len(answers) > 8:
        answers = answers[:7] + [(f"{len(answers) - 7} more", sum(n for _, n in answers[7:]))]
    if answers:
        lines += ["", pen(" How the simctl calls were answered", "bold")]
        lines += rows(pen, width, answers, total=sum(n for _, n in answers), style=lambda name: WARNED.get(name, "cyan"))
    made = calls.get("madeLight") or {}
    if sum(made.values()):
        lines += ["", pen(f" Devices made light: {figure(sum(made.values()))}", "bold")] + split(pen, width, made)
    callers = sorted((report.get("callers") or {}).items(), key=lambda pair: -(pair[1].get("calls") or 0))
    if callers:
        lines += ["", pen(" Who called", "bold")]
        lines += rows(pen, width, [(" ".join([agents.get(name, name), *(caller.get("versions") or [])]), caller.get("calls") or 0)
                                   for name, caller in callers], total=sum(caller.get("calls") or 0 for _, caller in callers),
                      style=lambda name: "magenta")
    if running:
        weight = sum(each.get("megabytes") or 0 for each in running)
        lines += ["", pen(f" Running now: {len(running)} devices, {figure(weight)} MB", "bold")]
        lines += rows(pen, width, [(f"{each.get('model') or 'a device'} · {each.get('level') or 'whole'}", each.get("megabytes") or 0,
                                    f"{figure(each.get('processes'))} processes") for each in running], unit=" MB",
                      style=lambda name: "blue")
    simulator = report.get("coreSimulator") or {}
    around = simulator.get("around")
    sent = ("weekly" + (f", next {day(status['nextDue'])}" if status.get("nextDue") else "")) if status.get("send") else "weekly off"
    last = f"last sent {day(status['lastSent'])}" if status.get("lastSent") else "none sent yet"
    lines += [""] + said(pen, width, [
        ("Failed", calls.get("failed") or {}),
        ("Unsupported", calls.get("unsupported") or {}),
        ("Around attrapp", around and f"{figure(around)} of {figure(simulator.get('simctlConnected'))} simctl processes"),
        ("Commands", report.get("attrappCommands") or {}),
        ("Reports", [last, sent]),
        ("", not status.get("send") and "`attrapp stats --send` sends one now", "dim"),
        ("Last try", status.get("error") and str(status["error"]), "yellow")])
    return lines


def every_mac(found, known, pen, width):
    """What every Mac sent, from stats.collected: the newest report of each installation in the last days, how many came
    each day, and which installations are new."""
    macs, agents = known
    lines = heading(pen, width, joined([" attrapp on every Mac", f"the last {found.get('days')} days", "from the collector"], width))
    if found.get("error"):
        return lines + [" " + pen(fitted(f"The collector could not be read: {found['error']}", width - 1), "yellow")]
    reports = sorted(found.get("reports") or [], key=lambda each: (each["day"], (each["report"].get("calls") or {}).get("total") or 0),
                     reverse=True)
    if not reports:
        return lines + [" No Mac sent a report."]
    today = datetime.date.fromisoformat(found.get("today") or datetime.datetime.now(datetime.timezone.utc).date().isoformat())
    week = (today - datetime.timedelta(days=7)).isoformat()
    first = found.get("first") or {}
    every = [each["report"] for each in reports]
    faulty = [faults(report) for report in every]
    lines += [""] + tiles(pen, width, [
        (figure(len(every)), "Macs"),
        (figure(sum(1 for report in every if first.get(report.get("installation"), "") > week)), "new this week"),
        (figure(sum((report.get("calls") or {}).get("total") or 0 for report in every)), "simctl calls"),
        (figure(sum(sum(((report.get("calls") or {}).get("madeLight") or {}).values()) for report in every)), "made light"),
        (f"{sum(1 for report in every if (report.get('update') or {}).get('auto'))} of {len(every)}", "update itself"),
        (f"{figure(sum(faulty))} on {sum(1 for n in faulty if n)} Mac{'s' if sum(1 for n in faulty if n) > 1 else ''}"
         if sum(faulty) else "0", "own faults")])
    # A character a day, the newest at the right, and the days it spans beside it, or under it where there is no room.
    days = [(today - datetime.timedelta(days=back)).isoformat() for back in range(found.get("days") or 30, -1, -1)][1:]
    days = days[-(width - 17):]
    per_day = found.get("perDay") or {}
    spanned = f"{day(days[0])} – {day(days[-1])}"
    drawn = " " + pen("Reports a day  ", "dim") + pen(sparkline([per_day.get(each, 0) for each in days]), "cyan")
    lines += ["", drawn + pen(f"  {spanned}", "dim")] if 16 + len(days) + 2 + len(spanned) <= width else \
        ["", drawn, " " * 16 + pen(spanned, "dim")]
    # A row for each Mac, its newest report first. Where the terminal is narrow, the columns that matter least go first.
    columns = [("id", 6, 4), ("since", 6, 1), ("last", 6, 3), ("version", 7, 2), ("calls", 7, 5), ("light", 6, 4), ("faults", 6, 3)]
    while columns and width - 3 - sum(size + 2 for _, size, _ in columns) < 18:
        columns.remove(min(columns, key=lambda column: column[2]))
    name = width - 3 - sum(size + 2 for _, size, _ in columns)
    numeric = {"calls", "light", "faults"}
    placed = lambda title, text, size: text.rjust(size) if title in numeric else fitted(text, size).ljust(size)
    lines += ["", "   " + pen("Mac".ljust(name) + "".join("  " + placed(title, title, size) for title, size, _ in columns), "dim")]
    for each, count in list(zip(reports, faulty))[:12]:
        report, calls = each["report"], each["report"].get("calls") or {}
        values = dict(id=(report.get("installation") or "")[:6], since=day(first.get(report.get("installation"))), last=day(each["day"]),
                      version=(report.get("attrapp") or {}).get("commit") or "?", calls=figure(calls.get("total")),
                      light=figure(sum((calls.get("madeLight") or {}).values())), faults=figure(count))
        model = (report.get("mac") or {}).get("model")
        lines.append("   " + fitted(macs.get(model, model or "A Mac"), name).ljust(name) + "".join(
            "  " + pen(placed(title, values[title], size), *(["red"] if title == "faults" and count else []))
            for title, size, _ in columns))
    if len(reports) > 12:
        lines.append("   " + pen(f"and {len(reports) - 12} more", "dim"))
    lines += [""] + said(pen, width, [
        ("Versions", tally((report.get("attrapp") or {}).get("commit") for report in every)),
        ("Agents", tally(agents.get(name, name) for report in every for name in (report.get("callers") or {})
                         if name not in ("a shell", "other"))),
        ("Xcode", tally((report.get("mac") or {}).get("xcode") for report in every)),
        ("macOS", tally((report.get("mac") or {}).get("macOS") for report in every))])
    return lines


def shown(report, status, everyone=None, width=None, colour=None):
    """The board as text: this Mac, and every Mac where `everyone` (stats.collected) is given."""
    if width is None:
        width = shutil.get_terminal_size((WIDEST + 1, 24)).columns - 1     # a line as wide as the terminal would wrap
    width = max(NARROWEST, min(WIDEST, width))
    pen, known = Pen(coloured() if colour is None else colour), names()
    lines = [""] + this_mac(report, status, known, pen, width) + [""]
    if everyone is not None:
        lines += every_mac(everyone, known, pen, width) + [""]
    return "\n".join(lines)


def draw():
    """`attrapp stats` at a terminal: this Mac's numbers, which take a few seconds to count, while every Mac's are read
    from the collector, where this Mac holds its token."""
    import health
    import stats
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        everyone = pool.submit(stats.collected)
        report, status = health.report(), stats.status()
        return shown(report, status, everyone.result())
