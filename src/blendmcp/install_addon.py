"""Install or update the BlendMCP addon into a local Blender installation.

The addon ships inside this package (``blendmcp/addon.py``), so a single
``uv tool upgrade blendmcp`` followed by ``blendmcp install-addon`` keeps
the MCP server and the Blender addon on the same version. This avoids the manual
download-and-reinstall step and the server/addon version drift it causes.

This module is intentionally dependency-free and its directory-resolution
helpers are pure functions so they can be unit tested without Blender.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from importlib.resources import files
from pathlib import Path

# Name the installed file distinctly so it does not collide with other
# single-file addons (Blender derives the module name from the filename).
INSTALLED_ADDON_NAME = "blendmcp_addon.py"
# Older installed filenames of this addon to clean up on install/uninstall so an
# upgrade does not leave two copies enabled (1.4.1 shipped "mcpblender_addon.py").
_LEGACY_ADDON_NAMES = ("mcpblender_addon.py",)
# Marker used to recognize a legacy manual install (addon.py) of this addon.
_ADDON_MARKER = '"name": "BlendMCP"'
# A Blender config version folder: dotted ASCII digits, such as "4.2".
_VERSION_NAME = re.compile(r"[0-9]+(\.[0-9]+)*")
# The oldest Blender the add-on loads in: it uses `match`, which needs the Python 3.10
# that Blender 3.1 is the first to ship. A test keeps this equal to bl_info["blender"].
MIN_BLENDER_VERSION = (3, 1)


def packaged_addon_path() -> Path:
    """Return the path to the addon.py bundled inside this package."""
    return Path(str(files("blendmcp") / "addon.py"))


def config_base_dirs() -> list[Path]:
    """Return candidate Blender config base directories for this OS.

    Each returned directory is the parent that contains per-version folders
    (for example ``.../Blender/4.1``).
    """
    home = Path.home()
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else home / "AppData" / "Roaming"
        return [base / "Blender Foundation" / "Blender"]
    if sys.platform == "darwin":
        return [home / "Library" / "Application Support" / "Blender"]
    # Linux and other Unix-likes
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else home / ".config"
    return [base / "blender"]


def _version_key(name: str) -> tuple[int, ...] | None:
    """Parse a Blender version folder name like '4.1' into (4, 1).

    Returns None for names that are not dotted numbers, so callers can skip
    unrelated folders.
    """
    # ASCII digits only: int() alone also accepts "-1", " 4", "1_0" and digits
    # from other scripts, none of which is a Blender version folder.
    if not _VERSION_NAME.fullmatch(name):
        return None
    return tuple(int(p) for p in name.split("."))


def is_supported_version(name: str) -> bool:
    """True for a Blender version folder the add-on can run in (3.1 and newer)."""
    key = _version_key(name)
    if key is None:
        return False
    width = len(MIN_BLENDER_VERSION)
    return key + (0,) * (width - len(key)) >= MIN_BLENDER_VERSION


def _min_text() -> str:
    return ".".join(map(str, MIN_BLENDER_VERSION))


def find_blender_versions(base: Path) -> list[Path]:
    """Return version directories under a Blender config base, oldest first."""
    if not base.exists():
        return []
    versioned = []
    for child in base.iterdir():
        if child.is_dir() and _version_key(child.name) is not None:
            versioned.append(child)
    return sorted(versioned, key=lambda p: _version_key(p.name))


def addons_dir(version_dir: Path) -> Path:
    """Return the user addons directory for a Blender version directory."""
    return version_dir / "scripts" / "addons"


def discover_version_dirs() -> list[Path]:
    """Return every detected Blender version directory across base dirs."""
    found: list[Path] = []
    for base in config_base_dirs():
        found.extend(find_blender_versions(base))
    return found


def _looks_like_our_addon(path: Path) -> bool:
    try:
        return _ADDON_MARKER in path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False


def install_into(version_dir: Path, source: Path | None = None) -> Path:
    """Install/overwrite the addon into one Blender version directory.

    Removes a legacy ``addon.py`` copy of this addon in the same folder so the
    user does not end up with two BlendMCP entries. Returns the written path.
    """
    source = source or packaged_addon_path()
    target_dir = addons_dir(version_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    # Remove a legacy single-file copy (manual addon.py, or an older renamed file)
    # so the user does not end up with two BlendMCP entries.
    legacy = target_dir / "addon.py"
    if legacy.exists() and _looks_like_our_addon(legacy):
        legacy.unlink()
    for old_name in _LEGACY_ADDON_NAMES:
        old = target_dir / old_name
        if old.exists():
            old.unlink()

    target = target_dir / INSTALLED_ADDON_NAME
    target.write_bytes(source.read_bytes())
    return target


def uninstall_from(version_dir: Path) -> list[Path]:
    """Remove installed copies of the addon from one version directory."""
    target_dir = addons_dir(version_dir)
    removed = []
    for name in (INSTALLED_ADDON_NAME, *_LEGACY_ADDON_NAMES, "addon.py"):
        candidate = target_dir / name
        is_ours = name != "addon.py" or _looks_like_our_addon(candidate)
        if candidate.exists() and is_ours:
            candidate.unlink()
            removed.append(candidate)
    return removed


def _select_targets(
    version_dirs: list[Path], requested: str | None, all_versions: bool
) -> list[Path]:
    if not version_dirs:
        return []
    if all_versions:
        return version_dirs
    if requested:
        match = [v for v in version_dirs if v.name == requested]
        return match
    # Default: the newest detected version (version_dirs is sorted ascending).
    return [version_dirs[-1]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="blendmcp install-addon",
        description="Install or update the BlendMCP Blender addon.",
    )
    parser.add_argument(
        "--blender-version",
        help="Install into this Blender version only (e.g. 4.1; 3.1 or newer). "
        "Default: the newest found.",
    )
    parser.add_argument(
        "--all", action="store_true",
        help="Install into every detected Blender version.",
    )
    parser.add_argument(
        "--list", action="store_true",
        help="List detected Blender versions and exit.",
    )
    parser.add_argument(
        "--uninstall", action="store_true",
        help="Remove the addon instead of installing it.",
    )
    args = parser.parse_args(argv)

    version_dirs = discover_version_dirs()

    if args.list:
        if not version_dirs:
            print("No Blender installations found.")
            return 1
        print("Detected Blender versions:")
        for v in version_dirs:
            print(f"  {v.name}  ({addons_dir(v)})")
        return 0

    if not version_dirs:
        bases = ", ".join(str(b) for b in config_base_dirs())
        print(f"No Blender installations found. Looked in: {bases}", file=sys.stderr)
        print("Open Blender once to create its config folder, then retry.", file=sys.stderr)
        return 1

    if args.uninstall:
        # Any folder, old ones included: an earlier install may sit in one.
        targets = _select_targets(version_dirs, args.blender_version, args.all)
        if not targets:
            available = ", ".join(v.name for v in version_dirs)
            print(f"No matching Blender version. Available: {available}", file=sys.stderr)
            return 1
        any_removed = False
        for version_dir in targets:
            for removed in uninstall_from(version_dir):
                any_removed = True
                print(f"Removed {removed}")
        if not any_removed:
            print("Nothing to remove.")
        return 0

    if (
        args.blender_version
        and _version_key(args.blender_version) is not None
        and not is_supported_version(args.blender_version)
    ):
        print(
            f"Blender {args.blender_version} is older than {_min_text()}, the oldest the "
            f"add-on supports (it needs the Python 3.10 that Blender {_min_text()} ships).",
            file=sys.stderr,
        )
        return 1

    supported = [v for v in version_dirs if is_supported_version(v.name)]
    if not args.blender_version:
        for old in version_dirs:
            if old not in supported:
                print(
                    f"Skipping Blender {old.name}: older than {_min_text()}, "
                    "which the add-on needs."
                )
    if not supported:
        print(
            f"No Blender {_min_text()} or newer found, and the add-on needs it. "
            f"Found only: {', '.join(v.name for v in version_dirs)}",
            file=sys.stderr,
        )
        return 1

    targets = _select_targets(supported, args.blender_version, args.all)
    if not targets:
        available = ", ".join(v.name for v in supported)
        print(
            f"No matching Blender version. Available: {available}", file=sys.stderr
        )
        return 1

    source = packaged_addon_path()
    if not source.exists():
        print(f"Bundled addon not found at {source}", file=sys.stderr)
        return 1

    for version_dir in targets:
        written = install_into(version_dir, source)
        print(f"Installed BlendMCP addon -> {written}")
    print(
        "\nEnable it in Blender: Edit > Preferences > Add-ons, search 'BlendMCP', "
        "tick the box. If Blender is already open, restart it first."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
