"""Exercise texture material graphs with Blender 3.x, 4.x and 5.x node APIs.

Strict socket names and single-link inputs let these run without Blender while
catching removed node types, renamed sockets, and incorrect channel routing.
"""
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from packaging.requirements import Requirement

from blendmcp import addon
from blendmcp.addon import new_rgb_split_node

ROOT = Path(__file__).resolve().parent.parent


class FakeSockets(list):
    def __getitem__(self, key):
        if isinstance(key, str):
            for socket in self:
                if socket.name == key:
                    return socket
            raise KeyError(key)
        return super().__getitem__(key)


class FakeSocket:
    def __init__(self, node, name):
        self.node = node
        self.name = name
        self.default_value = None
        self.links = []


class FakeNode:
    def __init__(self, node_type, inputs, outputs):
        self.bl_idname = node_type
        self.type = 'TEX_IMAGE' if node_type == 'ShaderNodeTexImage' else node_type
        self.name = node_type
        self.inputs = FakeSockets(FakeSocket(self, name) for name in inputs)
        self.outputs = FakeSockets(FakeSocket(self, name) for name in outputs)
        self.image = None
        self.blend_type = 'MIX'
        if node_type == 'ShaderNodeSeparateColor':
            self.mode = 'RGB'  # Blender's default mode for this node.


class FakeNodes(list):
    """Expose real socket names and reject unavailable Blender node types."""

    def __init__(self, split_types, factor_name='Fac', has_convention=False):
        super().__init__()
        self.has_convention = has_convention
        self.layouts = {
            'ShaderNodeOutputMaterial': (['Surface', 'Displacement'], []),
            'ShaderNodeBsdfPrincipled': (
                ['Base Color', 'Metallic', 'Roughness', 'Normal'], ['BSDF'],
            ),
            'ShaderNodeTexCoord': ([], ['Generated', 'Normal', 'UV']),
            'ShaderNodeMapping': (['Vector'], ['Vector']),
            'ShaderNodeTexImage': (['Vector'], ['Color', 'Alpha']),
            'ShaderNodeNormalMap': (['Strength', 'Color'], ['Normal']),
            'ShaderNodeVectorMath': (['Vector', 'Vector', 'Vector', 'Scale'], ['Vector', 'Value']),
            'ShaderNodeDisplacement': (
                ['Height', 'Midlevel', 'Scale', 'Normal'], ['Displacement'],
            ),
            'ShaderNodeMixRGB': ([factor_name, 'Color1', 'Color2'], ['Color']),
        }
        split_layouts = {
            'ShaderNodeSeparateRGB': (['Image'], ['R', 'G', 'B']),
            'ShaderNodeSeparateColor': (['Color'], ['Red', 'Green', 'Blue']),
        }
        self.layouts.update({name: split_layouts[name] for name in split_types})

    def new(self, type):
        if type not in self.layouts:
            raise RuntimeError(f"Error: Node type {type} undefined")
        node = FakeNode(type, *self.layouts[type])
        if type == 'ShaderNodeNormalMap' and self.has_convention:
            node.convention = 'OPENGL'  # Blender's default; the setting came in 5.1.
        self.append(node)
        return node


class FakeLinks:
    def new(self, output, input):
        assert any(output is socket for socket in output.node.outputs)
        assert any(input is socket for socket in input.node.inputs)
        # Blender replaces an existing link when a single-link input is wired
        # again. This is essential for detecting loss of dedicated-map priority.
        for link in list(input.links):
            self.remove(link)
        link = SimpleNamespace(
            from_socket=output, to_socket=input,
            from_node=output.node, to_node=input.node,
        )
        output.links.append(link)
        input.links.append(link)
        return link

    def remove(self, link):
        link.from_socket.links.remove(link)
        link.to_socket.links.remove(link)


def test_prefers_separate_color_on_modern_blender():
    nodes = FakeNodes({"ShaderNodeSeparateColor", "ShaderNodeSeparateRGB"})
    assert new_rgb_split_node(nodes).bl_idname == "ShaderNodeSeparateColor"
    assert len(nodes) == 1


def test_falls_back_to_separate_rgb_on_old_blender():
    # Blender 3.0-3.2: SeparateColor does not exist yet.
    nodes = FakeNodes({"ShaderNodeSeparateRGB"})
    assert new_rgb_split_node(nodes).bl_idname == "ShaderNodeSeparateRGB"
    assert len(nodes) == 1


