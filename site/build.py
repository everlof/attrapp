#!/usr/bin/env python3
"""Make the landing page, the README's tables and the pictures from measurements/, and nothing else.

    python3 site/build.py           write site/index.html's data, README.md's tables, docs/img, bluetooth/pulse.webp and
                                    site/og.png, the picture a link to the page shows where it is shared
    python3 site/build.py --check   say which of them do not match measurements/, without writing

measurements/landing.json holds every number the page shows, and measurements/pictures/ its screenshots; site/collect.py
writes both from the runs in evidence/ on the Mac that made them. This needs neither evidence/ nor that Mac, so the
page can be made again wherever the repository is. The numbers go into the JSON block of site/index.html, the pictures
into it as data: URLs, so the page opens from disk with nothing beside it. scripts/test_site.py fails when the page or
the README's tables differ from what this would write. Pictures need Pillow; the rest does not.
"""
import base64
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
MEASUREMENTS = ROOT / "measurements"
DATA = MEASUREMENTS / "landing.json"
PAGE = ROOT / "site" / "index.html"
README = ROOT / "README.md"
IMAGES = ROOT / "docs" / "img"
BLUETOOTH = ROOT / "bluetooth"
OG = ROOT / "site" / "og.png"
FONT = ROOT / "site" / "fonts" / "Inter.ttf"         # Inter, under the SIL Open Font License beside it
BEGIN, END = '<script type="application/json" id="lab-data">', "</script>"
NUMBERS = "<!-- numbers: written by site/build.py -->", "<!-- /numbers -->"
COSTS = "<!-- costs: written by site/build.py -->", "<!-- /costs -->"

# What the page compares, and beside it for the README's table the shared device.
TRIO = [("stock", "Regular Simulator", False), ("simslim", "SimSlim", False), ("device", "attrapp", True)]
WAYS = [("stock", "Regular Simulator", False), ("simslim", "SimSlim", False), ("device", "attrapp device", True),
        ("exact", "attrapp shared device", True)]
PAGE_LEAVES_OUT = ("floor", "preview")               # measured and kept for the notes; the page compares three
README_STRIP = ("keyboard", "alert", "banner", "camera")
# The steps of the costs journey that the page and the README show, in their words; the others stay in the data.
COST_STEPS = {"booted": "Booted", "open-later": "The app open", "asked": "The app asks for location and notifications",
              "typing": "A UI test types", "idle": "A minute later"}


def load():
    return json.loads(DATA.read_text())


def total(run):
    processes = (run["device"] or []) + (run["mac"] or [])
    return sum(process[1] for process in processes), len(processes)


def megabytes(mb):
    return f"{mb / 1000:.1f} GB" if mb >= 1000 else f"{mb:.0f} MB"


def page_data(data):
    """The page's JSON block: the runs it shows, and its pictures as data: URLs."""
    shots = {name: {"run": picture["run"], "width": picture["width"], "height": picture["height"],
                    "src": "data:image/webp;base64," + base64.b64encode((MEASUREMENTS / picture["file"]).read_bytes()).decode()}
             for name, picture in data["pictures"].items()}
    return {"built": data["collected"], "runs": {variant: entries for variant, entries in data["runs"].items() if variant not in PAGE_LEAVES_OUT},
            "installations": data["installations"], "blind": data["blind"], "bluetooth": data["bluetooth"], "costs": cost_steps(data), "shots": shots}


def page(data, text):
    start = text.index(BEGIN) + len(BEGIN)
    block = json.dumps(page_data(data), separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    return text[:start] + block + text[text.index(END, start):]


def chart(data, dark):
    """One app in each, as bars to one scale: an SVG for the README, in GitHub's light or dark colours."""
    ink, muted, grid = ("#f0f6fc", "#9198a1", "#3d444d") if dark else ("#1f2328", "#59636e", "#d1d9e0")
    apple, ours, edge = ("#6e7681", "#ffd60a", "none") if dark else ("#9aa0a6", "#ffd60a", "#1f2328")
    width, left, right, top, step, bar = 880, 168, 190, 14, 46, 18
    span = width - left - right
    items = [(name, ours_, *total(data["runs"][variant][0]), data["runs"][variant][0]["mac"] is None)
             for variant, name, ours_ in TRIO]
    most = max(mb for _, _, mb, _, _ in items)
    font = "font-family=\"-apple-system,BlinkMacSystemFont,'Segoe UI','Noto Sans',Helvetica,Arial,sans-serif\""
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{top * 2 + step * len(items)}" '
           f'viewBox="0 0 {width} {top * 2 + step * len(items)}" role="img" {font}>',
           "<title>Memory to show one iPhone app: " + ", ".join(f"{name} {megabytes(mb)}" for name, _, mb, _, _ in items)
           + "</title>"]
    for index, (name, ours_, mb, count, device_only) in enumerate(items):
        y = top + step * index + (step - bar) / 2
        length = max(3, span * mb / most)
        out.append(f'<text x="{left - 16}" y="{y + bar - 4}" text-anchor="end" font-size="15" '
                   f'font-weight="{600 if ours_ else 400}" fill="{ink}">{name}</text>')
        out.append(f'<rect x="{left}" y="{y}" width="{length:.1f}" height="{bar}" rx="4" fill="{ours if ours_ else apple}"'
                   + (f' stroke="{edge}" stroke-width="1.25"' if ours_ and edge != "none" else "") + "/>")
        note = f"{count} processes" + (", device only" if device_only else "")
        out.append(f'<text x="{left + length + 12:.1f}" y="{y + bar - 4}" font-size="15" fill="{ink}">'
                   f'<tspan font-weight="700">{megabytes(mb)}</tspan><tspan fill="{muted}" dx="8" font-size="13">{note}</tspan></text>')
    out.append(f'<line x1="{left - 0.5}" x2="{left - 0.5}" y1="{top}" y2="{top + step * len(items)}" stroke="{grid}"/>')
    return "\n".join(out) + "\n</svg>\n"


