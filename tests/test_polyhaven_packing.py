"""Poly Haven imports store their images in the .blend and leave no file behind.

A fake Blender reads the file when an image is packed, the way the real one does, so
a file that is deleted or still incomplete at that point fails the test.
"""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from blendmcp import addon


class FakeImage:
    source = "FILE"

    def __init__(self, path):
        self.path = Path(path)
        self.name = self.path.name
        self.packed_file = None
        self.colorspace_settings = SimpleNamespace(name="sRGB")

    def pack(self):
        if not self.path.exists():
            raise RuntimeError(f"cannot read {self.path}")
        self.packed_file = self.path.read_bytes()


class FakeImages(list):
    def load(self, path):
        self.append(FakeImage(path))
        return self[-1]


@pytest.fixture
def blender(monkeypatch, tmp_path):
    data = MagicMock()
    data.images = FakeImages()
    monkeypatch.setattr(addon.bpy, "data", data)
    monkeypatch.setattr(addon.bpy, "ops", MagicMock())
    monkeypatch.setattr(addon.bpy, "context", MagicMock())
    monkeypatch.setattr(addon.tempfile, "tempdir", str(tmp_path))
    return data


def _download(monkeypatch, listing, *args):
    monkeypatch.setattr(addon, "requests", SimpleNamespace(
        get=lambda url, **kwargs: SimpleNamespace(status_code=200, json=lambda: listing),
    ))
    monkeypatch.setattr(addon, "_https_get", lambda url, **kwargs: SimpleNamespace(
        status_code=200, content=b"data of " + url.encode(),
    ))
    return addon.BlendMCPServer().download_polyhaven_asset(*args)


@pytest.mark.parametrize("file_format", ["hdr", "exr"])
def test_an_hdri_is_packed_and_its_file_deleted(monkeypatch, tmp_path, blender, file_format):
    url = f"https://dl.example/sky.{file_format}"
    listing = {"hdri": {"1k": {file_format: {"url": url}}}}
    result = _download(monkeypatch, listing, "sky", "hdris", "1k", file_format)
    assert result.get("success") is True, result
    image, = blender.images
    assert image.packed_file == b"data of " + url.encode()
    assert image.name == result["image_name"] == f"sky.{file_format}"
    assert list(tmp_path.iterdir()) == []


def test_an_hdri_blender_cannot_read_leaves_the_world_alone(monkeypatch, tmp_path, blender):
    blender.images = SimpleNamespace(load=MagicMock(side_effect=RuntimeError("cannot read image")))
    listing = {"hdri": {"1k": {"hdr": {"url": "https://dl.example/sky.hdr"}}}}
    result = _download(monkeypatch, listing, "sky", "hdris", "1k", "hdr")
    assert "cannot read image" in result["error"]
    assert blender.worlds.mock_calls == []
    assert list(tmp_path.iterdir()) == []