def test_blender_5_has_only_separate_color():
    # The regression this guards: Blender 5.x removed SeparateRGB entirely.
    nodes = FakeNodes({"ShaderNodeSeparateColor"})
    assert new_rgb_split_node(nodes).bl_idname == "ShaderNodeSeparateColor"


def test_raises_when_no_node_type_available():
    with pytest.raises(RuntimeError, match="no RGB split node"):
        new_rgb_split_node(FakeNodes(set()))


@pytest.fixture(params=['3.0', '4.x', '5.0', '5.1'])
def node_api(request):
    split_types = {
        '3.0': {'ShaderNodeSeparateRGB'},
        '4.x': {'ShaderNodeSeparateRGB', 'ShaderNodeSeparateColor'},
        '5.0': {'ShaderNodeSeparateColor'},
        '5.1': {'ShaderNodeSeparateColor'},
    }
    factor_name = 'Factor' if request.param in ('5.0', '5.1') else 'Fac'
    has_convention = request.param == '5.1'
    return FakeNodes(split_types[request.param], factor_name, has_convention), factor_name


def assert_link(source, target):
    assert len(target.links) == 1
    assert target.links[0].from_socket is source
    assert target.links[0].to_socket is target


MAP_SETS = pytest.mark.parametrize('maps', [
    pytest.param(['color', 'arm'], id='color-arm'),
    pytest.param(['color', 'arm', 'roughness', 'metallic'], id='dedicated-maps'),
    pytest.param(['color', 'arm', 'roughness'], id='dedicated-roughness'),
    pytest.param(['color', 'arm', 'metallic'], id='dedicated-metallic'),
    pytest.param(['color', 'ao'], id='separate-ao'),
    pytest.param(['arm'], id='arm-without-color'),
    pytest.param(['color', 'arm', 'ao'], id='arm-and-dedicated-ao'),
    # The suffixes Poly Haven actually ships, capitalization included: the
    # lookups below key off normalized names, so 'Rough' must still beat ARM.G
    # and 'AO' must still reach the base-color mix.
    pytest.param(['Diffuse', 'arm', 'AO', 'Rough'], id='polyhaven-casing'),
    # Every spelling of a normal map, each through exactly one Normal Map node.
    pytest.param(['color', 'arm', 'normal'], id='normal'),
    pytest.param(['color', 'arm', 'Normal'], id='normal-capitalized'),
    pytest.param(['color', 'arm', 'nor'], id='nor'),
    pytest.param(['color', 'arm', 'gl'], id='nor-gl'),
    pytest.param(['color', 'arm', 'dx'], id='nor-dx'),
    # A whole Poly Haven listing, as the API names the maps.
    pytest.param(
        ['Diffuse', 'nor_dx', 'nor_gl', 'arm', 'AO', 'Rough', 'Displacement'], id='full-set',
    ),
])


@MAP_SETS
def test_set_texture_material_graph(monkeypatch, node_api, maps):
    nodes, factor_name = node_api
    material = SimpleNamespace(
        name='stone_material_Cube', use_nodes=False,
        node_tree=SimpleNamespace(nodes=nodes, links=FakeLinks()),
    )
    obj = SimpleNamespace(data=SimpleNamespace(materials=[]), select_set=Mock())
    images = [
        SimpleNamespace(
            name=f'stone_{map_name}', size=(4, 4), file_format='PNG',
            colorspace_settings=SimpleNamespace(name='sRGB'),
            packed_file=True, reload=Mock(),
        )
        for map_name in maps
    ]
    monkeypatch.setattr(addon.bpy, 'data', SimpleNamespace(
        objects={'Cube': obj}, images=images,
        materials=SimpleNamespace(get=lambda name: None, new=lambda name: material),
    ))
    monkeypatch.setattr(addon.bpy, 'context', SimpleNamespace(
        view_layer=SimpleNamespace(objects=SimpleNamespace(active=None), update=Mock()),
    ))

    result = addon.BlendMCPServer().set_texture('Cube', 'stone')

    assert result.get('success') is True, result
    assert obj.data.materials == [material]
    assert material.use_nodes is True
    assert set(result['maps']) == set(map_keys(maps))
    assert_graph(nodes, factor_name, maps)


@MAP_SETS
def test_downloaded_texture_material_graph(monkeypatch, tmp_path, node_api, maps):
    """The material built at download time is wired like the one set_texture builds."""
    nodes, factor_name = node_api
    result, material = download_texture(monkeypatch, tmp_path, nodes, maps)
    assert result['material'] == 'stone' and result['maps'] == maps
    assert material.use_nodes is True
    assert_graph(nodes, factor_name, maps)