def numbers(data):
    """The README's table of one app in each."""
    lines = ["| | Memory, one app | Processes |", "| --- | ---: | ---: |"]
    for variant, name, ours in WAYS:
        run = data["runs"][variant][0]
        mb, count = total(run)
        memory = megabytes(mb) + (" in the device" if run["mac"] is None and run["device"] else "")
        lines.append(f"| **{name}** | **{memory}** | {count} |" if ours else f"| {name} | {memory} | {count} |")
    steps = [sum(step[kind] for kind in ("app", "lab", "ios", "mac")) for step in data["installations"]["steps"]]
    added = [after - before for before, after in zip(steps[1:], steps[2:])]
    lines += ["", f"In the shared device each app after the first added {min(added):.0f} to {max(added):.0f} MB: "
                  f"{len(steps) - 1} copies of one app were {megabytes(steps[-1])} in all, "
                  f"where the device with none was {megabytes(steps[0])}."]
    return "\n".join(lines)


def cost_steps(data):
    """The costs journey as the page and the README show it: the steps of COST_STEPS, each with what it weighed and
    what of iOS started or grew at it, at most three parts, the heaviest first. What stopped shows in the weight."""
    costs = data.get("costs")
    if not costs:
        return None
    steps = []
    for step in costs["steps"]:
        if step["key"] not in COST_STEPS:
            continue
        named = [dict(entry, how="started") for entry in step["started"] if entry["mb"] >= 1 and entry["part"] != "the rest of iOS"]
        named += [dict(entry, how="grew") for entry in step.get("grew", [])]
        steps.append({"key": step["key"], "label": COST_STEPS[step["key"]], "mb": round(step["device"] + step["mac"], 1),
                      "parts": sorted(named, key=lambda entry: -entry["mb"])[:3]})
    return {"model": costs["model"], "date": costs["date"], "settings": costs["settings"], "steps": steps}


def cost_table(data):
    """The README's table of what an attrapp device weighs as an agent uses it."""
    costs = cost_steps(data)
    if not costs:
        return "No journey of experiments/costs_device.py has been collected yet."
    word = lambda part: f"{part['part']} {megabytes(part['mb'])}" + (" more" if part["how"] == "grew" else "")
    lines = ["| Step | Memory | What started |", "| --- | ---: | --- |"]
    for step in costs["steps"]:
        lines.append(f"| {step['label']} | {megabytes(step['mb'])} | {', '.join(map(word, step['parts'])) or '–'} |")
    lines += ["", f"An {costs['model']} on iOS 27.2, made with `xcrun simctl create`, measured on {costs['date']}."]
    return "\n".join(lines)


def between(text, marks, content):
    if marks[0] not in text or marks[1] not in text:
        return text
    start = text.index(marks[0]) + len(marks[0])
    return text[:start] + "\n" + content + "\n" + text[text.index(marks[1], start):]


def outputs(data):
    """Every text file this writes, as it would write it: {path: text}."""
    found = {PAGE: page(data, PAGE.read_text()),
             IMAGES / "memory-light.svg": chart(data, dark=False), IMAGES / "memory-dark.svg": chart(data, dark=True)}
    if README.exists():
        found[README] = between(between(README.read_text(), NUMBERS, numbers(data)), COSTS, cost_table(data))
    return found


def strip(names, width=300, gap=28, edge=2):
    """Pictures side by side with a phone's round corners, on nothing, for a README in either of GitHub's themes."""
    from PIL import Image, ImageDraw
    pictures = []
    for name in names:
        picture = Image.open(MEASUREMENTS / f"pictures/{name}.webp").convert("RGB")
        pictures.append(picture.resize((width, round(picture.height * width / picture.width)), Image.LANCZOS))
    height = pictures[0].height
    radius = round(width * 0.15)
    sheet = Image.new("RGBA", (len(pictures) * width + (len(pictures) - 1) * gap + edge * 2, height + edge * 2), (0, 0, 0, 0))
    for index, picture in enumerate(pictures):
        x = index * (width + gap)
        frame = Image.new("L", (width * 4 + edge * 8, height * 4 + edge * 8), 0)
        ImageDraw.Draw(frame).rounded_rectangle((0, 0, frame.width - 1, frame.height - 1), (radius + edge) * 4, fill=255)
        frame = frame.resize((width + edge * 2, height + edge * 2), Image.LANCZOS)
        sheet.paste(Image.new("RGBA", frame.size, (128, 128, 128, 255)), (x, 0), frame)
        mask = Image.new("L", (width * 4, height * 4), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, width * 4 - 1, height * 4 - 1), radius * 4, fill=255)
        sheet.paste(picture.convert("RGBA"), (x + edge, edge), mask.resize((width, height), Image.LANCZOS))
    return sheet


