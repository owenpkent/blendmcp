"""Tests for the addon installer helpers.

The directory-resolution and selection helpers in ``blendmcp.install_addon``
are pure functions, so they run against temporary directories without Blender.
"""
from pathlib import Path

import pytest

from blendmcp import install_addon as ia


def test_packaged_addon_exists():
    p = ia.packaged_addon_path()
    assert p.exists()
    assert p.stat().st_size > 1000


@pytest.mark.parametrize(
    "name,expected",
    [("4.1", (4, 1)), ("3.6", (3, 6)), ("5.0", (5, 0)), ("notes", None), ("", None)],
)
def test_version_key(name, expected):
    assert ia._version_key(name) == expected


def test_find_blender_versions_sorted_and_filtered(tmp_path):
    base = tmp_path / "Blender"
    for name in ["3.6", "4.10", "4.2", "addons", "config"]:
        (base / name).mkdir(parents=True)
    found = [p.name for p in ia.find_blender_versions(base)]
    # numeric sort (4.10 > 4.2), non-version folders skipped
    assert found == ["3.6", "4.2", "4.10"]


def test_find_blender_versions_missing_base(tmp_path):
    assert ia.find_blender_versions(tmp_path / "nope") == []


def test_select_targets_defaults_to_newest(tmp_path):
    base = tmp_path / "Blender"
    for name in ["3.6", "4.1", "4.2"]:
        (base / name).mkdir(parents=True)
    versions = ia.find_blender_versions(base)
    assert [p.name for p in ia._select_targets(versions, None, False)] == ["4.2"]
    assert [p.name for p in ia._select_targets(versions, None, True)] == ["3.6", "4.1", "4.2"]
    assert [p.name for p in ia._select_targets(versions, "4.1", False)] == ["4.1"]
    assert ia._select_targets(versions, "9.9", False) == []


def test_install_and_uninstall_roundtrip(tmp_path):
    version_dir = tmp_path / "4.2"
    version_dir.mkdir()
    written = ia.install_into(version_dir, ia.packaged_addon_path())
    assert written.name == ia.INSTALLED_ADDON_NAME
    assert written.parent == version_dir / "scripts" / "addons"
    assert written.read_bytes() == ia.packaged_addon_path().read_bytes()

    removed = ia.uninstall_from(version_dir)
    assert written in removed
    assert not written.exists()


def test_install_removes_legacy_addon_copy(tmp_path):
    version_dir = tmp_path / "4.2"
    addons = version_dir / "scripts" / "addons"
    addons.mkdir(parents=True)
    legacy = addons / "addon.py"
    legacy.write_text('bl_info = {"name": "BlendMCP"}\n', encoding="utf-8")

    ia.install_into(version_dir, ia.packaged_addon_path())
    # The legacy single-file copy is removed so Blender shows one addon, not two.
    assert not legacy.exists()
    assert (addons / ia.INSTALLED_ADDON_NAME).exists()


