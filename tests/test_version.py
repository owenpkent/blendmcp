"""The version is written in several places; a release must not ship them out of step."""

import re
from pathlib import Path

import blendmcp

ROOT = Path(__file__).parent.parent


def _pyproject() -> str:
    return (ROOT / "pyproject.toml").read_text(encoding="utf-8")


def _version_from_pyproject() -> str:
    declared = re.search(r'^version\s*=\s*"([^"]+)"', _pyproject(), re.MULTILINE)
    assert declared, "no version line in pyproject.toml"
    return declared.group(1)


def _version_from_addon() -> str:
    text = (ROOT / "src" / "blendmcp" / "addon.py").read_text(encoding="utf-8")
    nums = re.search(r'"version":\s*\(([^)]+)\)', text)
    assert nums, 'no bl_info["version"] in addon.py'
    return ".".join(p.strip() for p in nums.group(1).split(","))


def _top_released_changelog_version() -> str:
    """First version heading in CHANGELOG.md, skipping any Unreleased section.

    Accepts both ``## [1.4.4] - 2026-01-01`` (Keep a Changelog) and ``## 1.4.4``.
    """
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    for heading in re.findall(r"^##\s+(.+?)\s*$", text, re.MULTILINE):
        if heading.lower().strip("[]").startswith("unreleased"):
            continue
        found = re.match(r"\[?(\d+(?:\.\d+)+)\]?", heading)
        assert found, f"unrecognised changelog heading: {heading!r}"
        return found.group(1)
    raise AssertionError("no released version heading in CHANGELOG.md")


def test_package_version_matches_pyproject():
    assert blendmcp.__version__ == _version_from_pyproject()


def test_addon_version_matches_package():
    # If this fails, bump bl_info["version"] in addon.py to match pyproject.
    assert _version_from_addon() == _version_from_pyproject()


def test_changelog_top_entry_matches_this_version():
    assert _top_released_changelog_version() == _version_from_pyproject()


def test_declared_minimum_blender_can_run_the_addon_source():
    # addon.py uses `match` statements, which need Python 3.10. Blender 3.0 ships
    # Python 3.9 (the file would not even load there); 3.1 is the first with 3.10.
    text = (ROOT / "src" / "blendmcp" / "addon.py").read_text(encoding="utf-8")
    declared = re.search(r'"blender":\s*\((\d+),\s*(\d+),\s*(\d+)\)', text)
    assert declared, 'no bl_info["blender"] in addon.py'
    minimum = tuple(int(part) for part in declared.groups())
    if re.search(r"^\s*match\s+\S.*:\s*$", text, re.MULTILINE):
        assert minimum >= (3, 1, 0)


def test_ci_tests_the_oldest_mcp_the_package_allows():
    floor = re.search(r'"mcp\[cli\]>=([0-9.]+),<3"', _pyproject())
    assert floor, "no mcp range in pyproject.toml"
    workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    assert f'uv pip install "mcp[cli]=={floor.group(1)}"' in workflow
