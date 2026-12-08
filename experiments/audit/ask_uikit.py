#!/usr/bin/env python3
"""Ask the iPhone's UIKit and the Mac's the same question, and say where the answers differ.

The iPhone's UIKit is the one in the installed Simulator runtime. uikitask.m runs against it as one
ordinary process: no device is booted and no Simulator service is started. The Mac's is the one a
preview runs on.

    ask_uikit.py LABEL methods CLASS …      which methods each build's class implements itself
    ask_uikit.py LABEL values CLASS         every getter of a bare instance, in both builds
    ask_uikit.py LABEL alert                the same for the style object of a real two-action alert
    ask_uikit.py LABEL alert-profile FILE   write the iPhone's answers about an alert as a profile, and check
                                            that the Mac's UIKit answers alike once it is applied
    ask_uikit.py LABEL map FILE             every class of UIKitCore in both builds: what only one of them has
    ask_uikit.py LABEL classes FRAMEWORK …  the iPhone's build only: every class of those frameworks of the runtime
                                            (SystemStatusUI, FrontBoard), one line of JSON each: "c" the class,
                                            "s" its superclass, "m" its own methods, "k" its class methods

LABEL names the folder under build/ that holds the two compiled tools; a new label builds them.
"""
import glob
import json
import os
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SOURCE = pathlib.Path(__file__).with_name("uikitask.m")
RUNTIMES = ("/private/var/run/com.apple.security.cryptexd/mnt/*/Library/Developer/CoreSimulator/Profiles/Runtimes/iOS *.simruntime",
            "/Library/Developer/CoreSimulator/Volumes/*/Library/Developer/CoreSimulator/Profiles/Runtimes/iOS *.simruntime",
            "/Library/Developer/CoreSimulator/Profiles/Runtimes/iOS *.simruntime")
DEVICE = "/Library/Developer/CoreSimulator/Profiles/DeviceTypes/iPhone 18 Pro.simdevicetype/Contents/Resources"
# What a bare process cannot answer like an app, or what is not a property of the design.
NOT_DESIGN = {"traitCollection", "window", "descriptor", "defaultScreen", "maximumActionGroupContentSize", "interfaceActionVisualStyle"}
ACTION_STYLE = "UIInterfaceActionConcreteVisualStyle_iOSAlert"
GROUP_VIEW = "_UIAlertControllerInterfaceActionGroupView"


def runtime():
    """The newest installed iOS Simulator runtime: its root folder and its version."""
    found = []
    for pattern in RUNTIMES:
        for path in glob.glob(pattern):
            version = tuple(int(part) for part in re.findall(r"\d+", pathlib.Path(path).stem.split("iOS ")[-1]))
            found.append((version, path))
    if not found:
        raise SystemExit("No iOS Simulator runtime is mounted; open Xcode's Platforms settings to see which are installed")
    version, path = max(found)
    return path + "/Contents/Resources/RuntimeRoot", ".".join(str(part) for part in version)


def tools(label):
    """Build uikitask for both, once per label."""
    assert label.replace("-", "").isalnum()
    folder = ROOT / "build" / f"uikitask-{label}"
    if not folder.exists():
        folder.mkdir(parents=True)
        common = ["clang", "-fobjc-arc", "-Wall", "-Werror", "-framework", "Foundation", str(SOURCE), "-o"]
        subprocess.run(["/usr/bin/xcrun", "--sdk", "iphonesimulator", *common, str(folder / "uikitask-ios"), "-target", "arm64-apple-ios17.0-simulator"], check=True)
        subprocess.run(["/usr/bin/xcrun", *common, str(folder / "uikitask-mac"), "-target", "arm64-apple-ios17.0-macabi"], check=True)
    return folder


