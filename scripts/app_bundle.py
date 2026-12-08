"""What a built app is, read from its bundle: the executable, the bundle identifier and the platform it was built for.

The stand-in reads a Simulator build this way before it installs one (simctl.py), and the preview, where this copy of
attrapp has it, reads the copies it prepares the same way (preview_app.py).
"""
from dataclasses import dataclass
from pathlib import Path
import plistlib

import macho


@dataclass(frozen=True)
class AppBundle:
    app: Path
    bundle: Path
    binary: Path
    identifier: str
    platform: int
    backend: str
    prepared: bool


def detect(source, backend="auto"):
    app = Path(source).resolve()
    if app.suffix != ".app" or not app.is_dir():
        raise ValueError("Choose a local .app bundle")
    wrapped = app / "WrappedBundle"
    if wrapped.is_symlink():
        bundle = wrapped.resolve()
        if not bundle.is_relative_to(app):
            raise ValueError("WrappedBundle must stay inside its wrapper")
        info_path, executable_folder, prepared = bundle / "Info.plist", bundle, True
    elif (app / "Contents/Info.plist").is_file():
        bundle = app
        info_path, executable_folder, prepared = app / "Contents/Info.plist", app / "Contents/MacOS", True
    else:
        bundle = app
        info_path, executable_folder, prepared = app / "Info.plist", app, False
    info = plistlib.loads(info_path.read_bytes())
    name = info.get("CFBundleExecutable", "")
    if not name or Path(name).name != name:
        raise ValueError("Invalid CFBundleExecutable")
    binary = (executable_folder / name).resolve()
    if not binary.is_relative_to(bundle):
        raise ValueError("Executable must stay inside its bundle")
    metadata = macho.inspect(binary.read_bytes(), allowed_platforms=(2, 6, 7))
    if metadata["filetype"] != 2:
        raise ValueError("CFBundleExecutable must name a Mach-O executable")
    platform = metadata["platforms"][0]
    selected = "native" if platform == 2 else "catalyst"
    if backend not in ("auto", selected):
        raise ValueError(f"Platform {platform} requires --backend {selected}; supply a matching build to compare backends")
    if prepared and platform != (2 if wrapped.is_symlink() else 6):
        raise ValueError("Bundle layout does not match its executable platform")
    if not prepared and platform == 6:
        raise ValueError("Catalyst requires a prepared Contents/MacOS bundle")
    return AppBundle(app, bundle, binary, info.get("CFBundleIdentifier", ""), platform, selected, prepared)