def og_image(data, scale=2):
    """The headline and one app in each as bars to one scale, 1200 by 630, in the page's dark colours."""
    from PIL import Image, ImageDraw, ImageFont
    ink, ink2, muted, yellow, apple = "#f5f5f2", "#bdbcb5", "#8b8a83", "#ffd60a", "#5d5c57"
    image = Image.new("RGB", (1200 * scale, 630 * scale), "#0a0a0b")
    draw = ImageDraw.Draw(image)
    at = lambda *values: [round(value * scale) for value in values]

    def face(size, weight, optical=32):
        found = ImageFont.truetype(str(FONT), size * scale, layout_engine=ImageFont.Layout.RAQM)
        found.set_variation_by_axes([optical, weight])
        return found

    def text(x, y, words, found, fill, tracking=0.0, end=False):
        """Words from x, or ending at x; tracking in ems, each glyph placed where the shaped line puts it."""
        step = tracking * found.size
        wide = found.getlength(words) + (len(words) - 1) * step
        left = x * scale - (wide if end else 0)
        for index, glyph in enumerate(words):
            draw.text((left + found.getlength(words[:index + 1]) - found.getlength(glyph) + index * step, y * scale), glyph, font=found, fill=fill)
        return wide / scale

    left, right = 80, 1120
    draw.rounded_rectangle(at(left, 60, left + 26, 106), radius=7 * scale, outline=ink, width=round(2.2 * scale))
    draw.rounded_rectangle(at(left + 5.5, 67, left + 20.5, 99), radius=2.5 * scale, fill=yellow)
    text(left + 40, 63, "attrapp", face(32, 700), ink, -0.03)
    text(right, 69, "iPhone apps for coding agents", face(24, 450, 20), muted, end=True)
    most = total(data["runs"]["stock"][0])[0]
    headline = face(118, 760)
    text(left - 5, 128, "One app shouldn\u2019t", headline, ink, -0.045)
    text(left - 5, 254, f"cost {round(most / 1000)} GB.", headline, ink, -0.045)
    label, value, note = face(28, 500, 20), face(32, 700, 24), face(21, 450, 16)
    start, finish = 340, 930
    for index, (variant, name, ours) in enumerate(TRIO):
        run = data["runs"][variant][0]
        mb = total(run)[0]
        y = 440 + index * 54
        text(left, y - 4, name, label, ink if ours else ink2, -0.01)
        length = max(12, (finish - start) * mb / most)
        draw.rounded_rectangle(at(start, y, start + length, y + 24), radius=6 * scale, fill=yellow if ours else apple)
        x = start + length + 16
        if ours:
            words = megabytes(mb)
            wide = (value.getlength(words) + (len(words) - 1) * -0.02 * value.size) / scale
            draw.rounded_rectangle(at(x, y - 8, x + wide + 20, y + 32), radius=8 * scale, fill=yellow)
            text(x + 10, y - 7, words, value, "#0e0e0c", -0.02)
        else:
            wide = text(x, y - 7, megabytes(mb), value, ink, -0.02)
            if run["mac"] is None:
                text(x + wide + 12, y + 1, "in the device", note, muted)
    return image.resize((1200, 630), Image.LANCZOS)


def main():
    data = load()
    found = outputs(data)
    if sys.argv[1:] == ["--check"]:
        stale = [path.relative_to(ROOT) for path, text in found.items() if not path.exists() or path.read_text() != text]
        for path in stale:
            print(f"{path} does not match measurements/: run python3 site/build.py")
        raise SystemExit(1 if stale else 0)
    if sys.argv[1:]:
        raise SystemExit(__doc__)
    IMAGES.mkdir(parents=True, exist_ok=True)
    for path, text in found.items():
        path.write_text(text)
    strip(README_STRIP).save(IMAGES / "screens.webp", "WEBP", quality=84, method=6)
    og_image(data).save(OG, optimize=True)
    # the Bluetooth stand-in's own README: the same app as it is in a Simulator, and with the library in it
    strip([name for name in data["pictures"] if name.startswith("bluetooth-")]).save(BLUETOOTH / "pulse.webp", "WEBP", quality=84, method=6)
    counts = {variant: [len((run["device"] or []) + (run["mac"] or [])) for run in entries] for variant, entries in page_data(data)["runs"].items()}
    print(f"{PAGE.relative_to(ROOT)}, README.md, docs/img, bluetooth/pulse.webp from {DATA.relative_to(ROOT)} of {data['collected']}; "
          f"processes per run {counts}")


if __name__ == "__main__":
    main()