def environment(folder):
    """What a process needs to find the Simulator runtime's frameworks. Its files go to a folder of its own."""
    root, version = runtime()
    data = folder / "data"
    (data / "tmp").mkdir(parents=True, exist_ok=True)
    profile = subprocess.run(["/usr/bin/plutil", "-extract", "modelIdentifier", "raw", f"{DEVICE}/profile.plist"], capture_output=True, text=True)
    return {"PATH": "/usr/bin:/bin", "DYLD_ROOT_PATH": root, "IPHONE_SIMULATOR_ROOT": root, "SIMULATOR_ROOT": root,
            "SIMULATOR_SHARED_RESOURCES_DIRECTORY": str(data), "IPHONE_SHARED_RESOURCES_DIRECTORY": str(data),
            "HOME": str(data), "CFFIXED_USER_HOME": str(data), "TMPDIR": str(data / "tmp"), "SIMULATOR_LOG_ROOT": str(data / "tmp"),
            "SIMULATOR_UDID": "00000000-0000-0000-0000-000000000000", "SIMULATOR_DEVICE_NAME": "iPhone 18 Pro",
            "SIMULATOR_MODEL_IDENTIFIER": profile.stdout.strip() or "iPhone19,2", "SIMULATOR_CAPABILITIES": f"{DEVICE}/capabilities.plist",
            "SIMULATOR_RUNTIME_VERSION": version, "SIMULATOR_MAINSCREEN_WIDTH": "1206", "SIMULATOR_MAINSCREEN_HEIGHT": "2622",
            "SIMULATOR_MAINSCREEN_SCALE": "3.0"}


def ask(folder, build, *arguments, profile=None):
    """Run the tool and gather its lines. A getter that kills the process is recorded and skipped on the next run."""
    command = [str(folder / f"uikitask-{build}"), *arguments]
    env = environment(folder) if build == "ios" else dict(os.environ)
    if profile:
        env["UIKITASK_PROFILE"] = str(profile)
    records, values, died = [], {}, []
    for _ in range(40):
        run = subprocess.run(command + died, capture_output=True, text=True, env=env, timeout=600)
        calling, done, records = None, arguments[0] == "methods", []
        for line in run.stdout.splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if "calling" in record:
                calling = record["calling"]
            elif "selector" in record:
                values[record["selector"]], calling = record, None
            else:
                records.append(record)
                done = done or bool(record.get("done"))
        if done:
            break
        if calling is None:
            raise SystemExit(f"{' '.join(command)} stopped with {run.returncode}: {run.stderr[-400:]}")
        values[calling] = {"selector": calling, "value": f"killed the process ({run.returncode})", "from": "?", "type": "?"}
        died.append(calling)
    return {"records": records, "values": values}


def plain(value):
    """An answer without the addresses that differ from run to run."""
    return re.sub(r"0x[0-9a-f]+", "0x…", value) if isinstance(value, str) else value


def differences(ios, mac):
    rows = []
    for name in sorted(set(ios) | set(mac)):
        a, b = ios.get(name), mac.get(name)
        va, vb = (plain(a["value"]) if a else "(absent)"), (plain(b["value"]) if b else "(absent)")
        if isinstance(va, dict) and isinstance(vb, dict) and "font" in va and "font" in vb:
            # Two fonts are the same answer when they are the same face at the same size, whatever each build calls it.
            face = lambda font: (font.get("style"), font.get("extraTraits"), font.get("weight"), font.get("size"))
            same = face(va["font"]) == face(vb["font"]) and va["font"].get("style")
        else:
            same = va == vb
        if not same:
            rows.append((name, a, b, va, vb))
    return rows


def show(title, ios, mac):
    rows = differences(ios, mac)
    print(f"{title}: {len(ios)} getters on the iPhone's build, {len(mac)} on the Mac's, {len(rows)} answered differently")
    for name, a, b, va, vb in rows:
        print(f"  {name}\n      iPhone [{(a or {}).get('from', '-')}]: {json.dumps(va)[:170]}\n      Mac    [{(b or {}).get('from', '-')}]: {json.dumps(vb)[:170]}")
    return rows


def usable(value):
    """Whether StyleAnswers.h can give this value as an answer."""
    numbers = isinstance(value, list) and len(value) in (2, 4) and all(isinstance(part, (int, float)) for part in value)
    return value is None or isinstance(value, (bool, int, float)) or numbers or (isinstance(value, dict) and "style" in value.get("font", {}))


