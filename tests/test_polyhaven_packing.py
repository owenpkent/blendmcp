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
    size = (1024, 512)
    file_format = "HDR"

    def __init__(self, path):
        self.path = Path(path)
        self.name = self.path.name
        self.packed_file = None
        self.colorspace_settings = SimpleNamespace(name="sRGB")

    def pack(self):
        if not self.path.exists():
            raise RuntimeError(f"cannot read {self.path}")
        self.packed_file = self.path.read_bytes()

    def reload(self):
        pass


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
    assert image.name == result["image_name"] == f"HDRI: sky.{file_format}"
    assert list(tmp_path.iterdir()) == []


def test_an_hdri_blender_cannot_read_leaves_the_world_alone(monkeypatch, tmp_path, blender):
    blender.images = SimpleNamespace(load=MagicMock(side_effect=RuntimeError("cannot read image")))
    listing = {"hdri": {"1k": {"hdr": {"url": "https://dl.example/sky.hdr"}}}}
    result = _download(monkeypatch, listing, "sky", "hdris", "1k", "hdr")
    assert "cannot read image" in result["error"]
    assert blender.worlds.mock_calls == []
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("size", [(0, 0), (1024, 0), (0, 512)])
def test_an_hdri_that_does_not_decode_is_discarded(monkeypatch, tmp_path, blender, size):
    """Blender loads and packs such a file without an error; its size is 0 x 0."""
    pack = MagicMock()
    monkeypatch.setattr(FakeImage, "size", size)
    monkeypatch.setattr(FakeImage, "pack", pack)
    listing = {"hdri": {"1k": {"hdr": {"url": "https://dl.example/sky.hdr"}}}}
    result = _download(monkeypatch, listing, "sky", "hdris", "1k", "hdr")
    assert "not a readable image" in result["error"]
    assert "success" not in result
    assert blender.images == []
    pack.assert_not_called()
    assert blender.worlds.mock_calls == []
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "sky, texture", [("concrete_tunnel", "concrete"), ("dirt_bike_track_01", "dirt")]
)
def test_a_sky_is_not_taken_for_a_texture_map(monkeypatch, blender, sky, texture):
    listing = {"hdri": {"1k": {"hdr": {"url": "https://dl.example/sky.hdr"}}}}
    assert _download(monkeypatch, listing, sky, "hdris", "1k", "hdr").get("success") is True
    image, = blender.images
    color_space = image.colorspace_settings.name
    slots = ["first", "second"]
    blender.objects.get.return_value = SimpleNamespace(data=SimpleNamespace(materials=slots))

    result = addon.BlendMCPServer().set_texture("Cube", texture)

    assert "No texture images found" in result.get("error", ""), result
    assert slots == ["first", "second"]
    assert blender.materials.mock_calls == []
    assert image.colorspace_settings.name == color_space != "Non-Color"


@pytest.mark.parametrize("texture, image", [
    ("brick_floor", "brick_floor_02_Diffuse.jpg"),
    ("brick_floor", "brick_floor_02_nor_gl.jpg"),
    ("brick_floor", "brick_floor_02_rough_ao.jpg"),
    ("concrete", "concrete_cat_statue_diff"),  # a model's, as the glTF importer names it
    ("concrete", "concretes_Diffuse.jpg"),
    ("concrete", "concrete_.jpg"),
])
def test_another_assets_image_is_not_used(blender, texture, image):
    other = FakeImage(image)
    blender.images.append(other)
    slots = ["first", "second"]
    blender.objects.get.return_value = SimpleNamespace(data=SimpleNamespace(materials=slots))

    result = addon.BlendMCPServer().set_texture("Cube", texture)

    assert "No texture images found" in result.get("error", ""), result
    assert slots == ["first", "second"]
    assert blender.materials.mock_calls == []
    assert other.packed_file is None and other.colorspace_settings.name == "sRGB"


@pytest.mark.parametrize("image, key", [
    ("brick_floor_02_Diffuse.jpg", "diffuse"),
    ("brick_floor_02_AO.jpg.001", "ao"),  # a second download
    ("brick_floor_02_nor_gl.exr", "gl"),
    ("brick_floor_02_nor_dx.png", "dx"),
    ("brick_floor_02_Normal.jpg", "normal"),
    ("brick_floor_02_nor.jpg", "nor"),
    ("brick_floor_02_rough_ao.jpg", "rough_ao"),
    ("brick_floor_02_spec_ior.jpg", "spec_ior"),
    ("brick_floor_02_anisotropy_strength.jpg", "anisotropy_strength"),
])
def test_every_map_of_a_texture_is_recognised(image, key):
    assert addon._texture_image_key(image, "brick_floor_02") == key


def test_a_packed_rough_ao_map_is_not_an_ao_map():
    """About one Poly Haven texture in ten ships it next to 'AO' and 'Rough'."""
    keys = [addon._texture_map_key(m) for m in ("AO", "Rough", "rough_ao", "nor_gl", "nor_dx")]
    assert keys == ["ao", "rough", "rough_ao", "gl", "dx"]


@pytest.mark.parametrize("file_format", ["gltf", "fbx", "blend"])
def test_a_models_textures_are_packed_before_its_folder_is_deleted(
    monkeypatch, tmp_path, blender, file_format
):
    """Only the images the import brought in are packed, and only those not packed yet."""
    mine = FakeImage(tmp_path / "mine.png")  # already in the scene, and its file is missing
    blender.images.append(mine)

    def importer(path, *args, **kwargs):
        image = blender.images.load(Path(path).parent / "textures" / "diff.png")
        if file_format == "gltf":
            image.pack()
            image.pack = MagicMock(side_effect=AssertionError("packed twice"))
        library = MagicMock()  # only the .blend import uses the return value
        library.__enter__.return_value = (SimpleNamespace(objects=[]), SimpleNamespace())
        return library

    addon.bpy.ops.import_scene.gltf.side_effect = lambda filepath: importer(filepath)
    addon.bpy.ops.import_scene.fbx.side_effect = lambda filepath: importer(filepath)
    blender.libraries.load.side_effect = importer
    include = {"textures/diff.png": {"url": "https://dl.example/diff.png"}}
    info = {"url": f"https://dl.example/vase.{file_format}", "include": include}
    listing = {file_format: {"1k": {file_format: info}}}

    result = _download(monkeypatch, listing, "vase", "models", "1k", file_format)

    assert result.get("success") is True, result
    assert mine.packed_file is None
    assert blender.images[1].packed_file == b"data of https://dl.example/diff.png"
    assert list(tmp_path.iterdir()) == []


def test_a_texture_that_cannot_be_packed_does_not_fail_the_import(monkeypatch, tmp_path, blender):
    addon.bpy.ops.import_scene.fbx.side_effect = lambda filepath: blender.images.load(
        Path(filepath).parent / "missing.png"
    )
    listing = {"fbx": {"1k": {"fbx": {"url": "https://dl.example/vase.fbx"}}}}
    result = _download(monkeypatch, listing, "vase", "models", "1k", "fbx")
    assert result.get("success") is True, result
    assert list(tmp_path.iterdir()) == []
