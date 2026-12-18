"""Tests for the add-on's checks on names it did not choose.

A Sketchfab model uid comes from the caller and goes into an API URL and a file
name. A Poly Haven include path comes from the vendor's reply and is joined onto
the download folder. Both were found unchecked by the fuzz harness (see
docs/fuzzing.md); these tests carry the inputs.
"""
import os

import pytest

from blendmcp import addon


@pytest.mark.parametrize(
    "uid",
    ["0123456789abcdef0123456789abcdef", "ABCdef123", "with-dash_and_underscore"],
)
def test_a_plain_token_is_a_sketchfab_uid(uid):
    assert addon._is_sketchfab_uid(uid)


@pytest.mark.parametrize(
    "uid",
    [
        "",
        "../../../../evil",
        "..\\..\\..\\..\\evil",
        "a/b",
        "x?y=1",
        "x#frag",
        "/abs/evil",
        "x y",
        "abc\n",
        None,
        123,
        ["abc"],
    ],
)
def test_anything_else_is_not_a_sketchfab_uid(uid):
    assert not addon._is_sketchfab_uid(uid)


def test_a_relative_include_path_stays_inside_the_folder(tmp_path):
    target = addon._path_inside(str(tmp_path), "textures/diffuse.jpg")
    assert target == os.path.join(os.path.abspath(tmp_path), "textures", "diffuse.jpg")


def test_a_dot_dot_that_stays_inside_is_allowed(tmp_path):
    target = addon._path_inside(str(tmp_path), "textures/../model.bin")
    assert target == os.path.join(os.path.abspath(tmp_path), "model.bin")


@pytest.mark.parametrize(
    "path",
    [
        "",
        ".",
        "..",
        "../evil.bin",
        "../../evil.bin",
        "..\\..\\evil.bin" if os.name == "nt" else "../../../evil.bin",
        "textures/../../evil.bin",
        "/abs/evil.bin",
        "C:\\evil.bin" if os.name == "nt" else "/C:/evil.bin",
        None,
        7,
    ],
)
def test_an_include_path_that_leaves_the_folder_is_refused(tmp_path, path):
    assert addon._path_inside(str(tmp_path), path) is None


def test_a_sibling_folder_sharing_the_prefix_is_refused(tmp_path):
    base = tmp_path / "dl"
    base.mkdir()
    (tmp_path / "dl-evil").mkdir()
    assert addon._path_inside(str(base), "../dl-evil/x.bin") is None


@pytest.mark.parametrize(
    "url",
    [
        "https://dl.polyhaven.org/file/model.gltf",
        "https://cdn.example/a.zip?token=abc",
        "HTTPS://CDN.EXAMPLE/x",
        "https://[::1]:8443/x",
    ],
)
def test_an_absolute_https_url_with_a_host_is_accepted(url):
    assert addon._is_https_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://cdn.example/x.zip",
        "ftp://cdn.example/x.zip",
        "file:///etc/passwd",
        "cdn.example/x.zip",
        "//cdn.example/x.zip",
        "javascript:alert(1)",
        "",
        "https://",
        "https:///path",
        "https://[::1",
        None,
        123,
        b"https://cdn.example/x",
        ["https://cdn.example/x"],
    ],
)
def test_anything_else_is_not_an_https_url(url):
    assert not addon._is_https_url(url)