@pytest.mark.parametrize(('missing', 'used'), [('nor_gl', 'nor_dx'), ('nor_dx', 'nor_gl')])
def test_one_normal_map_failing_to_download_leaves_the_other(
    monkeypatch, tmp_path, node_api, missing, used
):
    nodes, factor_name = node_api
    maps = ['Diffuse', 'nor_dx', 'nor_gl', 'arm']
    result, _ = download_texture(monkeypatch, tmp_path, nodes, maps, missing=missing)
    got = [m for m in maps if m != missing]
    assert used in got and result['maps'] == got
    assert_graph(nodes, factor_name, got)


def test_a_texture_blender_cannot_load_leaves_no_temporary_file(monkeypatch, tmp_path):
    monkeypatch.setattr(addon.tempfile, 'tempdir', str(tmp_path))
    listing = {'Diffuse': {'1k': {'jpg': {'url': 'https://dl.example/Diffuse.jpg'}}}}
    monkeypatch.setattr(addon, 'requests', SimpleNamespace(
        get=lambda url, **kwargs: SimpleNamespace(status_code=200, json=lambda: listing),
    ))
    monkeypatch.setattr(addon, '_https_get', lambda url, **kwargs: SimpleNamespace(
        status_code=200, content=b'not an image',
    ))
    monkeypatch.setattr(addon.bpy, 'data', SimpleNamespace(
        images=SimpleNamespace(load=Mock(side_effect=RuntimeError('cannot read image'))),
    ))
    result = addon.BlendMCPServer().download_polyhaven_asset('stone', 'textures', '1k', 'jpg')
    assert 'cannot read image' in result['error']
    assert list(tmp_path.iterdir()) == []


def download_texture(monkeypatch, tmp_path, nodes, maps, missing=None):
    """Run download_polyhaven_asset for `maps`; the `missing` one answers 404.

    Checks that Blender is given complete files and that none are left behind."""
    monkeypatch.setattr(addon.tempfile, 'tempdir', str(tmp_path))

    def load(path):
        assert Path(path).parent == tmp_path
        assert Path(path).read_bytes() == b'image'
        return SimpleNamespace(
            name=path, pack=Mock(), colorspace_settings=SimpleNamespace(name='sRGB'),
        )

    for leftover in ('ShaderNodeBsdfPrincipled', 'ShaderNodeOutputMaterial'):
        nodes.new(leftover)  # a new material comes with these two
    material = SimpleNamespace(
        name='stone', use_nodes=False,
        node_tree=SimpleNamespace(nodes=nodes, links=FakeLinks()),
    )
    monkeypatch.setattr(addon.bpy, 'data', SimpleNamespace(
        images=SimpleNamespace(load=load),
        materials=SimpleNamespace(new=lambda name: material),
    ))
    listing = {m: {'1k': {'jpg': {'url': f'https://dl.example/{m}.jpg'}}} for m in maps}
    monkeypatch.setattr(addon, 'requests', SimpleNamespace(
        get=lambda url, **kwargs: SimpleNamespace(status_code=200, json=lambda: listing),
    ))
    monkeypatch.setattr(addon, '_https_get', lambda url, **kwargs: SimpleNamespace(
        status_code=404 if missing and missing in url else 200, content=b'image',
    ))

    result = addon.BlendMCPServer().download_polyhaven_asset('stone', 'textures', '1k', 'jpg')

    assert result.get('success') is True, result
    assert list(tmp_path.iterdir()) == []
    return result, material


def map_keys(maps):
    """The names the wiring goes by: the last part, in lower case ('nor_gl' is 'gl')."""
    return [map_name.split('_')[-1].lower() for map_name in maps]


