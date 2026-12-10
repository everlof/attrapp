"""The installed iOS Simulator runtime, and what a program needs to run against its frameworks with no device
booted. The device tool (empty_device.py) and the lab's research tools (experiments/audit/ask_uikit.py) read it.
"""
import glob
import pathlib
import re
import subprocess

RUNTIMES = ("/private/var/run/com.apple.security.cryptexd/mnt/*/Library/Developer/CoreSimulator/Profiles/Runtimes/iOS *.simruntime",
            "/Library/Developer/CoreSimulator/Volumes/*/Library/Developer/CoreSimulator/Profiles/Runtimes/iOS *.simruntime",
            "/Library/Developer/CoreSimulator/Profiles/Runtimes/iOS *.simruntime")
DEVICE = "/Library/Developer/CoreSimulator/Profiles/DeviceTypes/iPhone 18 Pro.simdevicetype/Contents/Resources"


def newest():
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


def environment(folder):
    """What a process needs to find the Simulator runtime's frameworks. Its files go to a folder of its own."""
    root, version = newest()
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
