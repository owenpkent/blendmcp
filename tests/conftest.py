"""Test fixtures for blendmcp.

addon.py is a single-file Blender addon that imports ``bpy`` and ``mathutils``
at module scope, so it cannot normally be imported outside Blender. To unit
test the pure geometry helpers it exposes, we install lightweight fakes for
those modules into ``sys.modules`` before any test imports ``addon``.

The fakes live in ``fuzz/fakes.py`` so the fuzz harness can use the same ones
outside pytest. This file also defines the Hypothesis profiles used by
``test_fuzz.py``: ``ci`` is what pull requests run (a fixed set of examples, so
a red build is the change's fault), ``nightly`` draws many more at random, and
``dev`` is the default on a developer's machine. Select one with
``HYPOTHESIS_PROFILE``; ``CI`` picks ``ci``.
"""
import os
import sys

# Make the repo root importable (pytest only puts the tests/ dir on sys.path by
# default). The addon now ships inside the package as ``blendmcp.addon``.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from hypothesis import HealthCheck, settings  # noqa: E402

from fuzz.fakes import install_fake_bpy  # noqa: E402

_COMMON = {"deadline": None, "suppress_health_check": [HealthCheck.too_slow]}
settings.register_profile("dev", max_examples=100, **_COMMON)
settings.register_profile("ci", max_examples=100, derandomize=True, database=None, **_COMMON)
settings.register_profile("nightly", max_examples=3000, database=None, **_COMMON)
settings.load_profile(
    os.environ.get("HYPOTHESIS_PROFILE") or ("ci" if os.environ.get("CI") else "dev")
)

install_fake_bpy()