def assert_graph(nodes, factor_name, maps):
    keys = map_keys(maps)
    color_key = next((k for k in keys if k in ('color', 'diffuse', 'albedo')), None)
    principled, = [n for n in nodes if n.bl_idname == 'ShaderNodeBsdfPrincipled']
    output, = [n for n in nodes if n.bl_idname == 'ShaderNodeOutputMaterial']
    assert_link(principled.outputs['BSDF'], output.inputs['Surface'])
    textures = {
        map_keys([n.image.name.removesuffix('.jpg')])[0]: n
        for n in nodes if n.type == 'TEX_IMAGE'
    }
    # The first pass creates image nodes only, so each map gets exactly one.
    assert len(textures) == len(maps)
    for key, node in textures.items():
        expected = 'sRGB' if key == color_key else 'Non-Color'
        assert node.image.colorspace_settings.name == expected, key
    splitters = [n for n in nodes if n.bl_idname in {
        'ShaderNodeSeparateColor', 'ShaderNodeSeparateRGB',
    }]
    if 'arm' in keys:
        splitter, = splitters
        if splitter.bl_idname == 'ShaderNodeSeparateColor':
            assert splitter.mode == 'RGB'
            input_name, channels = 'Color', ['Red', 'Green', 'Blue']
        else:
            input_name, channels = 'Image', ['R', 'G', 'B']
        assert_link(textures['arm'].outputs['Color'], splitter.inputs[input_name])
        arm_ao, roughness, metallic = [splitter.outputs[name] for name in channels]
        for aliases, target, channel in [
            (['roughness', 'rough'], 'Roughness', roughness),
            (['metallic', 'metalness', 'metal'], 'Metallic', metallic),
        ]:
            dedicated = next((k for k in aliases if k in keys), None)
            source = textures[dedicated].outputs['Color'] if dedicated else channel
            assert_link(source, principled.inputs[target])
        if 'ao' in keys:
            # A dedicated AO map wins, so the ARM red channel stays unlinked.
            ao_source = textures['ao'].outputs['Color']
            assert arm_ao.links == []
        else:
            ao_source = arm_ao
    else:
        assert splitters == []
        assert principled.inputs['Roughness'].links == []
        assert principled.inputs['Metallic'].links == []
        ao_source = textures['ao'].outputs['Color']

    normal_key = next((k for k in ('gl', 'dx', 'nor', 'normal') if k in keys), None)
    normal_maps = [n for n in nodes if n.bl_idname == 'ShaderNodeNormalMap']
    if normal_key:
        normal_map, = normal_maps
        source = textures[normal_key].outputs['Color']
        flips = [n for n in nodes if n.bl_idname == 'ShaderNodeVectorMath']
        if nodes.has_convention:
            assert flips == []
            assert normal_map.convention == ('DIRECTX' if normal_key == 'dx' else 'OPENGL')
        elif normal_key == 'dx':
            flip, = flips
            assert flip.operation == 'MULTIPLY_ADD'
            assert_link(source, flip.inputs[0])
            factor, offset = [flip.inputs[i].default_value for i in (1, 2)]
            color = (0.25, 0.75, 1.0)
            flipped = tuple(c * f + o for c, f, o in zip(color, factor, offset, strict=True))
            assert flipped == (0.25, 0.25, 1.0)  # green mirrored, red and blue kept
            source = flip.outputs[0]
        else:
            assert flips == []
        assert_link(source, normal_map.inputs['Color'])
        assert_link(normal_map.outputs['Normal'], principled.inputs['Normal'])
    else:
        assert normal_maps == []
        assert principled.inputs['Normal'].links == []

    displacements = [n for n in nodes if n.bl_idname == 'ShaderNodeDisplacement']
    if 'displacement' in keys:
        displacement, = displacements
        assert_link(textures['displacement'].outputs['Color'], displacement.inputs['Height'])
        assert_link(displacement.outputs['Displacement'], output.inputs['Displacement'])
    else:
        assert displacements == []
        assert output.inputs['Displacement'].links == []

    mixes = [n for n in nodes if n.bl_idname == 'ShaderNodeMixRGB']
    if color_key:
        mix, = mixes
        assert mix.blend_type == 'MULTIPLY'
        assert mix.inputs[factor_name].default_value == pytest.approx(0.8)
        assert_link(textures[color_key].outputs['Color'], mix.inputs['Color1'])
        assert_link(ao_source, mix.inputs['Color2'])
        assert_link(mix.outputs['Color'], principled.inputs['Base Color'])
    else:
        assert mixes == []
        assert principled.inputs['Base Color'].links == []
        assert ao_source.links == []


@pytest.mark.parametrize(('version', 'allowed'), [
    ('1.21.0', False),  # does not start with pydantic 2.14
    ('1.21.1', True),
    ('1.27.2', True),
    ('2.0.0', True),
    ('2.3.0', True),
    ('3.0.0', False),
    ('20.0.0', False),
])
def test_mcp_dependency_range(version, allowed):
    """mcp 1.x and 2.x are supported (server.py imports either); 3.x is not."""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    req = Requirement(re.search(r'"(mcp\[cli\][^"]*)"', text).group(1))
    assert (version in req.specifier) is allowed, f"unexpected support for mcp {version}: {req}"