def alert(folder, build, profile=None):
    """The style object of a real alert and a bare action style, as one build answers, optionally under a profile."""
    result = ask(folder, build, "alert", profile=profile)
    style = next(r["style"] for r in result["records"] if r.get("step") == "style")
    info = next(r for r in result["records"] if "uikit" in r)
    return {style: result["values"], ACTION_STYLE: ask(folder, build, "values", ACTION_STYLE, profile=profile)["values"]}, info


def alert_profile(folder, path):
    ios, ios_info = alert(folder, "ios")
    mac, mac_info = alert(folder, "mac")
    style = next(name for name in ios if name != ACTION_STYLE)
    profile = {"comment": "Where the iPhone's UIKit answers differently from the Mac's about an alert. Written by experiments/audit/ask_uikit.py; do not edit.",
               "asked": {"iPhone": f"UIKitCore {ios_info['uikit']}, {ios_info['system']}", "Mac": f"UIKitCore {mac_info['uikit']}, {mac_info['system']}",
                         "of": "an alert with a title, a message and two actions, at the default text size"},
               "answers": {}, "removed": {}, "classes": {}, "left": {}}
    # The action style class that only the Mac's build has gives way to the one the iPhone uses.
    concrete = [re.search(r"concreteStyle = <(\w+)", str(values[style].get("interfaceActionVisualStyle", {}).get("value"))) for values in (ios, mac)]
    if all(concrete) and concrete[0][1] != concrete[1][1]:
        profile["classes"][concrete[1][1]] = concrete[0][1]
    # Overrides that only the Mac's build of an alert class has give way to the superclass's method.
    names = (style, ACTION_STYLE, GROUP_VIEW)
    methods = {build: {r["class"]: r for r in ask(folder, build, "methods", *names)["records"] if "class" in r} for build in ("ios", "mac")}
    for name in names:
        theirs, ours = methods["ios"].get(name, {}), methods["mac"].get(name, {})
        if theirs.get("missing") or ours.get("missing"):
            continue
        only_mac = (set(ours["instance"]) - set(theirs["instance"])) & set(ours["overrides"])
        if name in ios:
            # An override whose answer already equals the iPhone's is there because the base differs; it stays.
            differing = {row[0] for row in differences(ios[name], mac[name])}
            only_mac = {selector for selector in only_mac if selector not in ios[name] or selector in differing}
        only_ios = set(theirs["instance"]) - set(ours["instance"])
        if only_mac:
            profile["removed"][name] = sorted(only_mac)
        if only_ios:
            profile["left"].setdefault(name, {})["methods only the iPhone's build has"] = sorted(only_ios)
    # Answers: first the getters an alert class implements itself, then whatever still differs once those are applied.
    file = pathlib.Path(path)
    for own_only in (True, False, False):
        file.write_text(json.dumps(profile, indent=2, sort_keys=True) + "\n")
        now, _ = alert(folder, "mac", profile=file)
        added = 0
        for name in ios:
            for selector, a, b, va, vb in differences(ios[name], now[name]):
                if selector in NOT_DESIGN or not (a and b and usable(va)):
                    continue
                if own_only and name not in (a["from"], mac[name].get(selector, {}).get("from")):
                    continue
                profile["answers"].setdefault(name, {})[selector] = va
                added += 1
        if not added and not own_only:
            break
    # What is left, and how alike the two builds answer under the profile.
    total = same = 0
    for name in ios:
        rows = {row[0]: row for row in differences(ios[name], now[name])}
        for selector in ios[name]:
            if selector in NOT_DESIGN:
                continue
            total += 1
            if selector in rows:
                profile["left"].setdefault(name, {})[selector] = {"iPhone": rows[selector][3], "Mac": rows[selector][4]}
            else:
                same += 1
    file.write_text(json.dumps(profile, indent=2, sort_keys=True) + "\n")
    print(f"{path}: {sum(len(v) for v in profile['answers'].values())} answers, {sum(len(v) for v in profile['removed'].values())} overrides removed, "
          f"{len(profile['classes'])} class replaced")
    print(f"under the profile the Mac's UIKit answers {same} of {total} getters like the iPhone's; left: {json.dumps(profile['left'])[:600]}")


