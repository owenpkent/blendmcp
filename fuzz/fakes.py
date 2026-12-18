"""A stand-in for Blender's modules, shared by the test suite and the fuzz harness.

addon.py is a single-file Blender add-on that imports `bpy` and `mathutils` at
module scope, so it cannot be imported outside Blender. This module installs
light fakes for those modules into `sys.modules` so that `import blendmcp.addon`
succeeds under pytest and under the fuzzer alike. It imports nothing from
blendmcp, so it can run before the add-on is imported.

The fakes only need to make the import succeed:
- `bpy.types.<Name>` must be a real, subclassable base class.
- `bpy.props.<Name>` must be a callable usable as a property annotation.
- `bpy.utils`, `bpy.app`, `bpy.context`, `bpy.ops` and `bpy.data` are only touched
  at call time, so a MagicMock is enough.
- `mathutils` is only used inside methods, never at import.
- `requests` ships with Blender's bundled Python, not as a project dependency.
  addon.py uses it at import time to build a headers dict, so that call returns a
  real dict; the fuzz targets replace the module with a scripted fake while they run.

A mock records every call made on it. `reset_fake_bpy` drops those records, so a long
fuzz run does not grow with the number of inputs.
"""

from __future__ import annotations

import sys
import types
from unittest.mock import MagicMock


def install_fake_bpy() -> None:
    """Install the fakes unless a `bpy` module is already present."""
    if "bpy" in sys.modules:
        return

    bpy = types.ModuleType("bpy")

    # bpy.types: every attribute access yields a distinct, subclassable class.
    bpy_types = types.ModuleType("bpy.types")
    type_cache: dict[str, type] = {}

    def types_getattr(name):
        if name.startswith("__"):  # tools that scan sys.modules probe __file__ and friends
            raise AttributeError(name)
        if name not in type_cache:
            type_cache[name] = type(name, (object,), {})
        return type_cache[name]

    bpy_types.__getattr__ = types_getattr

    # bpy.props: every attribute is a no-op property factory.
    bpy_props = types.ModuleType("bpy.props")

    def prop_factory(*args, **kwargs):
        return None

    def props_getattr(name):
        if name.startswith("__"):
            raise AttributeError(name)
        return prop_factory

    bpy_props.__getattr__ = props_getattr
    for name in (
        "IntProperty", "BoolProperty", "StringProperty", "FloatProperty",
        "EnumProperty", "FloatVectorProperty", "PointerProperty",
        "CollectionProperty",
    ):  # fmt: skip
        setattr(bpy_props, name, prop_factory)

    bpy.types = bpy_types
    bpy.props = bpy_props
    bpy.utils = MagicMock(name="bpy.utils")
    bpy.app = MagicMock(name="bpy.app")
    bpy.context = MagicMock(name="bpy.context")
    bpy.ops = MagicMock(name="bpy.ops")
    bpy.data = MagicMock(name="bpy.data")

    sys.modules["bpy"] = bpy
    sys.modules["bpy.types"] = bpy_types
    sys.modules["bpy.props"] = bpy_props

    mathutils = types.ModuleType("mathutils")
    mathutils.Vector = MagicMock(name="mathutils.Vector")
    sys.modules["mathutils"] = mathutils

    if "requests" not in sys.modules:
        requests = MagicMock(name="requests")
        requests.utils.default_headers = dict
        sys.modules["requests"] = requests


def fake_mocks() -> list[MagicMock]:
    """The mocks that outlive a single case."""
    bpy = sys.modules["bpy"]
    shared = [bpy.utils, bpy.app, bpy.context, bpy.ops, bpy.data, sys.modules["mathutils"].Vector]
    return [m for m in shared if isinstance(m, MagicMock)]


def reset_fake_bpy() -> None:
    """Forget the recorded calls. Configured attributes and return values stay."""
    for shared in fake_mocks():
        shared.reset_mock()