def test_config_base_dirs_windows(monkeypatch):
    monkeypatch.setattr(ia.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", r"C:\Users\Test\AppData\Roaming")
    bases = ia.config_base_dirs()
    assert bases == [Path(r"C:\Users\Test\AppData\Roaming") / "Blender Foundation" / "Blender"]


def test_config_base_dirs_linux_uses_xdg(monkeypatch):
    monkeypatch.setattr(ia.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", "/home/test/.config")
    bases = ia.config_base_dirs()
    assert bases == [Path("/home/test/.config") / "blender"]


# The addon vs package version check lives in tests/test_version.py.


# --- main() CLI flow (no Blender needed; fake config tree) ---

@pytest.fixture
def fake_blender(tmp_path, monkeypatch):
    """Point the installer at a temp tree with Blender 4.1 and 4.2."""
    base = tmp_path / "Blender"
    for name in ["4.1", "4.2"]:
        (base / name).mkdir(parents=True)
    monkeypatch.setattr(ia, "config_base_dirs", lambda: [base])
    return base


def test_main_list(fake_blender, capsys):
    rc = ia.main(["--list"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "4.1" in out and "4.2" in out


def test_main_list_no_blender(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ia, "config_base_dirs", lambda: [tmp_path / "absent"])
    rc = ia.main(["--list"])
    assert rc == 1
    assert "No Blender" in capsys.readouterr().out


def test_main_install_default_targets_newest(fake_blender):
    rc = ia.main([])
    assert rc == 0
    assert (fake_blender / "4.2" / "scripts" / "addons" / ia.INSTALLED_ADDON_NAME).exists()
    # default install does not touch the older version
    assert not (fake_blender / "4.1" / "scripts" / "addons" / ia.INSTALLED_ADDON_NAME).exists()


def test_main_install_all(fake_blender):
    rc = ia.main(["--all"])
    assert rc == 0
    for v in ["4.1", "4.2"]:
        assert (fake_blender / v / "scripts" / "addons" / ia.INSTALLED_ADDON_NAME).exists()


def test_main_install_specific_version(fake_blender):
    rc = ia.main(["--blender-version", "4.1"])
    assert rc == 0
    assert (fake_blender / "4.1" / "scripts" / "addons" / ia.INSTALLED_ADDON_NAME).exists()
    assert not (fake_blender / "4.2" / "scripts" / "addons" / ia.INSTALLED_ADDON_NAME).exists()


def test_main_install_unknown_version_fails(fake_blender, capsys):
    rc = ia.main(["--blender-version", "9.9"])
    assert rc == 1
    assert "No matching Blender version" in capsys.readouterr().err


def test_main_install_then_uninstall(fake_blender):
    ia.main(["--all"])
    rc = ia.main(["--all", "--uninstall"])
    assert rc == 0
    for v in ["4.1", "4.2"]:
        assert not (fake_blender / v / "scripts" / "addons" / ia.INSTALLED_ADDON_NAME).exists()


def test_main_install_no_blender_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ia, "config_base_dirs", lambda: [tmp_path / "absent"])
    rc = ia.main([])
    assert rc == 1
    assert "No Blender installations found" in capsys.readouterr().err


@pytest.mark.parametrize(
    "name",
    ["-1", "+4.1", " 4.1", "4.1 ", "1_0", "4.1\t", "\u0664.\u0661", "\u00bd", "4.\uff11", ".4"],
)
def test_version_key_accepts_only_ascii_dotted_digits(name):
    # int() alone takes signs, spaces, underscores and non-ASCII digits.
    assert ia._version_key(name) is None


def test_version_key_keeps_leading_zeros_numeric():
    assert ia._version_key("04.01") == (4, 1)



# --- the minimum Blender version ---


def test_the_installer_minimum_is_the_addons_declared_minimum():
    from blendmcp import addon

    assert tuple(addon.bl_info["blender"][:2]) == ia.MIN_BLENDER_VERSION


@pytest.mark.parametrize(
    ("name", "supported"),
    [
        ("3.1", True), ("3.6", True), ("4.2", True), ("5.0", True), ("3.1.0", True),
        ("3.0", False), ("2.93", False), ("2.8", False), ("3", False), ("4", True),
        ("notes", False), ("", False),
    ],
)  # fmt: skip
def test_is_supported_version(name, supported):
    assert ia.is_supported_version(name) is supported


@pytest.fixture
def old_and_new(tmp_path, monkeypatch):
    base = tmp_path / "Blender"
    for name in ["2.93", "3.0", "3.6", "4.2"]:
        (base / name).mkdir(parents=True)
    monkeypatch.setattr(ia, "config_base_dirs", lambda: [base])
    return base


def _installed(base, name):
    return (base / name / "scripts" / "addons" / ia.INSTALLED_ADDON_NAME).exists()


def test_all_skips_older_folders_with_a_note(old_and_new, capsys):
    assert ia.main(["--all"]) == 0
    out = capsys.readouterr().out
    assert [_installed(old_and_new, v) for v in ("2.93", "3.0", "3.6", "4.2")] == [
        False, False, True, True
    ]
    assert "Skipping Blender 2.93" in out and "Skipping Blender 3.0" in out


def test_discovery_picks_the_newest_supported_folder_and_skips_older_ones(
    old_and_new, tmp_path, monkeypatch, capsys
):
    only_old = tmp_path / "Old"
    for name in ["2.93", "3.0"]:
        (only_old / name).mkdir(parents=True)
    monkeypatch.setattr(ia, "config_base_dirs", lambda: [only_old])
    assert ia.main([]) == 1
    captured = capsys.readouterr()
    assert "3.1 or newer" in captured.err and "2.93" in captured.err
    assert not _installed(only_old, "3.0")


def test_an_explicit_version_below_the_minimum_fails_with_a_clear_message(old_and_new, capsys):
    for version in ("3.0", "2.93"):
        assert ia.main(["--blender-version", version]) == 1
        err = capsys.readouterr().err
        assert f"Blender {version} is older than 3.1" in err
        assert not _installed(old_and_new, version)


def test_an_explicit_supported_version_still_installs(old_and_new):
    assert ia.main(["--blender-version", "3.6"]) == 0
    assert _installed(old_and_new, "3.6") and not _installed(old_and_new, "4.2")


def test_uninstall_still_reaches_an_old_folder(old_and_new):
    for name in ("2.93", "3.0", "4.2"):  # an earlier install left copies behind
        ia.install_into(old_and_new / name, ia.packaged_addon_path())
    assert ia.main(["--uninstall", "--blender-version", "2.93"]) == 0
    assert not _installed(old_and_new, "2.93") and _installed(old_and_new, "3.0")
    assert ia.main(["--uninstall", "--all"]) == 0
    assert not any(_installed(old_and_new, v) for v in ("2.93", "3.0", "4.2"))


def test_list_still_shows_every_folder(old_and_new, capsys):
    assert ia.main(["--list"]) == 0
    out = capsys.readouterr().out
    assert "2.93" in out and "4.2" in out