def class_map(folder, path):
    """Every class of UIKitCore in both builds: which exist in one only, and which overrides only the Mac's has."""
    builds = {}
    for build in ("ios", "mac"):
        env = environment(folder) if build == "ios" else None
        run = subprocess.run([str(folder / f"uikitask-{build}"), "classes"], capture_output=True, text=True, env=env, timeout=900)
        records = [json.loads(line) for line in run.stdout.splitlines() if line.startswith("{")]
        builds[build] = {r["c"]: {"super": r["s"], "own": set(r["m"].split()), "over": set(r["o"].split())} for r in records if "c" in r}
    ios, mac = builds["ios"], builds["mac"]
    both, only_mac, only_ios = set(ios) & set(mac), set(mac) - set(ios), set(ios) - set(mac)
    roots = {"NSObject", "UIView", "UIViewController", "UIControl", "UIResponder", "NSProxy", "UIWindow", "CALayer", "UIGestureRecognizer", "UIScene", "UIWindowScene"}
    variants = {name: mac[name]["super"] for name in only_mac if mac[name]["super"] in both and mac[name]["super"] not in roots}
    overrides = {name: sorted((mac[name]["own"] - ios[name]["own"]) & mac[name]["over"]) for name in both}
    overrides = {name: found for name, found in overrides.items() if found}
    missing = {name: sorted(ios[name]["own"] - mac[name]["own"]) for name in both if ios[name]["own"] - mac[name]["own"]}
    same = sum(1 for name in both if ios[name]["own"] == mac[name]["own"])
    pathlib.Path(path).write_text(json.dumps({"onlyMac": sorted(only_mac), "onlyIPhone": sorted(only_ios), "macVariants": variants,
                                              "macOnlyOverrides": overrides, "iPhoneOnlyMethods": missing}, indent=1, sort_keys=True) + "\n")
    print(f"classes: {len(ios)} in the iPhone's build, {len(mac)} in the Mac's, {len(both)} in both; {len(only_mac)} only the Mac's, {len(only_ios)} only the iPhone's")
    print(f"only the Mac's and a subclass of a class both have: {len(variants)}")
    print(f"in both: {same} implement the same methods, {len(both) - same} do not")
    print(f"overrides only the Mac's build has: {sum(len(v) for v in overrides.values())} in {len(overrides)} classes; "
          f"methods only the iPhone's has: {sum(len(v) for v in missing.values())} in {len(missing)} classes")


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    folder, mode, arguments = tools(sys.argv[1]), sys.argv[2], sys.argv[3:]
    if mode == "methods":
        both = {build: {r["class"]: r for r in ask(folder, build, "methods", *arguments)["records"] if "class" in r} for build in ("ios", "mac")}
        for name in arguments:
            a, b = both["ios"].get(name, {}), both["mac"].get(name, {})
            print(f"{name}: iPhone {'missing' if a.get('missing') else a.get('super')}, Mac {'missing' if b.get('missing') else b.get('super')}")
            for kind in ("instance", "classMethods"):
                ours, theirs = set(a.get(kind, {})), set(b.get(kind, {}))
                print(f"  {kind}: {len(ours & theirs)} in both; only the iPhone's: {sorted(ours - theirs)}; only the Mac's: {sorted(theirs - ours)}")
    elif mode == "values":
        show(arguments[0], ask(folder, "ios", "values", arguments[0])["values"], ask(folder, "mac", "values", arguments[0])["values"])
    elif mode == "alert":
        ios, mac = alert(folder, "ios")[0], alert(folder, "mac")[0]
        for name in ios:
            show(name, ios[name], mac[name])
    elif mode == "alert-profile":
        alert_profile(folder, arguments[0])
    elif mode == "map":
        class_map(folder, arguments[0])
    elif mode == "classes":
        run = subprocess.run([str(folder / "uikitask-ios"), "classes", *[pathlib.Path(name).name for name in arguments]], capture_output=True, text=True,
                             env=dict(environment(folder), UIKITASK_LOAD=",".join(arguments)), timeout=900)
        print(run.stdout, end="")
        if run.returncode:
            raise SystemExit(f"uikitask stopped with {run.returncode}: {run.stderr[-400:]}")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
